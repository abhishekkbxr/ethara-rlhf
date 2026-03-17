import csv
import logging
import json
from datetime import timedelta, datetime, date, time
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Avg, Count, Q
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.conf import settings # Import settings
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.core.cache import cache

from youtube_channel_finder.settings import ADMIN_EMAIL
from core.services.xai_service import XAIService
from core.services.about_service import AboutService
from core.services.category_service import CategoryService
from core.services.tag_service import TagService
from core.services.channel_list_service import (
    CHANNEL_TOTAL_COUNT_WARM_DEBOUNCE_SECONDS,
    build_channels_querystring,
    get_channel_total_count_warm_debounce_key,
    normalize_channel_page_number,
    build_channels_page,
    DEFAULT_CHANNEL_SORT_BY,
    DEFAULT_CHANNEL_SORT_ORDER,
    get_channels_filter_metadata,
    get_tag_group_map,
    is_default_channels_listing,
)
from core.services.cache_utils import get_shared_cache
from core.models import (
    ActivityLog,
    Campaign,
    CampaignChannel,
    SearchResult,
    SearchLog,
    Video,
    VideoDelivery,
    Keyword,
    Tag,
    Deal,
    Payment # Ensure Payment is imported
)
from core.models import Settings as CoreSettings
from core.services.youtube_service import YouTubeService
from core.company_scope import scoped_queryset
from constants.constants import Relevant_CATEGORIES, YOUTUBE_CHANNEL_CATEGORIES  # Update this import


logger = logging.getLogger(__name__)
shared_cache = get_shared_cache()


def _search_result_queryset(request=None):
    if request is None:
        return SearchResult.objects.all()
    return scoped_queryset(SearchResult.objects.all(), request)


def _keyword_queryset(request=None):
    if request is None:
        return Keyword.objects.all()
    return scoped_queryset(Keyword.objects.all(), request)


def _date_to_datetime_range(filter_date):
    start = timezone.make_aware(
        datetime.combine(filter_date, time.min),
        timezone.get_current_timezone(),
    )
    end = start + timedelta(days=1)
    return start, end


def _get_filtered_channels(filters, request=None):
    """
    Applies filters to the SearchResult queryset based on a dictionary of filter parameters.
    Returns the filtered queryset.
    """
    queryset = _search_result_queryset(request)

    # Extract filter values
    user_filter = filters.get('user')
    batch_id_filter = filters.get('batch_id')
    campaign_id_filter = filters.get('campaign_id')
    min_views_filter = filters.get('min_views')
    max_views_filter = filters.get('max_views')
    min_videos_filter = filters.get('min_videos')
    min_subscribers_filter = filters.get('min_subscribers')
    max_subscribers_filter = filters.get('max_subscribers')
    min_cv_ratio_filter = filters.get('min_cv_ratio')
    channel_id_filter = filters.get('channel_id')
    channel_name_filter = filters.get('channel_name_status')  # Add channel name filter
    is_eligible_filter = filters.get('is_eligible')
    is_relevant_filter = filters.get('is_relevant')
    is_relevant_text_filter = filters.get('is_relevant_text')
    # Robustly handle relevant_category as list or string
    if hasattr(filters, 'getlist'):
        relevant_category_filter = filters.getlist('relevant_category')
    else:
        relevant_category_filter = filters.get('relevant_category', [])
        if isinstance(relevant_category_filter, str):
            relevant_category_filter = [relevant_category_filter]
        elif not relevant_category_filter:
            relevant_category_filter = []
    country_filter = filters.get('country')
    language_filter = filters.get('language')
    email_status_filter = filters.get('email_status')
    updated_at_filter = filters.get('updated_at_filter')
    custom_date_from_filter = filters.get('custom_date_from')
    custom_date_to_filter = filters.get('custom_date_to')
    use_case_filter = filters.get('use_case')
    tags_filter = filters.get('tags')
    platform_filter = filters.get('platform')  # Add platform filter

    # Apply filters
    if user_filter:
        user_batch_ids = ActivityLog.objects.filter(user__username=user_filter).values_list('batch_id', flat=True).distinct()
        queryset = queryset.filter(batch_id__in=user_batch_ids)

    if batch_id_filter:
        queryset = queryset.filter(batch_id=batch_id_filter)

    if campaign_id_filter:
        try:
            campaign_id = int(campaign_id_filter)
            if campaign_id == -1:
                queryset = queryset.filter(campaignchannel__isnull=True)
            elif campaign_id == -2:
                queryset = queryset.filter(campaignchannel__isnull=False).distinct()
            elif campaign_id > 0:
                queryset = queryset.filter(campaignchannel__campaign_id=campaign_id).distinct()
        except (ValueError, TypeError):
            pass

    if min_views_filter:
        try:
            queryset = queryset.filter(median_views__gte=int(min_views_filter))
        except (ValueError, TypeError):
            pass

    if min_subscribers_filter:
        try:
            queryset = queryset.filter(subscriber_count__gte=int(min_subscribers_filter))
        except (ValueError, TypeError):
            pass

    if max_subscribers_filter:
        try:
            queryset = queryset.filter(subscriber_count__lte=int(max_subscribers_filter))
        except (ValueError, TypeError):
            pass

    if max_views_filter:
        try:
            queryset = queryset.filter(median_views__lte=int(max_views_filter))
        except (ValueError, TypeError):
            pass

    if min_videos_filter:
        try:
            queryset = queryset.filter(videos_count_last_month__gte=int(min_videos_filter))
        except (ValueError, TypeError):
            pass

    if min_cv_ratio_filter:
        try:
            queryset = queryset.filter(comments_views_ratio__gte=float(min_cv_ratio_filter))
        except (ValueError, TypeError):
            pass

    if channel_id_filter:
        queryset = queryset.filter(channel_id__iexact=channel_id_filter.strip())

    # Add channel name filter logic
    if channel_name_filter == 'present':
        queryset = queryset.filter(channel_name__isnull=False).exclude(channel_name__exact='')
    elif channel_name_filter == 'absent':
        queryset = queryset.filter(Q(channel_name__isnull=True) | Q(channel_name__exact=''))

    if is_eligible_filter == 'true':
        queryset = queryset.filter(is_eligible=True)
    elif is_eligible_filter == 'false':
        queryset = queryset.filter(is_eligible=False)

    if is_relevant_filter == 'true':
        queryset = queryset.filter(is_relevant=True)
    elif is_relevant_filter == 'false':
        queryset = queryset.filter(is_relevant=False)

    if is_relevant_text_filter:
        normalized_relevance_text = is_relevant_text_filter.strip().lower()
        if normalized_relevance_text == 'relevant':
            queryset = queryset.filter(relevant_category__in=Relevant_CATEGORIES)
        elif normalized_relevance_text == 'not relevant':
            queryset = queryset.filter(relevant_category__isnull=False).exclude(
                relevant_category__exact=''
            ).exclude(relevant_category__in=Relevant_CATEGORIES)
        else:
            queryset = queryset.filter(is_relevant_text=is_relevant_text_filter)

    if relevant_category_filter:
        if 'no_category' in relevant_category_filter:
            # Filter channels with no category (null or empty string)
            queryset = queryset.filter(Q(relevant_category__isnull=True) | Q(relevant_category__exact=''))
        elif 'all_categories' in relevant_category_filter:
            # Filter channels that have any category assigned
            queryset = queryset.filter(relevant_category__isnull=False).exclude(relevant_category__exact='')
        else:
            queryset = queryset.filter(relevant_category__in=relevant_category_filter)

    if country_filter:
        if country_filter == 'null':
            queryset = queryset.filter(channel_country__isnull=True)
        else:
            queryset = queryset.filter(channel_country=country_filter)

    if language_filter:
        if language_filter == 'NA':
            queryset = queryset.filter(channel_language__isnull=True)
        else:
            queryset = queryset.filter(channel_language=language_filter)

    if email_status_filter:
        if email_status_filter == 'null':
            queryset = queryset.filter(email_status__isnull=True)
        else:
            queryset = queryset.filter(email_status=email_status_filter)

    if updated_at_filter:
        today = timezone.now().date()
        if updated_at_filter == 'today':
            start, end = _date_to_datetime_range(today)
            queryset = queryset.filter(data_refreshed_at__gte=start, data_refreshed_at__lt=end)
        elif updated_at_filter == 'yesterday':
            start, end = _date_to_datetime_range(today - timedelta(days=1))
            queryset = queryset.filter(data_refreshed_at__gte=start, data_refreshed_at__lt=end)
        elif updated_at_filter == 'this_week':
            start_of_week = today - timedelta(days=today.weekday())
            start, _ = _date_to_datetime_range(start_of_week)
            queryset = queryset.filter(data_refreshed_at__gte=start)
        elif updated_at_filter == 'this_month':
            start_of_month = today.replace(day=1)
            start, _ = _date_to_datetime_range(start_of_month)
            queryset = queryset.filter(data_refreshed_at__gte=start)
        elif updated_at_filter == 'custom':
            if custom_date_from_filter:
                try:
                    custom_from = date.fromisoformat(custom_date_from_filter)
                except (TypeError, ValueError):
                    custom_from = None
                if custom_from is not None:
                    start, _ = _date_to_datetime_range(custom_from)
                    queryset = queryset.filter(data_refreshed_at__gte=start)
            if custom_date_to_filter:
                try:
                    custom_to = date.fromisoformat(custom_date_to_filter)
                except (TypeError, ValueError):
                    custom_to = None
                if custom_to is not None:
                    _, end = _date_to_datetime_range(custom_to)
                    queryset = queryset.filter(data_refreshed_at__lt=end)

    if use_case_filter:
        matching_keywords = _keyword_queryset(request).filter(
            use_case=use_case_filter
        ).values_list('phrase', flat=True)
        queryset = queryset.filter(keyword__in=matching_keywords)

    if tags_filter:
        if tags_filter == 'no_tags':
            queryset = queryset.filter(Q(tags__isnull=True) | Q(tags=[]))
        else:
            group_tags = set(get_tag_group_map().get(tags_filter, []))
            if group_tags:
                tag_queries = Q()
                for tag in group_tags:
                    tag_queries |= Q(tags__contains=[tag])
                queryset = queryset.filter(tag_queries)

    # Add platform filter logic
    if platform_filter:
        queryset = queryset.filter(platform=platform_filter)

    # Update tag filtering to handle groups
    tag_group = filters.get('tag_group')
    if tag_group:
        if tag_group == 'no_tags':
            queryset = queryset.filter(Q(tags__isnull=True) | Q(tags=[]))
        else:
            all_group_tags = get_tag_group_map().get(tag_group, [])
            if all_group_tags:
                tag_queries = Q()
                for tag in all_group_tags:
                    tag_queries |= Q(tags__contains=[tag])
                queryset = queryset.filter(tag_queries)
    return queryset
@login_required
def channels_list(request):
    """List and filter channels based on GET parameters."""
    # Get filter parameters from GET request
    filters = request.GET  # Use the QueryDict directly to preserve multiple values
    sort_by = filters.get('sort_by', DEFAULT_CHANNEL_SORT_BY)
    sort_order = filters.get('sort_order', DEFAULT_CHANNEL_SORT_ORDER)

    # Get base queryset

    # Apply filters using the helper function
    queryset = _get_filtered_channels(filters, request)

    # Clear any prior cached export filters to avoid session bloat
    request.session.pop('filtered_channel_ids', None)
    request.session.pop('filter_hash', None)

    page_number = request.GET.get('page')
    active_company = getattr(request, "active_company", None)
    page_number = normalize_channel_page_number(page_number)

    page_obj = build_channels_page(
        queryset,
        page_number=page_number,
        active_company=active_company,
        use_cached_default=is_default_channels_listing(filters),
        sort_by=sort_by,
        sort_order=sort_order,
    )
    if page_obj.total_count_cache_missing and active_company is not None:
        warm_cache_key = get_channel_total_count_warm_debounce_key(active_company)
        if shared_cache.add(warm_cache_key, True, CHANNEL_TOTAL_COUNT_WARM_DEBOUNCE_SECONDS):
            from core.tasks import warm_channel_total_count_for_company

            warm_channel_total_count_for_company.delay(company_id=active_company.id)

    metadata = get_channels_filter_metadata(active_company)
    pagination_querystring = build_channels_querystring(request.GET, exclude={"page"})

    # In the channels_list view, add this before creating the context
    selected_categories = request.GET.getlist('relevant_category')

    context = {
        'page_obj': page_obj,
        'users': metadata['users'],
        'all_campaigns': metadata['all_campaigns'],
        'categories': metadata['categories'],
        'use_cases': metadata['use_cases'],
        'tags': metadata['all_tags'],
        'current_filters': request.GET,
        'relevant_categories': Relevant_CATEGORIES,  # Keep this for backward compatibility
        'selected_categories': selected_categories,
        'tag_groups': metadata['tag_groups'],
        'all_tags': metadata['all_tags'],
        'pagination_querystring': pagination_querystring,
    }

    return render(request, 'channels_list.html', context)

@login_required
def channel_detail(request, channel_id):
    """Display detailed information about a channel."""
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)
    videos = Video.objects.filter(channel_id=channel.channel_id).order_by('-published_at')
    channel_campaigns = CampaignChannel.objects.filter(search_result=channel).select_related('campaign', 'deal')
    all_campaigns = scoped_queryset(Campaign.objects.filter(owner=request.user), request)

    context = {
        'channel': channel,
        'videos': videos,
        'channel_campaigns': channel_campaigns,
        'all_campaigns': all_campaigns
    }

    return render(request, 'channel_detail.html', context)

@login_required
def update_channel_email(request, channel_id):
    """Update a channel's email address."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Only POST requests allowed'}, status=405)

    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)
    
    try:
        data = json.loads(request.body)
        new_email = data.get('email')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON'}, status=400)

    # Handle empty email string - treat as clearing the email
    if new_email is not None and not new_email.strip():
        new_email = None # Store as None if cleared

    # Validate only if email is not None
    if new_email:
        try:
            validate_email(new_email)
        except ValidationError:
            return JsonResponse({'status': 'error', 'message': 'Invalid email format'}, status=400)
    # No need for 'Email is required' check if clearing is allowed
    # The redundant validation block below was removed as it caused errors when new_email was None.

    # Create activity log
    activity = ActivityLog.create_activity(
        user_id=request.user.id,
        activity_type=ActivityLog.TYPE_OTHER,
        title=f"Updated email for channel {channel.channel_name}",
        details={
            'old_email': channel.channel_email,
            'new_email': new_email
        }
    )

    try:
        channel.channel_email = new_email
        # Update email_status based on the new email value
        if new_email:
            channel.email_status = 'Available'
        else:
            # If email is cleared, set status to None unless it was explicitly 'Not found' before
            if channel.email_status != 'Not found':
                 channel.email_status = None # Represent 'Not Set' as null
        channel.save()
        activity.mark_success({'new_email': new_email, 'new_status': channel.email_status})
        return JsonResponse({'status': 'success', 'message': 'Email updated successfully', 'email_status': channel.email_status})
    except Exception as e:
        activity.mark_error(str(e))
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@login_required
def refresh_channel(request, channel_id):
    """Refresh channel data from YouTube API and update relevance."""
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)
    activity = ActivityLog.create_activity(
        user_id=request.user.id,
        activity_type=ActivityLog.TYPE_REFRESH,
        title=f"Refresh channel {channel.channel_name}",
        details={'channel_id': channel.channel_id}
    )

    try:
        # Pass channel language, defaulting to 'en' if not present
        youtube_service = YouTubeService(
            user=request.user,
            language=channel.channel_language or 'en',
            company=getattr(request, 'active_company', None),
        )
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            channel_id=channel.channel_id,
            status="started"
        )

        channel_data = youtube_service.get_channel_details(channel.channel_id)

        if channel_data:
            channel.subscriber_count = channel_data.get('subscriber_count', channel.subscriber_count)
            channel.videos_count_last_month = channel_data.get('videos_count_last_month', channel.videos_count_last_month)
            channel.avg_views_last_month = channel_data.get('avg_views_last_month', channel.avg_views_last_month)
            channel.max_views = channel_data.get('max_views', channel.max_views)
            channel.median_views = channel_data.get('median_views', channel.median_views)
            channel.p90_views = channel_data.get('p90_views', channel.p90_views)
            channel.p30_views = channel_data.get('p30_views', channel.p30_views)
            channel.median_comments = channel_data.get('median_comments', channel.median_comments)
            channel.comments_views_ratio = channel_data.get('comments_views_ratio', channel.comments_views_ratio)
            channel.data_refreshed_at = timezone.now()
            # Update description field directly
            channel.channel_description = channel_data.get('channel_description', channel.channel_description) # Use direct field
            channel.save()

            settings_obj = CoreSettings.get_current()
            is_eligible, reason = settings_obj.is_channel_eligible(
                channel_country=channel.channel_country,
                median_views=channel.median_views,
                comments_views_ratio=channel.comments_views_ratio,
                subscriber_count=channel.subscriber_count,
                videos_count_last_month=channel.videos_count_last_month
            )

            channel.is_eligible = is_eligible
            channel.ineligible_reason = reason if not is_eligible else ''
            channel.save() # Save eligibility status

            # --- Relevance Check (if eligible) ---
            relevance_updated = False
            if channel.is_eligible:
                try:
                    xai_service = XAIService()
                    about_service = AboutService()  # This now handles category generation internally
                    recent_videos = xai_service.get_channel_video_titles(channel.channel_id)
                    
                    # Prepare channel data dictionary for relevance check
                    channel_data_for_relevance = {
                        'channel_id': channel.channel_id,
                        'channel_name': channel.channel_name,
                        'channel_description': channel.channel_description,
                        'channel_country': channel.channel_country,
                        'channel_language': channel.channel_language,
                        'subscriber_count': channel.subscriber_count,
                        'median_views': channel.median_views,
                        'comments_views_ratio': channel.comments_views_ratio,
                        'videos_count_last_month': channel.videos_count_last_month,
                    }

                    # Generate about, about_tags, and category in one call
                    about_result = about_service.generate_about_and_tags(
                        channel_name=channel.channel_name,
                        channel_description=channel.channel_description,
                        latest_videos=recent_videos
                    )
                    
                    # Update channel with about description, tags, and category
                    channel.about = about_result.get('about', '')
                    # Parse about_tags string into list for tags field
                    about_tags_str = about_result.get('about_tags', '')
                    if about_tags_str:
                        about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                        channel.tags = about_tags_list
                    else:
                        channel.tags = []

                    relevance_result = xai_service.evaluate_channel_relevance(
                        channel_data_for_relevance,
                        recent_videos,
                        batch_id=activity.batch_id,
                        current_index=1,
                        total_channels=1
                    )

                    channel.is_relevant = relevance_result.get('is_relevant', channel.is_relevant)
                    # Use the generated category instead of the relevance category
                    channel.relevant_category = about_result.get('category', '') or relevance_result.get('relevant_category', channel.relevant_category)
                    channel.not_relevant_reason = relevance_result.get('not_relevant_reason', channel.not_relevant_reason)
                    channel.channel_language = about_result.get('language', channel.channel_language)
                    channel.save()  # Save all updates including about, tags, and category
                    relevance_updated = True
                    logger.info(f"Relevance, about, tags, and category updated for channel {channel.channel_id}: Relevant={channel.is_relevant}, Category='{channel.relevant_category}', About='{channel.about}', Tags={channel.tags}")

                except Exception as relevance_error:
                    logger.error(f"Error updating relevance/about/tags/category for channel {channel.channel_id}: {str(relevance_error)}")
                    messages.warning(request, f"Channel stats refreshed, but failed to update relevance/about/tags/category: {str(relevance_error)}")
                    SearchLog.create_refresh_log(
                        batch_id=activity.batch_id,
                        channel_id=channel.channel_id,
                        status=f"failed relevance/about/tags/category check: {str(relevance_error)}"
                    )
            # --- End Relevance Check ---


            SearchLog.create_refresh_log(
                batch_id=activity.batch_id,
                channel_id=channel.channel_id,
                status="completed"
            )
            success_details = {
                'subscriber_count': channel.subscriber_count,
                'median_views': channel.median_views,
                'is_eligible': channel.is_eligible,
            }
            if relevance_updated:
                 success_details.update({
                     'is_relevant': channel.is_relevant,
                     'relevant_category': channel.relevant_category
                 })
            activity.mark_success(success_details)
            
            success_message = f"Successfully refreshed data for {channel.channel_name}."
            if relevance_updated:
                success_message += f" Relevance updated: {'Relevant' if channel.is_relevant else 'Not Relevant'} ({channel.relevant_category or 'N/A'})."
            messages.success(request, success_message)
        else:
            SearchLog.create_refresh_log(
                batch_id=activity.batch_id,
                channel_id=channel.channel_id,
                status="failed: No data returned from YouTube API"
            )
            activity.mark_error("No data returned from YouTube API")
            messages.error(request, "Failed to refresh channel data: No data returned from YouTube API")

    except Exception as e:
        logger.error(f"Refresh error for channel {channel.channel_id}: {str(e)}")
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            channel_id=channel.channel_id,
            status=f"failed: {str(e)}"
        )
        activity.mark_error(str(e))
        messages.error(request, f"Error refreshing channel data: {str(e)}")

    return redirect('core:channel_detail', channel_id=channel_id)


@login_required
def refresh_all_channels(request):
    """Refresh data for filtered channels."""
    activity = ActivityLog.create_activity(
        user_id=request.user.id,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Refresh filtered channels",
        details={'batch_refresh': True}
    )

    try:
        SearchLog.create_refresh_log(batch_id=activity.batch_id, status="started")

        # Parse filters from request body
        try:
            data = json.loads(request.body)
            filters = data.get('filters', {})
            logger.debug("Received filters for refresh: %s", filters)
        except Exception as e:
            logger.warning("Failed to parse filters for refresh: %s", str(e))
            filters = {} # Default to no filters if parsing fails

        # Apply filters using the shared helper function
        queryset = _get_filtered_channels(filters, request)

        # Limit to 50 oldest refreshed channels matching filters
        channels = queryset.order_by('data_refreshed_at')[:500]
        actual_count = len(channels)  # Get the actual number of channels being refreshed

        xai_service = XAIService() # Instantiate xAI service once
        success_count = 0
        error_count = 0
        relevance_error_count = 0 # Track relevance errors separately

        for i, channel in enumerate(channels):
            try:
                # Create YouTube service with channel-specific language, defaulting to 'en'
                youtube_service = YouTubeService(
                    user=request.user,
                    language=channel.channel_language or 'en',
                    company=channel.company or getattr(request, 'active_company', None),
                )
                
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"started channel {i+1} of {len(channels)}"
                )

                channel_data = youtube_service.get_channel_details(channel.channel_id)

                if channel_data:
                    channel.subscriber_count = channel_data.get('subscriber_count', channel.subscriber_count)
                    channel.videos_count_last_month = channel_data.get('videos_count_last_month', channel.videos_count_last_month)
                    channel.avg_views_last_month = channel_data.get('avg_views_last_month', channel.avg_views_last_month)
                    channel.max_views = channel_data.get('max_views', channel.max_views)
                    channel.median_views = channel_data.get('median_views', channel.median_views)
                    channel.p90_views = channel_data.get('p90_views', channel.p90_views)
                    channel.p30_views = channel_data.get('p30_views', channel.p30_views)
                    channel.median_comments = channel_data.get('median_comments', channel.median_comments)
                    channel.comments_views_ratio = channel_data.get('comments_views_ratio', channel.comments_views_ratio)
                    channel.data_refreshed_at = timezone.now()
                    # Update description field directly
                    channel.channel_description = channel_data.get('channel_description', channel.channel_description) # Use direct field
                    channel.save()

                    settings_obj = CoreSettings.get_current()
                    is_eligible, reason = settings_obj.is_channel_eligible(
                        channel_country=channel.channel_country,
                        median_views=channel.median_views,
                        comments_views_ratio=channel.comments_views_ratio,
                        subscriber_count=channel.subscriber_count,
                        videos_count_last_month=channel.videos_count_last_month
                    )
                    channel.is_eligible = is_eligible
                    channel.ineligible_reason = reason if not is_eligible else ''
                    channel.save() # Save eligibility

                    # --- Relevance Check (if eligible) ---
                    relevance_updated_this_channel = False
                    if channel.is_eligible:
                        try:
                            xai_service = XAIService()
                            about_service = AboutService()  # This now handles category generation internally
                            recent_videos = xai_service.get_channel_video_titles(channel.channel_id)
                            channel_data_for_relevance = {
                                'channel_id': channel.channel_id,
                                'channel_name': channel.channel_name,
                                'channel_description': channel.channel_description,
                                'channel_country': channel.channel_country,
                                'channel_language': channel.channel_language,
                                'subscriber_count': channel.subscriber_count,
                                'median_views': channel.median_views,
                                'comments_views_ratio': channel.comments_views_ratio,
                                'videos_count_last_month': channel.videos_count_last_month,
                            }

                            # Generate about, about_tags, and category in one call
                            about_result = about_service.generate_about_and_tags(
                                channel_name=channel.channel_name,
                                channel_description=channel.channel_description,
                                latest_videos=recent_videos
                            )
                            
                            # Update channel with about description, tags, and category
                            channel.about = about_result.get('about', '')
                            # Parse about_tags string into list for tags field
                            about_tags_str = about_result.get('about_tags', '')
                            if about_tags_str:
                                about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                                channel.tags = about_tags_list
                            else:
                                channel.tags = []

                            relevance_result = xai_service.evaluate_channel_relevance(
                                channel_data_for_relevance,
                                recent_videos,
                                batch_id=activity.batch_id,
                                current_index=i + 1,
                                total_channels=len(channels)
                            )
                            channel.is_relevant = relevance_result.get('is_relevant', channel.is_relevant)
                            # Use the generated category instead of the relevance category
                            channel.relevant_category = about_result.get('category', '') or relevance_result.get('relevant_category', channel.relevant_category)
                            channel.not_relevant_reason = relevance_result.get('not_relevant_reason', channel.not_relevant_reason)
                            channel.channel_language = about_result.get('language', channel.channel_language)
                            channel.save()  # Save all updates including about, tags, and category
                            relevance_updated_this_channel = True
                            logger.info(f"Batch Relevance, about, tags, and category updated for channel {channel.channel_id}: Relevant={channel.is_relevant}, Category='{channel.relevant_category}', About='{channel.about}', Tags={channel.tags}")
                        except Exception as relevance_error:
                            logger.error(f"Batch Relevance/about/tags/category error for channel {channel.channel_id}: {str(relevance_error)}")
                            relevance_error_count += 1
                            SearchLog.create_refresh_log(
                                batch_id=activity.batch_id,
                                channel_id=channel.channel_id,
                                status=f"failed relevance/about/tags/category check channel {i+1} of {len(channels)}: {str(relevance_error)}"
                            )
                    # --- End Relevance Check ---

                    SearchLog.create_refresh_log(
                        batch_id=activity.batch_id,
                        channel_id=channel.channel_id,
                        status=f"completed channel {i+1} of {len(channels)}"
                    )
                    success_count += 1
                else:
                    SearchLog.create_refresh_log(
                        batch_id=activity.batch_id,
                        channel_id=channel.channel_id,
                        status=f"failed channel {i+1} of {len(channels)}: No data from API"
                    )
                    error_count += 1

            except Exception as e:
                logger.error(f"Refresh error for channel {channel.channel_id}: {str(e)}")
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"failed channel {i+1} of {len(channels)}: {str(e)}"
                )
                error_count += 1

        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"completed with {success_count} successes and {error_count} errors"
        )
        activity.mark_success({
            'channels_processed': len(channels),
            'success_count': success_count,
            'error_count': error_count,
            'relevance_error_count': relevance_error_count # Include relevance errors in log
        })

        message = f"Refreshed stats for {success_count} channels successfully. {error_count} failed."
        if relevance_error_count > 0:
            message += f" Failed to update relevance for {relevance_error_count} channels."

        return JsonResponse({
                'status': 'success',
                'message': message,
                'batch_id': str(activity.batch_id),
                'total': actual_count,
                'success_count': success_count,
                'error_count': error_count,
                'relevance_error_count': relevance_error_count,
                'skipped_count': 0 # Assuming skipped count is not tracked here
            })

    except Exception as e:
        logger.error(f"Batch refresh error: {str(e)}")
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"failed: {str(e)}"
        )
        activity.mark_error(str(e))
        return JsonResponse({
            'status': 'error',
            'message': f"Error during refresh: {str(e)}",
            'batch_id': str(activity.batch_id)
        }, status=500)


@login_required
def export_channels(request):
    """Export filtered channels to CSV with optimized performance."""
    from django.db.models import Subquery, OuterRef
    
    # Check if we can use cached filtered results from session
    filters = request.GET  # Use QueryDict directly to preserve multiple values (FIX MULTI-VALUE BUG)
    
    # Create current filter hash (excluding sorting/pagination)
    filter_items = [(k, v) for k, v in filters.items() if k not in ['sort_by', 'sort_order', 'page']]
    current_filter_hash = hash(str(sorted(filter_items))) if filter_items else None
    session_filter_hash = request.session.get('filter_hash')
    
    # Try to use cached filtered results
    if (current_filter_hash == session_filter_hash and 
        current_filter_hash is not None and
        'filtered_channel_ids' in request.session):
        
        # Use pre-filtered IDs - no re-filtering needed!
        filtered_ids = request.session['filtered_channel_ids']
        queryset = _search_result_queryset(request).filter(id__in=filtered_ids)
        logger.info(f"Export using cached filtered results: {len(filtered_ids)} channels (avoiding re-filtering)")
        
        # Check if any actual data filters are applied for limit logic
        filtering_keys_present = bool(filter_items)
        
    else:
        # Fallback to re-filtering (for direct export URL access or cache miss)
        logger.info("Export re-filtering data (cache miss or direct access)")
        
        # Check if any actual data filters are applied (excluding sorting/pagination)
        filtering_keys_present = any(k not in ['sort_by', 'sort_order', 'page'] for k in filters)

        # Apply filters using the helper function
        queryset = _get_filtered_channels(filters, request)

    # Apply sorting if provided (optional, but good for consistency)
    sort_by = filters.get('sort_by', 'updated_at')
    sort_order = filters.get('sort_order', 'desc')
    valid_sort_fields = {
        'updated_at': 'updated_at',
        'views': 'median_views',
        'subscribers': 'subscriber_count',
        'videos': 'videos_count_last_month',
        'cv': 'comments_views_ratio',
    }
    sort_field = valid_sort_fields.get(sort_by, 'updated_at')
    if sort_order == 'asc':
        queryset = queryset.order_by(sort_field)
    else:
        queryset = queryset.order_by(f'-{sort_field}')

    # **CRITICAL PERFORMANCE FIX**: Always apply reasonable limits
    # Even with filters, processing unlimited results will cause timeouts
    MAX_EXPORT_LIMIT = 10000  # Reasonable limit for CSV export
    
    if not filtering_keys_present:
        # No filters applied, use smaller default limit
        queryset = queryset[:500]
    else:
        # Filters applied, but still limit to prevent memory issues
        total_filtered = queryset.count()
        if total_filtered > MAX_EXPORT_LIMIT:
            # Log the limitation for admin awareness
            logger.warning(f"Export request limited to {MAX_EXPORT_LIMIT} records. Total filtered: {total_filtered}")
            queryset = queryset[:MAX_EXPORT_LIMIT]

    # **OPTIMIZATION**: Use select_related to fetch user data in a single query
    # Instead of fetching batch_ids and then querying ActivityLog separately
    queryset = queryset.select_related().prefetch_related()
    
    # Get user mapping more efficiently using a single query with a subquery
    
    
    # Create a subquery to get usernames for batch_ids
    user_subquery = ActivityLog.objects.filter(
        batch_id=OuterRef('batch_id')
    ).select_related('user').values('user__username')[:1]
    
    # Annotate the queryset with usernames
    queryset = queryset.annotate(
        username=Subquery(user_subquery)
    )

    # Create response with CSV content
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="channels_export.csv"'

    # Create CSV writer
    writer = csv.writer(response)

    # Write header row
    writer.writerow([
        'Batch ID',
        'User',
        'Keyword',
        'Region',
        'Published After',
        'Tag1',
        'Tag2',
        'Tag3',
        'Platform',  
        'Channel ID',
        'Channel Name',
        'Channel Description',
        'Channel Country',
        'Channel Language',
        'Channel Custom URL',
        'Subscriber Count',
        'Channel Email',
        'Email Status',
        'Videos Last Month',
        'Avg Views Last Month',
        'Max Views',
        'Median Views',
        'P90 Views',
        'P30 Views',
        'Median Comments',
        'Comments Views Ratio',
        'Video ID',
        'Video Title',
        'Video Description',
        'Video Link',
        'Is Relevant Verified',
        'Is Relevant',
        'Is Eligible',
        'Relevant Category',
        'Not Relevant Reason',
        'Ineligible Reason',
        'Search Date',
        'Video Published At',
    ])

    CHUNK_SIZE = 1000
    
    def clean_value(value, default='', clean_whitespace=False):
        """Utility function to clean CSV values."""
        if value is None:
            return default
        text = str(value)
        if clean_whitespace:
            text = text.replace('\n', ' ').replace('\r', '')
            text = ' '.join(text.split())
        return text.replace('"', '""')

    # Process queryset in chunks using iterator() to prevent loading all data into memory
    processed_count = 0
    for channel in queryset.iterator(chunk_size=CHUNK_SIZE):
        # Get username from the annotation (more efficient than dictionary lookup)
        username = getattr(channel, 'username', 'N/A') or 'N/A'

        # Construct video link
        video_link = f"https://www.youtube.com/watch?v={channel.video_id}" if channel.video_id else ""
        
        # Safely get video description from meta
        video_description = ''
        if hasattr(channel, 'meta') and channel.meta is not None:
            video_description = channel.meta.get('video_description', '')

        # Get the first two tags if they exist
        tag1 = ""
        tag2 = ""
        tag3 = ""
        if hasattr(channel, 'tags') and channel.tags is not None:
            if len(channel.tags) > 0:
                tag1 = channel.tags[0]
            if len(channel.tags) > 1:
                tag2 = channel.tags[1]
            if len(channel.tags) > 2:
                tag3 = channel.tags[2]

        writer.writerow([
            clean_value(channel.batch_id),
            clean_value(username),
            clean_value(channel.keyword),
            clean_value(channel.region),
            clean_value(channel.published_after),
            clean_value(tag1),
            clean_value(tag2),
            clean_value(tag3),
            clean_value(channel.platform, 'youtube'),
            clean_value(channel.channel_id),
            clean_value(channel.channel_name),
            clean_value(channel.channel_description, clean_whitespace=True),
            clean_value(channel.channel_country),
            clean_value(channel.channel_language),
            clean_value(channel.channel_custom_url),
            clean_value(channel.subscriber_count, 0),
            clean_value(channel.channel_email),
            clean_value(channel.email_status),
            clean_value(channel.videos_count_last_month, 0),
            clean_value(channel.avg_views_last_month, 0),
            clean_value(channel.max_views, 0),
            clean_value(channel.median_views, 0),
            clean_value(channel.p90_views, 0),
            clean_value(channel.p30_views, 0),
            clean_value(channel.median_comments, 0),
            clean_value(channel.comments_views_ratio, 0.0),
            clean_value(channel.video_id),
            clean_value(channel.video_title),
            clean_value(video_description, clean_whitespace=True),
            video_link,
            clean_value(channel.is_relevant_text),  # Assuming this is a new field
            'Yes' if channel.is_relevant else 'No',
            'Yes' if channel.is_eligible else 'No',
            clean_value(channel.relevant_category),
            clean_value(channel.not_relevant_reason),
            clean_value(channel.ineligible_reason),
            channel.search_date.strftime('%Y-%m-%d %H:%M:%S') if channel.search_date else '',
            channel.video_published_at.strftime('%Y-%m-%d %H:%M:%S') if channel.video_published_at else '',
        ])
        
        processed_count += 1
        
        # **OPTIONAL**: Add progress logging for very large exports
        if processed_count % 1000 == 0:
            logger.info(f"Exported {processed_count} channels so far...")

    logger.info(f"Export completed. Total channels exported: {processed_count}")
    return response

@login_required
def channel_details_json(request, channel_id):
    """Return channel details as JSON for the slide-in panel."""
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)

    # Fetch the latest video for this channel (if any)
    latest_video = Video.objects.filter(channel_id=channel.channel_id).order_by('-published_at').first()

    # Fetch campaign associations and related deal data
    campaign_channels = CampaignChannel.objects.filter(
        search_result=channel
    ).select_related('campaign', 'deal', 'video_delivery', 'payment') # Added payment

    # Create a dictionary of campaign data
    campaign_data = {}
    for cc in campaign_channels:
        video_delivery_details = None
        if cc.video_delivery:
            video_delivery_details = {
                'id': cc.video_delivery.id,
                'delivery_type': cc.video_delivery.delivery_type,
                'duration_seconds': cc.video_delivery.duration_seconds,
                'talking_points': cc.video_delivery.talking_points,
                'requirements': cc.video_delivery.requirements,
                'committed_video_date': cc.video_delivery.committed_video_date.isoformat() if cc.video_delivery.committed_video_date else None,
                'views_target': cc.video_delivery.views_target,
                'video_released_date': cc.video_delivery.video_released_date.isoformat() if hasattr(cc.video_delivery, 'video_released_date') and cc.video_delivery.video_released_date else None,
                'video_released_youtube_id': cc.video_delivery.video_released_youtube_id if hasattr(cc.video_delivery, 'video_released_youtube_id') else None,
                'views_achieved': cc.video_delivery.views_achieved if hasattr(cc.video_delivery, 'views_achieved') else None,
                'video_performance_remarks': cc.video_delivery.video_performance_remarks if hasattr(cc.video_delivery, 'video_performance_remarks') else None,
            }
        
        payment_details = None
        if cc.payment: # Fetch single associated payment
            payment_details = {
                'id': cc.payment.id,
                'payment_type': cc.payment.payment_type,
                'amount': str(cc.payment.amount), # Convert Decimal to string for JSON
                'paid_date': cc.payment.paid_date.isoformat() if cc.payment.paid_date else None,
                'bank_details': cc.payment.bank_details,
                'status': cc.payment.status,
                # Add extra payment fields
                'extra_paid_amount': str(cc.payment.extra_paid_amount),
                'extra_amount_paid_date': cc.payment.extra_amount_paid_date.isoformat() if cc.payment.extra_amount_paid_date else None,
                'extra_payment_remarks': cc.payment.extra_payment_remarks
            }

        campaign_data[cc.campaign.id] = {
            'campaign_channel_id': cc.id, # Add CampaignChannel ID
            'stage': cc.stage,
            'deal': {
                'deal_type': cc.deal.deal_type if cc.deal else None,
                'guaranteed_amount': str(cc.deal.guaranteed_amount) if cc.deal else None,
                'slab_structure': cc.deal.slab_structure if cc.deal else None,
                'affiliate_commission': str(cc.deal.affiliate_commission) if cc.deal else None,
                'status': cc.deal.status if cc.deal else None,
            } if cc.deal else None,
            'video_delivery': video_delivery_details,
            'payment': payment_details, # Add single payment details
            'notes': cc.notes,
            'onboarding_date': cc.onboarding_date.isoformat() if cc.onboarding_date else None,
            'won_date': cc.won_date.isoformat() if cc.won_date else None,
            'created_at': cc.created_at.isoformat(),
            'updated_at': cc.updated_at.isoformat()
        }

    # Get the first campaign's data for backward compatibility
    first_campaign_data = next(iter(campaign_data.values())) if campaign_data else None

    response_data = {
        'channel_name': channel.channel_name,
        'channel_id': channel.channel_id,
        'channel_custom_url': channel.channel_custom_url,
        'channel_description': channel.channel_description,
        'channel_email': channel.channel_email,
        'email_status': channel.email_status,
        'is_eligible': channel.is_eligible,
        'ineligible_reason': channel.ineligible_reason,  # Add this line
        'is_relevant': channel.is_relevant,
        'not_relevant_reason': channel.not_relevant_reason,
        'relevant_category': channel.relevant_category,
        'updated_at': channel.updated_at.isoformat(),
        'latest_video': {
            'title': latest_video.title if latest_video else None,
            'published_at': latest_video.published_at.isoformat() if latest_video else None,
        } if latest_video else None,
        'channel_country': channel.channel_country,
        'channel_language': channel.channel_language,
        'campaigns': list(campaign_data.keys()),  # List of campaign IDs
        'campaign_data': first_campaign_data,  # For backward compatibility
        'all_campaign_data': campaign_data,  # New field with data for all campaigns
        # Add all channel metrics
        'subscriber_count': channel.subscriber_count,
        'videos_count_last_month': channel.videos_count_last_month,
        'avg_views_last_month': channel.avg_views_last_month,
        'median_views': channel.median_views,
        'max_views': channel.max_views,
        'p90_views': channel.p90_views,
        'p30_views': channel.p30_views,
        'median_comments': channel.median_comments,
        'comments_views_ratio': channel.comments_views_ratio,
        'tags': channel.tags if hasattr(channel, 'tags') else [],
        'about': channel.about if hasattr(channel, 'about') else '',
    }

    return JsonResponse(response_data)

@login_required
def channel_update_json(request, channel_id):
    """Update channel details from JSON data via POST."""
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON'}, status=400)

    try:
        
        # --- Update SearchResult fields ---

        # Only update channel_email if it's provided and not None
        if data.get('channel_email') is not None:
            channel.channel_email = data['channel_email']

        # Determine email_status based on input and email presence
        new_email_status = data.get('email_status')  # e.g., "Not found", "Available", "" (Not Set)

        if new_email_status == 'Not found':
            channel.email_status = 'Not found'
        elif channel.channel_email:
            channel.email_status = 'Available'
        else:
            channel.email_status = None  # Represent 'Not Set' as null

        # Update boolean flags safely, preserving current value if not provided
        channel.is_eligible = data.get('is_eligible', channel.is_eligible)
        channel.is_relevant = data.get('is_relevant', channel.is_relevant)

        # Update category
        channel.relevant_category = data.get('relevant_category', channel.relevant_category)

        # Handle ineligible reason
        if not channel.is_eligible:
            channel.ineligible_reason = data.get('ineligible_reason', 'Updated via panel')
        else:
            channel.ineligible_reason = None

        # Handle not relevant reason
        if not channel.is_relevant:
            channel.not_relevant_reason = data.get('not_relevant_reason', 'Updated via panel')
        else:
            channel.not_relevant_reason = None

        channel.save()

        # Update campaign associations
        current_campaign_ids = set(CampaignChannel.objects.filter(search_result=channel).values_list('campaign_id', flat=True))
        target_campaign_ids = set(map(int, data.get('campaign_ids', [])))

        # Add to new campaigns
        ids_to_add = target_campaign_ids - current_campaign_ids
        for campaign_id_to_add in ids_to_add:
            try:
                campaign_to_add = scoped_queryset(
                    Campaign.objects.all(),
                    request,
                ).get(id=campaign_id_to_add)
                CampaignChannel.objects.get_or_create(
                    campaign=campaign_to_add,
                    search_result=channel,
                    defaults={'stage': 'Lead'}
                )
            except Campaign.DoesNotExist:
                logger.warning(f"Attempted to add channel {channel.id} to non-existent campaign {campaign_id_to_add}")

        # Remove from old campaigns
        ids_to_remove = current_campaign_ids - target_campaign_ids
        CampaignChannel.objects.filter(search_result=channel, campaign_id__in=ids_to_remove).delete()

        # Update stage and deal info for the selected campaign
        selected_campaign_id = data.get('selected_campaign_id_for_update')
        if selected_campaign_id:
            try:
                campaign_channel = CampaignChannel.objects.get(
                    search_result=channel, 
                    campaign_id=selected_campaign_id 
                )
                
                # Update stage
                campaign_channel.stage = data.get('campaign_stage', campaign_channel.stage)
                
                # Update onboarding date if stage is Onboarding
                if campaign_channel.stage == 'Onboarding':
                    onboarding_date = data.get('onboarding_date')
                    if onboarding_date:
                        campaign_channel.onboarding_date = onboarding_date
                    
                    # Handle deal information for Onboarding stage
                    deal = campaign_channel.deal
                    # --- Only create/update deal if deal_type is provided in the request ---
                    if data.get('deal_type'):
                        if not deal:
                            # Create new deal only if essential data is present
                            guaranteed_amount_str = data.get('guaranteed_amount') or '0.00'
                            affiliate_commission_str = data.get('affiliate_commission') or '0.00'
                            try:
                                deal = Deal.objects.create(
                                    deal_type=data.get('deal_type'), # Required field
                                    guaranteed_amount=Decimal(guaranteed_amount_str),
                                    status=data.get('status', 'accepted'),
                                    deal_stage=data.get('deal_stage', 'Accepted'),
                                    affiliate_commission=Decimal(affiliate_commission_str) if data.get('deal_type') in ['fixed_affiliate', 'slab_affiliate'] else None,
                                    slab_structure=data.get('slab_structure') if data.get('deal_type') in ['slab', 'slab_affiliate'] else None
                                )
                                campaign_channel.deal = deal
                                deal.save() # Save the newly created deal
                            except Exception as deal_create_error:
                                logger.error(f"Error creating deal for CC {campaign_channel.id}: {deal_create_error}")
                                # Optionally return an error response if deal creation fails critically
                                # return JsonResponse({'status': 'error', 'message': f'Failed to create deal: {deal_create_error}'}, status=400)
                        else:
                            # Update existing deal only if essential data is present
                            guaranteed_amount_str = data.get('guaranteed_amount') or '0.00'
                            affiliate_commission_str = data.get('affiliate_commission') or '0.00'
                            deal.deal_type = data.get('deal_type') # Required field
                            deal.guaranteed_amount = Decimal(guaranteed_amount_str)
                            deal.status = data.get('status', 'accepted')
                            deal.deal_stage = data.get('deal_stage', 'Accepted')
                            
                            # Update affiliate commission for affiliate-based deals
                            if deal.deal_type in ['fixed_affiliate', 'slab_affiliate']:
                                deal.affiliate_commission = Decimal(affiliate_commission_str) if affiliate_commission_str else None
                            else:
                                deal.affiliate_commission = None
                            
                            # Update slab structure for slab-based deals
                            if deal.deal_type in ['slab', 'slab_affiliate']:
                                deal.slab_structure = data.get('slab_structure')
                            else:
                                deal.slab_structure = None
                            
                            deal.save() # Save the updated deal
                    else:
                        logger.info(f"Skipping deal update for CC {campaign_channel.id} in Onboarding stage as 'deal_type' was not provided in the request.")
                
                # Update or create deal based on stage (excluding Onboarding as it's handled above)
                elif campaign_channel.stage in ['Won', 'Video released', 'Released Video Reviewed']:
                    if data.get('deal_type'): 
                        deal = campaign_channel.deal
                        if not deal:
                            guaranteed_amount_str = data.get('guaranteed_amount') or '0.00'
                            deal = Deal.objects.create(
                                deal_type=data.get('deal_type'),
                                guaranteed_amount=Decimal(guaranteed_amount_str),
                                status=data.get('status', 'accepted'),
                                deal_stage=campaign_channel.stage # Align deal stage with campaign stage
                            )
                            campaign_channel.deal = deal
                        else:
                            guaranteed_amount_str = data.get('guaranteed_amount') or '0.00'
                            deal.deal_type = data.get('deal_type')
                            deal.guaranteed_amount = Decimal(guaranteed_amount_str)
                            deal.status = data.get('status', 'accepted')
                            deal.deal_stage = campaign_channel.stage # Align deal stage
                        deal.save()
                
                # Handle Won Stage specific fields (Won Date, Payment, Video Delivery)
                if campaign_channel.stage == 'Won':
                    won_date_str = data.get('won_date')
                    if won_date_str:
                        try:
                            campaign_channel.won_date = datetime.strptime(won_date_str, '%Y-%m-%d').date()
                        except ValueError:
                            logger.warning(f"Invalid format for won_date: {won_date_str}")
                    
                    # Handle SINGLE Payment information
                    payment_payload = data.get('payment_data', {})
                    payment_id = payment_payload.get('id')
                    payment_type = payment_payload.get('payment_type')
                    payment_amount_str = payment_payload.get('amount')
                    payment_paid_date_str = payment_payload.get('paid_date')
                    payment_bank_details = payment_payload.get('bank_details')

                    if payment_type and payment_amount_str: # Core fields for a payment
                        payment_instance = campaign_channel.payment
                        if not payment_instance and payment_id: # Try to fetch if ID provided but not linked
                            try: payment_instance = Payment.objects.get(id=payment_id)
                            except Payment.DoesNotExist: payment_instance = None
                        
                        if not payment_instance: # Create new
                            payment_instance = Payment()
                        
                        payment_instance.payment_type = payment_type
                        payment_instance.amount = Decimal(payment_amount_str or '0.00')
                        payment_instance.bank_details = payment_bank_details or ""
                        
                        if payment_paid_date_str:
                            try:
                                parsed_paid_date = datetime.strptime(payment_paid_date_str, '%Y-%m-%dT%H:%M')
                                if settings.USE_TZ:
                                    parsed_paid_date = timezone.make_aware(parsed_paid_date, timezone.get_default_timezone())
                                payment_instance.paid_date = parsed_paid_date
                            except ValueError:
                                logger.warning(f"Invalid format for payment_paid_date: {payment_paid_date_str}")
                                payment_instance.paid_date = None
                        else:
                            payment_instance.paid_date = None
                        
                        payment_instance.save()
                        campaign_channel.payment = payment_instance
                    elif campaign_channel.payment and not (payment_type or payment_amount_str or payment_paid_date_str or payment_bank_details):
                        # If all payment fields are cleared, disassociate and delete the payment
                        old_payment = campaign_channel.payment
                        campaign_channel.payment = None
                        old_payment.delete()


                    # Handle VideoDelivery information (commitment and outcome)
                    video_delivery_instance = campaign_channel.video_delivery
                    # Create new VideoDelivery only if there's data for it and no existing one
                    if not video_delivery_instance and (data.get('committed_video_date') or data.get('views_target') or data.get('video_released_date') or data.get('video_released_youtube_id') or data.get('views_achieved')):
                        video_delivery_instance = VideoDelivery(delivery_type=VideoDelivery.TYPE_DEDICATED, duration_seconds=60)
                    
                    if video_delivery_instance:
                        # Commitment fields
                        committed_video_date_str = data.get('committed_video_date')
                        if committed_video_date_str:
                            try: video_delivery_instance.committed_video_date = timezone.make_aware(datetime.strptime(committed_video_date_str, '%Y-%m-%dT%H:%M')) if settings.USE_TZ else datetime.strptime(committed_video_date_str, '%Y-%m-%dT%H:%M')
                            except ValueError: logger.warning(f"Invalid format for committed_video_date: {committed_video_date_str}")
                        else: video_delivery_instance.committed_video_date = None

                        views_target_str = data.get('views_target')
                        video_delivery_instance.views_target = int(views_target_str) if views_target_str else None
                        
                        # Outcome fields (from Video Released stage, but data might be sent from Won stage UI)
                        video_released_date_str = data.get('video_released_date') # ID: video-released-date-outcome
                        if video_released_date_str:
                            try: video_delivery_instance.video_released_date = timezone.make_aware(datetime.strptime(video_released_date_str, '%Y-%m-%dT%H:%M')) if settings.USE_TZ else datetime.strptime(video_released_date_str, '%Y-%m-%dT%H:%M')
                            except ValueError: logger.warning(f"Invalid format for video_released_date: {video_released_date_str}")
                        else: video_delivery_instance.video_released_date = None
                        
                        video_delivery_instance.video_released_youtube_id = data.get('video_released_youtube_id') or None # ID: video-youtube-id-outcome
                        views_achieved_str = data.get('views_achieved') # ID: views-achieved-outcome
                        video_delivery_instance.views_achieved = int(views_achieved_str) if views_achieved_str else None
                        
                        video_delivery_instance.save()
                        campaign_channel.video_delivery = video_delivery_instance
                
                elif campaign_channel.stage == 'Video released':
                    video_delivery_instance = campaign_channel.video_delivery
                    
                    if not video_delivery_instance:
                        logger.warning(f"Attempt to save video release data for CC ID {campaign_channel.id} without VideoDelivery. 'Won' stage likely incomplete.")
                        return JsonResponse({
                            'status': 'error', 
                            'message': 'Please complete the Won stage first. A Video Delivery record must be associated before saving release details.'
                        }, status=400)

                    # Proceed to update the existing video_delivery_instance
                    video_released_date_str = data.get('video_released_date')
                    if video_released_date_str:
                        try:
                            parsed_date = datetime.strptime(video_released_date_str, '%Y-%m-%dT%H:%M')
                            video_delivery_instance.video_released_date = timezone.make_aware(parsed_date) if settings.USE_TZ else parsed_date
                        except ValueError:
                            logger.warning(f"Invalid format for video_released_date: {video_released_date_str} for VD ID {video_delivery_instance.id if video_delivery_instance else 'None'}")
                            # Optionally return an error or log and skip updating this field
                    else:
                        video_delivery_instance.video_released_date = None
                    
                    video_delivery_instance.video_released_youtube_id = data.get('video_released_youtube_id') or None
                    
                    views_achieved_str = data.get('views_achieved')
                    if views_achieved_str:
                        try:
                            video_delivery_instance.views_achieved = int(views_achieved_str)
                        except ValueError:
                            logger.warning(f"Invalid format for views_achieved: {views_achieved_str} for VD ID {video_delivery_instance.id if video_delivery_instance else 'None'}")
                            # Optionally return an error or log and skip
                    else:
                        video_delivery_instance.views_achieved = None
                    
                    video_delivery_instance.save()
                    # campaign_channel.video_delivery = video_delivery_instance # This line is redundant as it's already linked.

                # Add this new section after the existing 'Video released' stage block
                elif campaign_channel.stage == 'Released Video Reviewed':
                    # Check if payment exists
                    if not campaign_channel.payment:
                        return JsonResponse({
                            'status': 'error',
                            'message': 'Deal is not created for this campaign. Please complete the Won stage first.'
                        }, status=400)
                    
                    if not campaign_channel.video_delivery:
                        return JsonResponse({
                            'status': 'error',
                            'message': 'video released is not created for this campaign. Please complete the video released stage first.'
                        }, status=400)
                    
                    # Get extra payment data
                    extra_amount_applicable = data.get('extra_amount_applicable', False)
                    if extra_amount_applicable:
                        extra_paid_amount = data.get('extra_paid_amount')
                        extra_paid_amount_date = data.get('extra_paid_amount_date')
                        extra_paid_remarks = data.get('extra_paid_remarks')
                        
                        # Update payment with extra payment information
                        payment = campaign_channel.payment
                        if extra_paid_amount:
                            payment.extra_paid_amount = Decimal(extra_paid_amount)
                        if extra_paid_amount_date:
                            try:
                                parsed_date = datetime.strptime(extra_paid_amount_date, '%Y-%m-%d')
                                if settings.USE_TZ:
                                    parsed_date = timezone.make_aware(parsed_date, timezone.get_default_timezone())
                                payment.extra_amount_paid_date = parsed_date
                            except ValueError:
                                logger.warning(f"Invalid format for extra_paid_amount_date: {extra_paid_amount_date}")
                        payment.extra_payment_remarks = extra_paid_remarks
                        payment.save()

                    if data.get('video_remarks'):
                        video_delivery_instance = campaign_channel.video_delivery
                        video_delivery_instance.video_performance_remarks = data.get('video_remarks')
                        video_delivery_instance.save()

                # Handle Not Interested Stage
                elif campaign_channel.stage == 'Not Interested':
                    # Save the reason
                    campaign_channel.not_interested_reason = data.get('not_interested_reason')
             
                    # If the reason is 'Costly', update the deal status to rejected
                    if campaign_channel.not_interested_reason == 'Costly':
                        deal = campaign_channel.deal
                        if not deal:
                            # If no deal exists, return an error. A deal should have been created earlier.
                            logger.warning(f"Attempted to mark CC ID {campaign_channel.id} as 'Not Interested - Costly' without an existing deal.")
                            return JsonResponse({
                                'status': 'error',
                                'message': 'Cannot mark as "Not Interested - Costly" because no deal was created for this campaign channel. Please ensure a deal is created in the Onboarding or Won stage first.'
                            }, status=400)
                        
                        # Update existing deal status and stage
                        deal.status = 'rejected'
                        deal.deal_stage = data.get('deal_stage', 'Rejected') # Use provided stage or default to Rejected

                        # Optionally capture the proposed deal details if provided
                        # The frontend already maps deal_type to backend values like 'fixed', 'slab'
                        new_deal_type = data.get('deal_type')
                        if new_deal_type: # Only update if provided by the frontend
                            deal.deal_type = new_deal_type
                        
                        # Ensure guaranteed_amount is processed correctly
                        guaranteed_amount_str = data.get('guaranteed_amount')
                        if guaranteed_amount_str is not None: # Check for None to allow 0
                            try:
                                deal.guaranteed_amount = Decimal(guaranteed_amount_str)
                            except InvalidOperation: # Handle cases where conversion might fail
                                logger.warning(f"Invalid guaranteed_amount for deal {deal.id}: {guaranteed_amount_str}")
                                # Decide on fallback or error response if necessary
                        
                        # Use the potentially updated deal.deal_type for these conditions
                        # It's crucial that deal.deal_type is valid. If it was None before and new_deal_type is also None/empty,
                        # deal.save() might fail if deal_type is not nullable (which it isn't).
                        # However, if a deal exists, it should already have a valid deal_type.
                        
                        if deal.deal_type and 'slab' in deal.deal_type:
                            deal.slab_structure = data.get('slab_structure')
                        else:
                            deal.slab_structure = None 

                        if deal.deal_type and 'affiliate' in deal.deal_type:
                            affiliate_commission_str = data.get('affiliate_commission')
                            if affiliate_commission_str is not None and affiliate_commission_str != '':
                                try:
                                    deal.affiliate_commission = Decimal(affiliate_commission_str)
                                except InvalidOperation:
                                    logger.warning(f"Invalid affiliate_commission for deal {deal.id}: {affiliate_commission_str}")
                            else:
                                deal.affiliate_commission = None # Explicitly set to None if empty or not provided
                        else:
                            deal.affiliate_commission = None
                            
                        deal.save()
                    else: # Reason is NOT 'Costly'
                        deal = campaign_channel.deal
                        # If a deal exists, update its status. If not, just save the reason.
                        if deal:
                            deal.status = 'rejected'
                            deal.deal_stage = data.get('deal_stage', 'Rejected') # Use provided stage or default
                            deal.save()
                        else:
                            # Log that no deal was found, but allow saving the 'Not Interested' reason
                            logger.info(f"Marking CC ID {campaign_channel.id} as 'Not Interested' (reason: {campaign_channel.not_interested_reason}) without an existing deal.")
                            # No deal to save, just proceed to save campaign_channel


                campaign_channel.save()

            except CampaignChannel.DoesNotExist:
                logger.warning(f"Attempted to update non-existent campaign channel {selected_campaign_id} for channel {channel.id}")

        return JsonResponse({'status': 'success'})

    except Exception as e:
        logger.error(f"Error updating channel {channel.id}: {str(e)}")
        return JsonResponse({'error': str(e)}, status=400)

@login_required
@transaction.atomic
def update_campaign_channel_section(request, channel_pk, campaign_channel_pk):
    """
    Handles AJAX POST requests to update specific sections of data
    related to a CampaignChannel.
    This view ONLY updates fields explicitly passed in the payload for the given section
    and DOES NOT change the overall CampaignChannel.stage or its association with a Campaign.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method. Only POST is allowed.'}, status=405)

    try:
        data = json.loads(request.body)
        updated_section = data.get('updated_section')
       
        channel = get_object_or_404(_search_result_queryset(request), pk=channel_pk)

        campaign_channel = get_object_or_404(
            CampaignChannel,
            pk=campaign_channel_pk,
            search_result=channel # CORRECTED: Use 'search_result' and the correct variable name
        )

        # List to keep track of fields updated directly on campaign_channel model
        cc_updated_fields = []

        

        if updated_section == 'onboarding':
            if 'onboarding_date' in data:
                new_date_str = data.get('onboarding_date')
                try:
                    campaign_channel.onboarding_date = datetime.strptime(new_date_str, '%Y-%m-%d').date() if new_date_str else None
                except (ValueError, TypeError): # Handle invalid date string
                    campaign_channel.onboarding_date = None
                if 'onboarding_date' not in cc_updated_fields: cc_updated_fields.append('onboarding_date')
            
            # --- Onboarding Deal Handling ---
            deal_instance = campaign_channel.deal
            deal_created_this_request = False
            deal_fields_changed = False

            if data.get('deal_type'): # Process deal only if deal_type is provided
                if not deal_instance:
                    deal_instance = Deal()
                    deal_created_this_request = True
                
                if 'deal_type' in data: deal_instance.deal_type = data.get('deal_type'); deal_fields_changed = True
                if 'deal_stage' in data: deal_instance.deal_stage = data.get('deal_stage'); deal_fields_changed = True
                if 'guaranteed_amount' in data:
                    val = data.get('guaranteed_amount')
                    try: deal_instance.guaranteed_amount = Decimal(val) if val is not None and val != '' else Decimal('0.00')
                    except (InvalidOperation, TypeError): deal_instance.guaranteed_amount = Decimal('0.00')
                    deal_fields_changed = True
                if 'slab_structure' in data: deal_instance.slab_structure = data.get('slab_structure'); deal_fields_changed = True
                if 'affiliate_commission' in data:
                    val = data.get('affiliate_commission')
                    try: deal_instance.affiliate_commission = Decimal(val) if val is not None and val != '' else None
                    except (InvalidOperation, TypeError): deal_instance.affiliate_commission = None
                    deal_fields_changed = True
                
                if deal_fields_changed or deal_created_this_request:
                    deal_instance.save()
                    if deal_created_this_request:
                        campaign_channel.deal = deal_instance
                        if 'deal' not in cc_updated_fields: cc_updated_fields.append('deal')
            elif not data.get('deal_type') and deal_instance: # If deal_type is cleared and deal exists, disassociate
                campaign_channel.deal = None
                if 'deal' not in cc_updated_fields: cc_updated_fields.append('deal')
                # Optionally delete the orphaned deal_instance if business logic requires
                # deal_instance.delete() 

        elif updated_section == 'won':
            if 'won_date' in data:
                new_date_str = data.get('won_date')
                try:
                    campaign_channel.won_date = datetime.strptime(new_date_str, '%Y-%m-%d').date() if new_date_str else None
                except (ValueError, TypeError): campaign_channel.won_date = None
                if 'won_date' not in cc_updated_fields: cc_updated_fields.append('won_date')

            # --- Won VideoDelivery Handling ---
            vd_instance = campaign_channel.video_delivery
            vd_created_this_request = False
            vd_fields_changed = False

            # Check if any VD related data is present to warrant creation/update
            if data.get('committed_video_date') or data.get('views_target'):
                if not vd_instance:
                    vd_instance = VideoDelivery()
                    vd_created_this_request = True

                if 'committed_video_date' in data:
                    date_str = data.get('committed_video_date')
                    try: vd_instance.committed_video_date = timezone.make_aware(datetime.strptime(date_str, '%Y-%m-%dT%H:%M')) if date_str and settings.USE_TZ else (datetime.strptime(date_str, '%Y-%m-%dT%H:%M') if date_str else None)
                    except (ValueError, TypeError): vd_instance.committed_video_date = None
                    vd_fields_changed = True
                if 'views_target' in data:
                    val = data.get('views_target')
                    try: vd_instance.views_target = int(val) if val is not None and val != '' else None
                    except (ValueError, TypeError): vd_instance.views_target = None
                    vd_fields_changed = True
                
                if vd_fields_changed or vd_created_this_request:
                    vd_instance.save()
                    if vd_created_this_request:
                        campaign_channel.video_delivery = vd_instance
                        if 'video_delivery' not in cc_updated_fields: cc_updated_fields.append('video_delivery')
            
            # --- Won Payment Handling ---
            payment_data = data.get('payment_data', {})
            if payment_data: # Only process if payment_data object is present
                payment_instance = campaign_channel.payment
                payment_created_this_request = False
                payment_fields_changed = False

                # Check if any payment related data is present
                if payment_data.get('payment_type') or payment_data.get('amount') or payment_data.get('paid_date') or payment_data.get('bank_details'):
                    if not payment_instance:
                        payment_instance = Payment()
                        payment_created_this_request = True
                    
                    if 'payment_type' in payment_data: payment_instance.payment_type = payment_data.get('payment_type'); payment_fields_changed = True
                    if 'amount' in payment_data:
                        val = payment_data.get('amount')
                        try: payment_instance.amount = Decimal(val) if val is not None and val != '' else Decimal('0.00')
                        except (InvalidOperation, TypeError): payment_instance.amount = Decimal('0.00')
                        payment_fields_changed = True
                    if 'paid_date' in payment_data:
                        date_str = payment_data.get('paid_date')
                        try: payment_instance.paid_date = timezone.make_aware(datetime.strptime(date_str, '%Y-%m-%dT%H:%M')) if date_str and settings.USE_TZ else (datetime.strptime(date_str, '%Y-%m-%dT%H:%M') if date_str else None)
                        except (ValueError, TypeError): payment_instance.paid_date = None
                        payment_fields_changed = True
                    if 'bank_details' in payment_data: payment_instance.bank_details = payment_data.get('bank_details'); payment_fields_changed = True
                    
                    if payment_fields_changed or payment_created_this_request:
                        payment_instance.save()
                        if payment_created_this_request:
                            campaign_channel.payment = payment_instance
                            if 'payment' not in cc_updated_fields: cc_updated_fields.append('payment')
                elif not any(payment_data.values()) and payment_instance: # All payment fields cleared
                    campaign_channel.payment = None
                    if 'payment' not in cc_updated_fields: cc_updated_fields.append('payment')
                    # payment_instance.delete() # Optionally delete orphaned payment

        elif updated_section == 'video_released':
            # --- Video Released - VideoDelivery Handling ---
            vd_instance = campaign_channel.video_delivery
            vd_created_this_request = False # VD should exist from 'Won' stage
            vd_fields_changed = False

            if not vd_instance: # Should not happen if 'Won' stage was completed
                logger.warning(f"VideoDelivery not found for CampaignChannel {campaign_channel.id} during 'video_released' update. Creating one.")
                vd_instance = VideoDelivery()
                vd_created_this_request = True
            
            if 'video_released_date' in data:
                date_str = data.get('video_released_date')
                try: vd_instance.video_released_date = timezone.make_aware(datetime.strptime(date_str, '%Y-%m-%dT%H:%M')) if date_str and settings.USE_TZ else (datetime.strptime(date_str, '%Y-%m-%dT%H:%M') if date_str else None)
                except (ValueError, TypeError): vd_instance.video_released_date = None
                vd_fields_changed = True
            if 'video_released_youtube_id' in data: vd_instance.video_released_youtube_id = data.get('video_released_youtube_id'); vd_fields_changed = True
            if 'views_achieved' in data:
                val = data.get('views_achieved')
                try: vd_instance.views_achieved = int(val) if val is not None and val != '' else None
                except (ValueError, TypeError): vd_instance.views_achieved = None
                vd_fields_changed = True
            
            if vd_fields_changed or vd_created_this_request:
                vd_instance.save()
                if vd_created_this_request: # Link if newly created
                    campaign_channel.video_delivery = vd_instance
                    if 'video_delivery' not in cc_updated_fields: cc_updated_fields.append('video_delivery')


        elif updated_section == 'video_reviewed':
            if 'extra_amount_applicable' in data:
                campaign_channel.extra_amount_applicable = bool(data.get('extra_amount_applicable'))
                if 'extra_amount_applicable' not in cc_updated_fields: cc_updated_fields.append('extra_amount_applicable')

            # --- Video Reviewed - VideoDelivery Handling (remarks) ---
            vd_instance = campaign_channel.video_delivery
            vd_fields_changed = False
            if vd_instance: # Remarks can only be added if VD exists
                if 'video_performance_remarks' in data: vd_instance.video_performance_remarks = data.get('video_performance_remarks'); vd_fields_changed = True
                if vd_fields_changed: vd_instance.save()
            elif 'video_performance_remarks' in data and data.get('video_performance_remarks'):
                 logger.warning(f"Attempted to add video_performance_remarks for CC {campaign_channel.id} but no VideoDelivery instance found.")


            # --- Video Reviewed - Payment Handling (extra payment) ---
            payment_instance = campaign_channel.payment
            payment_fields_changed = False
            if payment_instance: # Extra payment details can only be added if a base payment record exists
                if campaign_channel.extra_amount_applicable:
                    if 'extra_paid_amount' in data:
                        val = data.get('extra_paid_amount')
                        try: payment_instance.extra_paid_amount = Decimal(val) if val is not None and val != '' else Decimal('0.00')
                        except (InvalidOperation, TypeError): payment_instance.extra_paid_amount = Decimal('0.00')
                        payment_fields_changed = True
                    if 'extra_amount_paid_date' in data:
                        new_date_str = data.get('extra_amount_paid_date')
                        try: payment_instance.extra_amount_paid_date = datetime.strptime(new_date_str, '%Y-%m-%d').date() if new_date_str else None
                        except (ValueError, TypeError): payment_instance.extra_amount_paid_date = None
                        payment_fields_changed = True
                    if 'extra_paid_remarks' in data: payment_instance.extra_payment_remarks = data.get('extra_paid_remarks'); payment_fields_changed = True
                elif 'extra_amount_applicable' in data and not data.get('extra_amount_applicable'): # Explicitly set to false
                    if payment_instance.extra_paid_amount is not None: payment_instance.extra_paid_amount = None; payment_fields_changed = True
                    if payment_instance.extra_amount_paid_date is not None: payment_instance.extra_amount_paid_date = None; payment_fields_changed = True
                    if payment_instance.extra_payment_remarks is not None: payment_instance.extra_payment_remarks = None; payment_fields_changed = True
                if payment_fields_changed: payment_instance.save()
            elif campaign_channel.extra_amount_applicable and ('extra_paid_amount' in data or 'extra_amount_paid_date' in data or 'extra_paid_remarks' in data):
                 logger.warning(f"Attempted to add extra payment details for CC {campaign_channel.id} but no Payment instance found.")
        
        elif updated_section == 'not_interested':
            if 'not_interested_reason' in data:
                campaign_channel.not_interested_reason = data.get('not_interested_reason')
                if 'not_interested_reason' not in cc_updated_fields: cc_updated_fields.append('not_interested_reason')

            if campaign_channel.not_interested_reason == 'Costly':
                deal_instance = campaign_channel.deal
                deal_created_this_request = False
                deal_fields_changed = False

                # Only create/update if deal_type is provided for 'Costly' reason
                if data.get('deal_type'):
                    if not deal_instance:
                        deal_instance = Deal()
                        deal_created_this_request = True
                    
                    if 'deal_type' in data: deal_instance.deal_type = data.get('deal_type'); deal_fields_changed = True
                    
                    # Default deal_stage to 'Rejected' if 'Costly' and not provided
                    deal_instance.deal_stage = data.get('deal_stage', 'Rejected')
                    deal_fields_changed = True # deal_stage is always set or defaulted here
                    
                    if 'guaranteed_amount' in data:
                        val = data.get('guaranteed_amount')
                        try: deal_instance.guaranteed_amount = Decimal(val) if val is not None and val != '' else Decimal('0.00')
                        except (InvalidOperation, TypeError): deal_instance.guaranteed_amount = Decimal('0.00')
                        deal_fields_changed = True
                    if 'slab_structure' in data: deal_instance.slab_structure = data.get('slab_structure'); deal_fields_changed = True
                    
                    # Clear affiliate commission if not an affiliate deal type for 'Costly'
                    if deal_instance.deal_type and 'affiliate' not in deal_instance.deal_type:
                        deal_instance.affiliate_commission = None
                        deal_fields_changed = True # If it was previously set

                    if deal_fields_changed or deal_created_this_request:
                        deal_instance.save()
                        if deal_created_this_request:
                            campaign_channel.deal = deal_instance
                            if 'deal' not in cc_updated_fields: cc_updated_fields.append('deal')
                elif not data.get('deal_type') and deal_instance: # If deal_type is cleared for a 'Costly' reason
                    campaign_channel.deal = None # Disassociate
                    if 'deal' not in cc_updated_fields: cc_updated_fields.append('deal')
                    # deal_instance.delete() # Optionally delete
            else: # Reason is NOT 'Costly'
                # If a deal exists, you might want to update its stage to 'Rejected' or clear it
                if campaign_channel.deal:
                    deal_instance = campaign_channel.deal
                    deal_instance.deal_stage = data.get('deal_stage', 'Rejected') # Default to Rejected
                    # Potentially clear other deal fields if it's no longer 'Costly'
                    # deal_instance.guaranteed_amount = None 
                    # deal_instance.slab_structure = None
                    # deal_instance.affiliate_commission = None
                    deal_instance.save()
            # else:
                # If reason is NOT 'Costly', you might want to clear specific Deal fields
                # For example, if a deal was previously 'Costly' and now isn't, should its amounts be nullified?
                # deal, deal_exists = Deal.objects.get_or_create(campaign_channel=campaign_channel)
                # if deal_exists and deal.deal_type related to 'Costly' logic:
                #    deal.guaranteed_amount = None
                #    deal.slab_structure = None
                #    deal.save()
                # This part needs clear business rules. For now, only updates if 'Costly'.

        # Save CampaignChannel instance ONLY if its direct fields were modified
        if cc_updated_fields:
            campaign_channel.save(update_fields=cc_updated_fields)

        return JsonResponse({'success': True, 'message': f'{updated_section.replace("_", " ")} data updated.'})

    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON.'}, status=400)
    except CampaignChannel.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'CampaignChannel not found.'}, status=404)
    except SearchResult.DoesNotExist: # Or your Channel model
        return JsonResponse({'success': False, 'error': 'Channel not found.'}, status=404)
    # Add DoesNotExist for Deal, VideoDelivery, Payment if get_or_create was not desired for some
    except ValidationError as e:
         return JsonResponse({'success': False, 'error': f"Validation Error: {', '.join(e.messages)}"}, status=400)
    except Exception as e:
        logger.error(f"Error updating campaign channel section for CC_PK {campaign_channel_pk}, Channel_PK {channel_pk}, Section {data.get('updated_section') if 'data' in locals() else 'N/A'}: {e}", exc_info=True)
        return JsonResponse({'success': False, 'error': f'An unexpected error occurred: {str(e)}'}, status=500)

@login_required
def get_campaign_channel_data_json(request,campaign_channel_id):
    """Return all data related to a CampaignChannel as JSON."""
    campaign_channel = get_object_or_404(
        CampaignChannel.objects.select_related(
            'campaign', 'deal', 'video_delivery', 'payment'
        ).filter(search_result__in=_search_result_queryset(request)),
        id=campaign_channel_id
    )

    data = {
        "campaign_channel": {
            "id": campaign_channel.id,
            "stage": campaign_channel.stage,
            "notes": campaign_channel.notes,
            "onboarding_date": campaign_channel.onboarding_date.isoformat() if campaign_channel.onboarding_date else None,
            "won_date": campaign_channel.won_date.isoformat() if campaign_channel.won_date else None,
            "not_interested_reason": campaign_channel.not_interested_reason,
            "created_at": campaign_channel.created_at.isoformat(),
            "updated_at": campaign_channel.updated_at.isoformat(),
            "search_result_id": campaign_channel.search_result_id,
        },
        "campaign": None,
        "deal": None,
        "video_delivery": None,
        "payment": None,
    }

    if campaign_channel.campaign:
        data["campaign"] = {
            "id": campaign_channel.campaign.id,
            "name": campaign_channel.campaign.name,
            "owner_id": campaign_channel.campaign.owner_id,
           
        }

    if campaign_channel.deal:
        data["deal"] = {
            "id": campaign_channel.deal.id,
            "deal_type": campaign_channel.deal.deal_type,
            "guaranteed_amount": str(campaign_channel.deal.guaranteed_amount) if campaign_channel.deal.guaranteed_amount is not None else None,
            "slab_structure": campaign_channel.deal.slab_structure,
            "affiliate_commission": str(campaign_channel.deal.affiliate_commission) if campaign_channel.deal.affiliate_commission is not None else None,
            "status": campaign_channel.deal.status,
            "deal_stage": campaign_channel.deal.deal_stage,
            "created_at": campaign_channel.deal.created_at.isoformat(),
            "updated_at": campaign_channel.deal.updated_at.isoformat(),
        }

    if campaign_channel.video_delivery:
        data["video_delivery"] = {
            "id": campaign_channel.video_delivery.id,
            "delivery_type": campaign_channel.video_delivery.delivery_type,
            "duration_seconds": campaign_channel.video_delivery.duration_seconds,
            "talking_points": campaign_channel.video_delivery.talking_points,
            "requirements": campaign_channel.video_delivery.requirements,
            "committed_video_date": campaign_channel.video_delivery.committed_video_date.isoformat() if campaign_channel.video_delivery.committed_video_date else None,
            "views_target": campaign_channel.video_delivery.views_target,
            "video_released_date": campaign_channel.video_delivery.video_released_date.isoformat() if campaign_channel.video_delivery.video_released_date else None,
            "video_released_youtube_id": campaign_channel.video_delivery.video_released_youtube_id,
            "views_achieved": campaign_channel.video_delivery.views_achieved,
            "video_performance_remarks": campaign_channel.video_delivery.video_performance_remarks,
            "created_at": campaign_channel.video_delivery.created_at.isoformat(),
            "updated_at": campaign_channel.video_delivery.updated_at.isoformat(),
        }

    if campaign_channel.payment:
        data["payment"] = {
            "id": campaign_channel.payment.id,
            "payment_type": campaign_channel.payment.payment_type,
            "amount": str(campaign_channel.payment.amount) if campaign_channel.payment.amount is not None else None,
            "paid_date": campaign_channel.payment.paid_date.isoformat() if campaign_channel.payment.paid_date else None,
            "bank_details": campaign_channel.payment.bank_details,
            "status": campaign_channel.payment.status,
            "extra_paid_amount": str(campaign_channel.payment.extra_paid_amount) if campaign_channel.payment.extra_paid_amount is not None else None,
            "extra_amount_paid_date": campaign_channel.payment.extra_amount_paid_date.isoformat() if campaign_channel.payment.extra_amount_paid_date else None,
            "extra_payment_remarks": campaign_channel.payment.extra_payment_remarks,
            "created_at": campaign_channel.payment.created_at.isoformat(),
            "updated_at": campaign_channel.payment.updated_at.isoformat(),
        }
   
    return JsonResponse(data)

@login_required
def add_tags(request):
    """Add new tags to the system."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        data = json.loads(request.body)
        new_tags = data.get('tags', [])
        group_name = data.get('group')
        
        if not new_tags:
            return JsonResponse({'success': False, 'error': 'No tags provided'})
        
        # Clean and format tags
        cleaned_tags = [tag.strip().lower() for tag in new_tags if tag.strip()]
        
        # Create a new Tag instance with the tags and group
        tag_instance = Tag.objects.create(
            tags=cleaned_tags,
            group=group_name if group_name else None
        )
        
        return JsonResponse({
            'success': True,
            'message': f'Successfully added {len(cleaned_tags)} tags to group {group_name if group_name else "Ungrouped"}',
            'tags': cleaned_tags
        })
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON data'})
    except Exception as e:
        logger.error(f"Error adding tags: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
def refresh_tags(request):
    """Refresh about, tags, and category for filtered channels."""
    activity = ActivityLog.create_activity(
        user_id=request.user.id,
        activity_type=ActivityLog.TYPE_REFRESH,
        title="Refresh about, tags, and category for filtered channels",
        details={'batch_refresh': True, 'about_tags_category_only': True}
    )

    try:
        SearchLog.create_refresh_log(batch_id=activity.batch_id, status="started")

        # Parse filters from request body
        try:
            data = json.loads(request.body)
            filters = data.get('filters', {})
            logger.debug("Received filters for about/tag/category refresh: %s", filters)
        except Exception as e:
            logger.warning("Failed to parse filters for about/tag/category refresh: %s", str(e))
            filters = {} # Default to no filters if parsing fails

        # Apply filters using the shared helper function
        queryset = _get_filtered_channels(filters, request)

        # Process all filtered channels (with a reasonable safety limit)
        total_filtered = queryset.count()
        if total_filtered > 1000:
            # Apply a reasonable limit for performance
            channels = queryset.order_by('data_refreshed_at')[:1000]
        else:
            # Process all filtered channels
            channels = queryset.order_by('data_refreshed_at')
        actual_count = len(channels)  # Get the actual number of channels being refreshed

        xai_service = XAIService()
        about_service = AboutService()  # This now handles category generation internally
        success_count = 0
        error_count = 0

        for i, channel in enumerate(channels):
            try:
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"started about/tag/category refresh for channel {i+1} of {len(channels)}"
                )

                # Get recent videos for about, tag, and category generation
                recent_videos = xai_service.get_channel_video_titles(channel.channel_id)
                
                # Generate about, about_tags, and category in one call
                about_result = about_service.generate_about_and_tags(
                    channel_name=channel.channel_name,
                    channel_description=channel.channel_description,
                    latest_videos=recent_videos
                )
                
                # Update channel with about description, tags, and category
                channel.about = about_result.get('about', '')
                # Parse about_tags string into list for tags field
                about_tags_str = about_result.get('about_tags', '')
                if about_tags_str:
                    about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                    channel.tags = about_tags_list
                else:
                    channel.tags = []
                
                # Update category if generated
                if about_result.get('category'):
                    channel.relevant_category = about_result['category']
                
                # Save the channel
                channel.save()

                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"completed about/tag/category refresh for channel {i+1} of {len(channels)}"
                )
                success_count += 1

            except Exception as e:
                logger.error(f"About/Tag/Category refresh error for channel {channel.channel_id}: {str(e)}")
                SearchLog.create_refresh_log(
                    batch_id=activity.batch_id,
                    channel_id=channel.channel_id,
                    status=f"failed about/tag/category refresh for channel {i+1} of {len(channels)}: {str(e)}"
                )
                error_count += 1

        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"completed with {success_count} successes and {error_count} errors"
        )
        activity.mark_success({
            'channels_processed': len(channels),
            'success_count': success_count,
            'error_count': error_count
        })

        message = f"Refreshed about, tags, and category for {success_count} channels successfully. {error_count} failed."

        return JsonResponse({
            'status': 'success',
            'message': message,
            'batch_id': str(activity.batch_id),
            'total': actual_count,
            'success_count': success_count,
            'error_count': error_count,
            'skipped_count': 0
        })

    except Exception as e:
        logger.error(f"Batch about/tag/category refresh error: {str(e)}")
        SearchLog.create_refresh_log(
            batch_id=activity.batch_id,
            status=f"failed: {str(e)}"
        )
        activity.mark_error(str(e))
        return JsonResponse({
            'status': 'error',
            'message': f"Error during about/tag/category refresh: {str(e)}",
            'batch_id': str(activity.batch_id)
        }, status=500)




  # Only if this is an API endpoint called from JavaScript
def update_relevance_text(request, channel_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)

    try:
        data = json.loads(request.body)
        relevance_text = data.get('relevance_text')
        
        # Validate input
        if relevance_text not in ['', 'relevant', 'not relevant', 
                          'not specified', 'relevant verified', 
                          'not relevant verified']:
            return JsonResponse(
                {'status': 'error', 'message': 'Invalid relevance text'},
                status=400
            )
        
        channel = _search_result_queryset(request).get(id=channel_id)
        channel.is_relevant_text = relevance_text
        channel.save()

        return JsonResponse({'status': 'success', 'relevance_text': relevance_text})
    
    except SearchResult.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Channel not found'}, status=404)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON'}, status=400)
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@login_required
def refresh_category(request):
    """Refresh category, about, and tags for filtered channels (Async)."""
    # Import the task inside the function to avoid circular imports
    from core.tasks import refresh_category_async
    
    try:
        # Parse filters from request body
        try:
            data = json.loads(request.body)
            filters = data.get('filters', {})
            logger.debug("Received filters for async category/about/tags refresh: %s", filters)
        except Exception as e:
            logger.warning("Failed to parse filters for async category/about/tags refresh: %s", str(e))
            filters = {} # Default to no filters if parsing fails

        # Start the async task

        task = refresh_category_async.delay(filters, request.user.id)
        
        logger.info(f"Started async category refresh task with ID: {task.id}")

        return JsonResponse({
            'status': 'started',
            'message': 'Category, about, and tags refresh has been started. You can check the progress in activity logs.',
            'task_id': task.id
        })

    except Exception as e:
        logger.error(f"Error starting async category/about/tags refresh: {str(e)}")
        return JsonResponse({
            'status': 'error',
            'message': f"Error starting category/about/tags refresh: {str(e)}"
        }, status=500)

@login_required
def refresh_language(request):
    """Refresh language for filtered channels (Async)."""
    from core.tasks import refresh_language_async

    try:
        # Parse filters from request body
        try:
            data = json.loads(request.body)
            filters = data.get('filters', {})
            logger.debug("Received filters for async language refresh: %s", filters)
        except Exception as e:
            logger.warning("Failed to parse filters for async language refresh: %s", str(e))
            filters = {} # Default to no filters if parsing fails

        # Start the async task
        task = refresh_language_async.delay(filters, request.user.id)
        logger.info(f"Started async language refresh task with ID: {task.id}")

        return JsonResponse({
            'status': 'started',
            'message': 'Language refresh has been started. You can check the progress in activity logs.',
            'task_id': task.id
        })

    except Exception as e:
        logger.error(f"Error starting async language refresh: {str(e)}")
        return JsonResponse({
            'status': 'error',
            'message': f"Error starting language refresh: {str(e)}"
        }, status=500)
