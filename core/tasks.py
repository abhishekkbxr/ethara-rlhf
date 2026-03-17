from celery import shared_task
from datetime import datetime, timedelta
from types import SimpleNamespace
from django.utils import timezone
from core.models import (
    Keyword, 
    KeywordExecution, 
    YouTubeApiKey,      
    SystemSettings,
    ActivityLog,
    SearchLog,
    SearchResult,
    Video
)
from core.services.youtube_service import YouTubeService, validate_api_key
from core.services.dashboard_metrics import (
    has_dashboard_cache,
    is_dashboard_company_active,
    warm_dashboard_cache,
)
from core.services.channel_list_service import get_cached_channel_total_count
from core.utils.api_key_switcher import record_api_key_keyword_success
from core.services.tag_service import TagService
from core.company_context import get_active_company_for_user, get_or_create_clipwise_company
import logging
from django.db import transaction
from django.db.models import Q, Case, When, Value, IntegerField

logger = logging.getLogger(__name__)


def _resolve_keyword_execution_company(keyword):
    """
    During migration, legacy keywords with company=NULL should run under Clipwise context.
    """
    return keyword.company or get_or_create_clipwise_company()


@shared_task
def warm_dashboard_cache_for_company(company_id=None, company_slug=None):
    company = None

    if company_id is not None:
        from core.models import Company

        company = Company.objects.filter(pk=company_id, is_active=True).first()
    elif company_slug == "clipwise":
        company = get_or_create_clipwise_company()

    if company is None:
        logger.info(
            "Skipping dashboard warm: no active company resolved for company_id=%s company_slug=%s",
            company_id,
            company_slug,
        )
        return {"warmed": False}

    if not is_dashboard_company_active(company):
        logger.info("Skipping dashboard warm for inactive company %s (%s)", company.slug, company.id)
        return {"warmed": False, "reason": "inactive"}

    if has_dashboard_cache(company):
        logger.info("Skipping dashboard warm for company %s (%s); cache already present", company.slug, company.id)
        return {"warmed": False, "reason": "cache_present", "company_id": company.id, "company_slug": company.slug}

    warm_dashboard_cache(company)
    logger.info("Warmed dashboard cache for company %s (%s)", company.slug, company.id)
    return {"warmed": True, "company_id": company.id, "company_slug": company.slug}


@shared_task
def warm_channel_total_count_for_company(company_id=None, company_slug=None):
    company = None

    if company_id is not None:
        from core.models import Company

        company = Company.objects.filter(pk=company_id, is_active=True).first()
    elif company_slug == "clipwise":
        company = get_or_create_clipwise_company()

    if company is None:
        logger.info(
            "Skipping channel total count warm: no active company resolved for company_id=%s company_slug=%s",
            company_id,
            company_slug,
        )
        return {"warmed": False}

    total_count = get_cached_channel_total_count(company)
    logger.info(
        "Warmed channel total count for company %s (%s): %s",
        company.slug,
        company.id,
        total_count,
    )
    return {
        "warmed": True,
        "company_id": company.id,
        "company_slug": company.slug,
        "total_count": total_count,
    }
@shared_task
def execute_keyword_group(keyword_group_id):
    """Execute all active keywords in a group sequentially."""
    keywords = Keyword.objects.filter(
        group_id=keyword_group_id,
        status='active'
    ).order_by('id')
    logger.warning(f"Executing keyword group {keyword_group_id}. Note: This currently schedules individual tasks which no longer exist. Review required.")

@shared_task(bind=True)
def auto_execute_keywords(self, reset_errors=False):
    """
    Celery task to sequentially execute active keywords using language-specific API keys.
    Uses iterator() to efficiently handle large datasets without loading all records into memory.
    """
    logger.info(f"Starting sequential auto execution of active keywords with language-specific API key matching...")

    main_activity = ActivityLog.create_activity(
        user_id=None,
        activity_type=ActivityLog.TYPE_OTHER,
        title=f"Auto Keyword Execution Run",
        details={
            'status': 'Starting',
            'reset_errors': reset_errors,
            # Only store counts, not individual details
            'processed_count': 0,
            'skipped_count': 0,
            'error_count': 0,
            'total_channels_found': 0,
        }
    )

    if reset_errors:
        logger.warning("Resetting error status for keywords...")
        reset_count = Keyword.objects.filter(processing_status=Keyword.PROCESSING_ERROR).update(
            processing_status=Keyword.PROCESSING_PENDING,
            error_message=None,
            last_error_at=None
        )
        logger.info(f"Reset error status for {reset_count} keywords.")
        main_activity.details['errors_reset_count'] = reset_count

    # Get total count for logging (optional, can be removed if too slow)
    base_query = Keyword.objects.filter(status=Keyword.STATUS_ACTIVE).exclude(is_processing=True)
    
    total_keywords = base_query.count()
    logger.info(f"Total active keywords to process: {total_keywords}")

    if total_keywords == 0:
        logger.info("No active keywords found needing processing in this run.")
        main_activity.details['status'] = 'Completed - No keywords to process'
        main_activity.mark_success()
        return

    processed_count = 0
    skipped_count = 0
    error_count = 0
    total_channels_found = 0

    # Use iterator() to process keywords one by one without loading all into memory
    # Priority order: ERROR (1) -> PROCESSING (2) -> PENDING (3) -> COMPLETED (4) -> others (5)
    keywords_iterator = base_query.annotate(
        priority=Case(
            When(processing_status=Keyword.PROCESSING_ERROR, then=Value(1)),      # Highest priority: retry failed keywords
            When(processing_status=Keyword.PROCESSING_RUNNING, then=Value(2)),    # Second priority: processing keywords
            When(processing_status=Keyword.PROCESSING_PENDING, then=Value(3)),    # Third priority: new/pending keywords
            When(processing_status=Keyword.PROCESSING_COMPLETED, then=Value(4)),  # Fourth priority: completed keywords
            default=Value(5),  # Lowest priority: any other status
            output_field=IntegerField(),
        )
    ).order_by(
        'priority',
        'last_run',
        'id'
    ).iterator(chunk_size=100)  # Process in chunks of 100

    for keyword in keywords_iterator:
        keyword_activity = None
        try:
            with transaction.atomic():
                keyword_locked = Keyword.objects.select_for_update().get(pk=keyword.id)
                    
                if keyword_locked.is_processing:
                    logger.warning(f"Keyword '{keyword_locked.phrase}' (ID: {keyword_locked.id}) is already marked as processing. Skipping.")
                    skipped_count += 1
                    continue

            # Get platform (default to 'youtube' for backward compatibility)
            platform = getattr(keyword_locked, 'platform', 'youtube')
            execution_company = _resolve_keyword_execution_company(keyword_locked)
            
            # Skip TikTok keywords
            if platform == 'tiktok':
                logger.info(f"Skipping auto-execution for TikTok keyword '{keyword_locked.phrase}' (ID: {keyword_locked.id}).")
                skipped_count += 1
                continue

            # Initialize the appropriate service based on platform
            logger.info(f"Attempting to create {platform.title()} client for keyword '{keyword_locked.phrase}' (ID: {keyword_locked.id}) with language: {keyword_locked.language}")
            try:
                if platform == 'tiktok':
                    from core.services.tiktok_service import TikTokService
                    search_service = TikTokService(language=keyword_locked.language)
                    if not search_service.client:
                        raise Exception("Failed to initialize TikTok client - no valid Apify token available.")
                    logger.info(f"Successfully created TikTok client for language '{keyword_locked.language}'")
                else:
                    # Default to YouTube for backward compatibility
                    search_service = YouTubeService(
                        language=keyword_locked.language,
                        company=execution_company,
                    )
                    if not search_service.client:
                        raise Exception("Failed to initialize YouTube client - no valid API key available for language.")
                    logger.info(f"Successfully created YouTube client for language '{keyword_locked.language}'")
            except Exception as service_init_error:
                error_msg = f"Could not initialize {platform.title()} Service for language '{keyword_locked.language}': {service_init_error}"
                logger.warning(error_msg)
                skipped_count += 1
                continue

            # mark keyword as processing
            with transaction.atomic():
                keyword_locked = Keyword.objects.select_for_update().get(pk=keyword.id)
                keyword_locked.is_processing = True
                keyword_locked.processing_status = Keyword.PROCESSING_RUNNING
                keyword_locked.error_message = None
                keyword_locked.last_error_at = None
                keyword_locked.save()

            keyword_activity = ActivityLog.create_activity(
                user_id=None,
                activity_type=ActivityLog.TYPE_SEARCH,
                title=f"Auto run: {keyword_locked.phrase} ({platform.title()})",
                details={
                    'keyword_id': keyword_locked.id,
                    'keyword': keyword_locked.phrase,
                    'language': keyword_locked.language,
                    'platform': platform,
                    'status': f'{platform.title()} Service initialized successfully',
                    'channels_found': 0,  # Only store count
                }
            )
            SearchLog.create_search_log(keyword_activity.batch_id, f"Starting auto-execution for keyword '{keyword_locked.phrase}' (ID: {keyword_locked.id}) with language: {keyword_locked.language} on platform: {platform}")
            logger.info(f"Processing Keyword: '{keyword_locked.phrase}' (ID: {keyword_locked.id}) with language: {keyword_locked.language} on platform: {platform}")

            logger.info(f"  Validating settings for language: {keyword_locked.language} on platform: {platform}...")
            keyword_activity.details['status'] = 'Validating settings'
            keyword_activity.save()

            language_settings = SystemSettings.objects.filter(language=keyword_locked.language).first()
            search_regions = []
            days_list = []
            config_error = None

            if language_settings:
                search_regions = language_settings.regions if hasattr(language_settings, 'regions') and language_settings.regions else []
                days_list = language_settings.days if hasattr(language_settings, 'days') and language_settings.days else []
                logger.info(f"  Settings found: Regions={search_regions}, Days={days_list}")
            else:
                logger.info(f"  No system settings found for '{keyword_locked.language}'. Using keyword defaults.")
                search_regions = keyword_locked.regions if keyword_locked.regions else []
                days_list = [keyword_locked.days_before]

            if not isinstance(search_regions, list) or not search_regions:
                config_error = f"Configuration Error: No valid regions found for language '{keyword_locked.language}' on platform '{platform}'. Check System Settings or Keyword settings."
            elif not isinstance(days_list, list) or not days_list:
                config_error = f"Configuration Error: No valid 'days' list found for language '{keyword_locked.language}' on platform '{platform}'. Check System Settings or Keyword settings."

            if config_error:
                logger.error(f"  {config_error}")
                SearchLog.create_search_log(keyword_activity.batch_id, config_error, channel_id=None)
                keyword_activity.details['status'] = 'Skipped - Config Error'
                keyword_activity.mark_error(config_error)
                with transaction.atomic():
                    kw = Keyword.objects.get(pk=keyword.id)
                    kw.processing_status = Keyword.PROCESSING_SKIPPED
                    kw.error_message = config_error
                    kw.last_error_at = timezone.now()
                    kw.is_processing = False
                    kw.save()
                skipped_count += 1
                continue

            keyword_activity.details['status'] = 'Settings validated'
            keyword_activity.save()
            logger.info("  Settings validation successful.")

            all_channels_found = []
            total_results_count = 0
            region_day_errors = []

            import time
            for region in search_regions:
                for days in days_list:
                    loop_start_time = time.time()
                    logger.info(f"    Executing {platform} search: Region='{region}', Days={days}...")
                    keyword_activity.details['status'] = f'Searching {platform} region {region}, days {days}'
                    keyword_activity.save()
                    SearchLog.create_search_log(keyword_activity.batch_id, f"Starting {platform} search for region={region}, days={days}")

                    try:
                        results = search_service.search_channels(
                            keyword=keyword_locked.phrase,
                            region=region,
                            max_results=keyword_locked.max_results,
                            days_before=days,
                            language=keyword_locked.language,
                            batch_id=keyword_activity.batch_id,
                            company=execution_company,
                        )
                        region_day_channels = results.get('channels', [])
                        count = len(region_day_channels)
                        total_results_count += count
                        for channel in region_day_channels:
                            if not any(c.get('channel_id') == channel.get('channel_id') for c in all_channels_found):
                                all_channels_found.append(channel)
                        duration = time.time() - loop_start_time
                        logger.info(f"      Found {count} new {platform} channels in {duration:.2f}s.")
                        SearchLog.create_search_log(keyword_activity.batch_id, f"Completed {platform} search for region={region}, days={days}. Found {count} new channels.")
                    except Exception as search_error:
                        error_msg = f"Error during {platform} search for region={region}, days={days}: {str(search_error)}"
                        logger.error(f"Keyword '{keyword_locked.phrase}': {error_msg}", exc_info=True)
                        SearchLog.create_search_log(keyword_activity.batch_id, error_msg)
                        region_day_errors.append(error_msg)
                        
                        # Check if this is a quota/rate limit error
                        error_str = str(search_error).lower()
                        is_quota_error = False
                        
                        if platform == 'youtube' and ("quota" in error_str or "quotaExceeded" in error_str):
                            is_quota_error = True
                        elif platform == 'tiktok' and any(term in error_str for term in ["rate", "limit", "usage", "exceed"]):
                            is_quota_error = True
                            
                        if is_quota_error:
                            with transaction.atomic():
                                kw = Keyword.objects.get(pk=keyword.id)
                                kw.processing_status = Keyword.PROCESSING_ERROR
                                kw.error_message = f"API limit exceeded for {platform.title()} search with language '{keyword_locked.language}'"
                                kw.last_error_at = timezone.now()
                                kw.is_processing = False
                                kw.save()
                            break  # Exit the region/days loop
                        
                        # For non-quota errors, mark the keyword as error
                        with transaction.atomic():
                            kw = Keyword.objects.get(pk=keyword.id)
                            kw.processing_status = Keyword.PROCESSING_ERROR
                            kw.error_message = error_msg
                            kw.last_error_at = timezone.now()
                            kw.is_processing = False
                            kw.save()
                        continue

            # After the region/days loops, check if we should stop processing more keywords
            # due to quota/limit exhaustion for this language
            if region_day_errors and any("quota" in error.lower() or "quotaExceeded" in error or 
                                      "rate" in error.lower() or "limit" in error.lower() or 
                                      "usage" in error.lower() or "exceed" in error.lower() 
                                      for error in region_day_errors):
                logger.warning(f"Stopping keyword processing due to quota/limit exhaustion for language '{keyword_locked.language}'")
                # Mark this keyword as having quota/limit issues
                final_status = Keyword.PROCESSING_ERROR
                final_error_message = f"API limit exceeded for language '{keyword_locked.language}'"
                
                # Save the current keyword status
                with transaction.atomic():
                    kw = Keyword.objects.get(pk=keyword.id)
                    kw.processing_status = final_status
                    kw.error_message = final_error_message
                    kw.last_error_at = timezone.now()
                    kw.is_processing = False
                    kw.save()
                
                # Skip remaining keywords for this language
                continue

            final_status = Keyword.PROCESSING_COMPLETED
            final_error_message = None
            keyword_channels_found = len(all_channels_found)

            if region_day_errors:
                final_status = Keyword.PROCESSING_ERROR
                final_error_message = f"Completed with {len(region_day_errors)} errors"
                logger.error(f"  Keyword '{keyword_locked.phrase}' finished with errors on {platform}.")
                keyword_activity.details['status'] = 'Completed with errors'
                keyword_activity.details['channels_found'] = keyword_channels_found
                keyword_activity.details['error_count'] = len(region_day_errors)
                keyword_activity.mark_error(final_error_message)
                error_count += 1

            # Update the keyword status in database
            with transaction.atomic():
                kw = Keyword.objects.get(pk=keyword.id)
                kw.processing_status = final_status
                kw.error_message = final_error_message
                kw.last_error_at = timezone.now() if final_status == Keyword.PROCESSING_ERROR else None
                kw.is_processing = False
                kw.last_run = timezone.now()
                kw.save()
                
                if final_status == Keyword.PROCESSING_COMPLETED and keyword.processing_status in [Keyword.PROCESSING_ERROR, Keyword.PROCESSING_SKIPPED]:
                    logger.info(f"Cleared previous error status for keyword '{keyword.phrase}' (ID: {keyword.id}) after successful processing.")

            if final_status == Keyword.PROCESSING_COMPLETED and platform == 'youtube':
                if keyword_locked.language:
                    active_key = YouTubeApiKey.get_active_key_for_language(keyword_locked.language)
                else:
                    active_key = YouTubeApiKey.get_active_key()
                record_api_key_keyword_success(active_key)

        except Exception as outer_error:
            error_msg = f"Critical error processing keyword '{keyword.phrase}' (ID: {keyword.id}): {str(outer_error)}"
            logger.error(error_msg, exc_info=True)
            if keyword_activity:
                SearchLog.create_search_log(keyword_activity.batch_id, f"Critical error: {str(outer_error)}")
                keyword_activity.details['status'] = 'Critical error'
                keyword_activity.mark_error(error_msg)
            try:
                with transaction.atomic():
                    kw = Keyword.objects.get(pk=keyword.id)
                    kw.processing_status = Keyword.PROCESSING_ERROR
                    kw.error_message = error_msg
                    kw.last_error_at = timezone.now()
                    kw.is_processing = False
                    kw.save()
            except Keyword.DoesNotExist:
                logger.error(f"Keyword {keyword.id} not found during error handling.")
            except Exception as db_error:
                logger.error(f"Failed to update keyword {keyword.id} status during error handling: {db_error}")
            error_count += 1
            continue

    logger.info("--------------------")
    logger.info("Auto Execution Summary:")
    logger.info(f"  Processed: {processed_count}")
    logger.info(f"  Skipped:   {skipped_count}")
    logger.info(f"  Errors:    {error_count}")
    logger.info(f"  Total Channels Found: {total_channels_found}")
    logger.info("--------------------")

    main_activity.details['status'] = 'Completed'
    main_activity.details['processed_count'] = processed_count
    main_activity.details['skipped_count'] = skipped_count
    main_activity.details['error_count'] = error_count
    main_activity.details['total_channels_found'] = total_channels_found
    
    if error_count > 0 or skipped_count > 0:
        main_activity.mark_error("Completed with errors or skips.")
    else:
        main_activity.mark_success()

    logger.info("Auto execution run finished.")

@shared_task
def reset_all_youtube_api_keys():
    """Reset all YouTube API keys at midnight."""
    logger.info("Making all YouTube API keys available and inactive (resetting quotas)...")
    
    try:
        # Mark all keys as available (quota reset) AND inactive (fresh start)
        updated_count = YouTubeApiKey.objects.update(
            is_available=True,
            is_active=False       
        )
        logger.info(f"Successfully reset {updated_count} API keys (made available and inactive).")
        
        return f"Reset {updated_count} API keys successfully"
        
    except Exception as e:
        error_msg = f"Failed to reset API keys: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return error_msg

@shared_task
def cleanup_old_search_logs():
    """
    Delete SearchLog entries that are older than 2 days.
    Processes deletions in batches to avoid database performance issues.
    """
    from django.db.models import Count
    
    logger.info("Starting cleanup of old SearchLog entries...")
    
    try:
        # Calculate the cutoff date (2 days ago)
        cutoff_date = timezone.now() - timedelta(days=2)
        logger.info(f"Deleting SearchLog entries older than: {cutoff_date}")
        
        # Count total records to be deleted
        total_to_delete = SearchLog.objects.filter(timestamp__lt=cutoff_date).count()
        logger.info(f"Total SearchLog entries to delete: {total_to_delete}")
        
        if total_to_delete == 0:
            logger.info("No old SearchLog entries found to delete.")
            return "No old SearchLog entries found to delete"
        
        # Process deletions in batches
        batch_size = 500  # Delete 1000 records at a time
        deleted_count = 0
        batch_number = 1
        
        while True:
            # Get IDs of records to delete in this batch
            batch_ids = list(
                SearchLog.objects.filter(timestamp__lt=cutoff_date)
                .values_list('id', flat=True)[:batch_size]
            )
            
            if not batch_ids:
                break  # No more records to delete
            
            # Delete the batch
            with transaction.atomic():
                batch_deleted = SearchLog.objects.filter(id__in=batch_ids).delete()[0]
                deleted_count += batch_deleted
                
            logger.info(f"Batch {batch_number}: Deleted {batch_deleted} SearchLog entries (Total: {deleted_count}/{total_to_delete})")
            batch_number += 1
            
            # Small delay to avoid overwhelming the database
            import time
            time.sleep(0.1)  # 100ms delay between batches
        
        logger.info(f"Successfully deleted {deleted_count} old SearchLog entries.")
        return f"Successfully deleted {deleted_count} old SearchLog entries"
        
    except Exception as e:
        error_msg = f"Failed to cleanup old SearchLog entries: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return error_msg

@shared_task(bind=True)
def refresh_category_async(self, filters, user_id):
    """
    Asynchronous Celery task to refresh category, about, and tags for filtered channels.
    """
    # Import services inside the task to avoid circular imports
    from core.services.xai_service import XAIService
    from core.services.about_service import AboutService
    from core.views.channels import _get_filtered_channels

    # Create a QueryDict-like wrapper to handle getlist method
    class FilterWrapper:
        def __init__(self, filters_dict):
            self.filters_dict = filters_dict or {}
        
        def get(self, key, default=None):
            return self.filters_dict.get(key, default)
        
        def getlist(self, key):
            value = self.filters_dict.get(key)
            if isinstance(value, list):
                return value
            elif value is not None:
                return [value]
            return []
        
        def __contains__(self, key):
            return key in self.filters_dict
    
    # Wrap the filters to make them compatible with _get_filtered_channels
    wrapped_filters = FilterWrapper(filters)

    activity = ActivityLog.create_activity(
        user_id=user_id,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Refresh category, about, and tags for filtered channels (Async)",
        details={'batch_refresh': True, 'category_about_tags': True, 'task_id': self.request.id}
    )

    try:
        SearchLog.create_refresh_log(batch_id=activity.batch_id, status="started")
        
        logger.debug("Received filters for category/about/tags refresh: %s", filters)

        request_like = SimpleNamespace(active_company=get_active_company_for_user(activity.user))

        # Apply filters using the shared helper function with tenant context
        queryset = _get_filtered_channels(wrapped_filters, request_like)

        # Process all filtered channels (with a reasonable safety limit)
        total_filtered = queryset.count()
        logger.info(f"Total filtered channels: {total_filtered}")
        
        if total_filtered > 3000:
            # Apply a reasonable limit for performance
            channels = queryset.order_by('data_refreshed_at')[:3000]
            logger.info(f"Limited to first 3000 channels for performance")
        else:
            # Process all filtered channels
            channels = queryset.order_by('data_refreshed_at')
        
        actual_count = len(channels)  # Get the actual number of channels being refreshed
        logger.info(f"Processing {actual_count} channels for category/about/tags refresh")

        xai_service = XAIService()
        about_service = AboutService()  # This handles category generation
        success_count = 0
        error_count = 0

        for i, channel in enumerate(channels):
            try:
                logger.info(f"Processing channel {i+1}/{actual_count}: {channel.channel_name}")
                
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"started category/about/tags refresh for channel {i+1} of {actual_count}"
                )

                # Get recent videos for category generation
                recent_videos = xai_service.get_channel_video_titles(channel.channel_id)
                
                # Generate about, about_tags, and category in one call
                about_result = about_service.generate_about_and_tags(
                    channel_name=channel.channel_name,
                    channel_description=channel.channel_description,
                    latest_videos=recent_videos
                )
                
                # Update all three fields: about, tags, and category
                channel.about = about_result.get('about', '')
                
                # Parse about_tags string into list for tags field
                about_tags_str = about_result.get('about_tags', '')
                if about_tags_str:
                    about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                    channel.tags = about_tags_list
                else:
                    channel.tags = []
                
                # Update category
                if about_result.get('category'):
                    channel.relevant_category = about_result['category']
                
                # Update language from AboutService result
                detected_language = about_result.get('language', '')
                if detected_language:
                    channel.channel_language = detected_language
                    logger.info(f"Updated channel language to '{detected_language}' for channel {channel.channel_id}")
                
                # Save all updates
                channel.save()

                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"completed category/about/tags refresh for channel {i+1} of {actual_count}"
                )
                success_count += 1
                logger.info(f"Successfully updated channel {i+1}/{actual_count}")

            except Exception as e:
                logger.error(f"Category/about/tags refresh error for channel {channel.channel_id}: {str(e)}")
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"failed category/about/tags refresh for channel {i+1} of {actual_count}: {str(e)}"
                )
                error_count += 1

        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"completed with {success_count} successes and {error_count} errors"
        )
        activity.mark_success({
            'channels_processed': actual_count,
            'success_count': success_count,
            'error_count': error_count
        })

        message = f"Refreshed category, about, and tags for {success_count} channels successfully. {error_count} failed."
        logger.info(f"Async category refresh completed: {message}")

        return {
            'status': 'success',
            'message': message,
            'batch_id': str(activity.batch_id),
            'total': actual_count,
            'success_count': success_count,
            'error_count': error_count,
            'skipped_count': 0
        }

    except Exception as e:
        logger.error(f"Batch category/about/tags refresh error: {str(e)}")
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"failed: {str(e)}"
        )
        activity.mark_error(str(e))
        return {
            'status': 'error',
            'message': f"Error during category/about/tags refresh: {str(e)}",
            'batch_id': str(activity.batch_id)
        }

@shared_task(bind=True)
def refresh_language_async(self, filters, user_id):
    """
    Asynchronous Celery task to refresh language for filtered channels.
    """
    from core.services.language_service import LanguageService
    from core.services.xai_service import XAIService
    from core.views.channels import _get_filtered_channels

    class FilterWrapper:
        def __init__(self, filters_dict):
            self.filters_dict = filters_dict or {}
        
        def get(self, key, default=None):
            return self.filters_dict.get(key, default)
        
        def getlist(self, key):
            value = self.filters_dict.get(key)
            if isinstance(value, list):
                return value
            elif value is not None:
                return [value]
            return []
        
        def __contains__(self, key):
            return key in self.filters_dict

    wrapped_filters = FilterWrapper(filters)

    activity = ActivityLog.create_activity(
        user_id=user_id,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Refresh language for filtered channels (Async)",
        details={'batch_refresh': True, 'language_only': True, 'task_id': self.request.id}
    )

    try:
        SearchLog.create_refresh_log(batch_id=activity.batch_id, status="started")
        logger.debug("Received filters for language refresh: %s", filters)

        request_like = SimpleNamespace(active_company=get_active_company_for_user(activity.user))
        queryset = _get_filtered_channels(wrapped_filters, request_like)
        total_filtered = queryset.count()
        logger.info(f"Total filtered channels: {total_filtered}")

        if total_filtered > 2000:
            channels = queryset.order_by('data_refreshed_at')[:2000]
            logger.info(f"Limited to first 2000 channels for performance")
        else:
            channels = queryset.order_by('data_refreshed_at')

        actual_count = len(channels)
        logger.info(f"Processing {actual_count} channels for language refresh")

        language_service = LanguageService()
        xai_service = XAIService()
        success_count = 0
        error_count = 0

        for i, channel in enumerate(channels):
            try:
                logger.info(f"Processing channel {i+1}/{actual_count}: {channel.channel_name}")
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"started language refresh for channel {i+1} of {actual_count}"
                )

                # Get recent videos for language detection
                recent_videos = xai_service.get_channel_video_titles(channel.channel_id)
                # Detect language using LanguageService
                detected_language = language_service.detect_language(
                    channel_description=channel.channel_description,
                    video_titles=recent_videos
                )
                if detected_language:
                    channel.channel_language = detected_language
                    logger.info(f"Updated channel language to '{detected_language}' for channel {channel.channel_id}")

                channel.save()

                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"completed language refresh for channel {i+1} of {actual_count}"
                )
                success_count += 1
                logger.info(f"Successfully updated language for channel {i+1}/{actual_count}")

            except Exception as e:
                logger.error(f"Language refresh error for channel {getattr(channel, 'channel_id', 'unknown')}: {str(e)}")
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=getattr(channel, 'channel_id', None),
                    status=f"failed language refresh for channel {i+1} of {actual_count}: {str(e)}"
                )
                error_count += 1

        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"completed with {success_count} successes and {error_count} errors"
        )
        activity.mark_success({
            'channels_processed': actual_count,
            'success_count': success_count,
            'error_count': error_count
        })

        message = f"Refreshed language for {success_count} channels successfully. {error_count} failed."
        logger.info(f"Async language refresh completed: {message}")

        return {
            'status': 'success',
            'message': message,
            'batch_id': str(activity.batch_id),
            'total': actual_count,
            'success_count': success_count,
            'error_count': error_count,
            'skipped_count': 0
        }

    except Exception as e:
        logger.error(f"Batch language refresh error: {str(e)}")
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"failed: {str(e)}"
        )
        activity.mark_error(str(e))
        return {
            'status': 'error',
            'message': f"Error during language refresh: {str(e)}",
            'batch_id': str(activity.batch_id)
        }
