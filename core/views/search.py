import logging
import traceback
import time
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from googleapiclient.errors import HttpError
from django.http import JsonResponse

from core.company_scope import scoped_queryset
from core.forms import SearchForm
from core.models import ActivityLog, SearchLog, SearchResult
from core.services.youtube_service import YouTubeService
from core.services.tiktok_service import TikTokService
from core.services.xai_service import XAIRateLimitError, XAIQuotaExceededError

logger = logging.getLogger(__name__)

def search(request):
    """Search form view."""
    form = SearchForm()
    return render(request, 'search.html', {'form': form})

def search_results(request):
    """Process search form and display results with nested combinations."""
    if request.method == 'POST':
        form = SearchForm(request.POST)
        if not form.is_valid():
            logger.error(f"Form validation failed: {form.errors}")
            return render(request, 'search.html', {'form': form, 'has_errors': True})
            
        # Get form data
        keyword_str = form.cleaned_data['keyword']
        keywords = [k.strip() for k in keyword_str.split(',') if k.strip()]
        regions = request.POST.getlist('region[]') or []
        days_before_list = request.POST.getlist('days_before[]') or ['90']
        max_results = form.cleaned_data['max_results']
        language = form.cleaned_data['language']
        platform = form.cleaned_data.get('platform', 'youtube')  # Get platform, default to YouTube

        # Handle days_before - default to [90] if empty
        if not days_before_list:
            days_before_list = ['90']  # Keep as string to match form input
        # Convert days to integers
        try:
            days_before_list = [int(days) for days in days_before_list if days]
        except ValueError:
            days_before_list = [90]

        # Create activity log
        activity = ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SEARCH,
            title=f"Search for {len(keywords)} keywords across {len(regions)} regions on {platform.title()}",
            details={
                'keywords': keywords,
                'regions': regions,
                'days_before_list': days_before_list,
                'max_results': max_results,
                'language': language,
                'platform': platform,
                'status': 'Starting search...'
            }
        )

        # Initialize variables
        all_channels = []
        total_channels_found = 0
        duplicate_count = 0
        seen_channel_ids = set()
        write_company = getattr(request, 'active_company', None)

        try:
            # Initialize the appropriate service based on platform
            if platform == 'tiktok':
                search_service = TikTokService(user=request.user, language=language)
                platform_name = "TikTok"
            else:
                search_service = YouTubeService(
                    user=request.user,
                    language=language,
                    company=getattr(request, 'active_company', None),
                )
                platform_name = "YouTube"
            
            # Process each combination of keyword, region, and days_before
            logger.info(f"Processing {len(keywords)} keywords, {len(regions)} regions, {len(days_before_list)} durations on {platform_name}")
            start_time = time.time()
            should_stop = False
            for keyword in keywords:
                if should_stop:
                    break
                for region in regions:
                    if should_stop:
                        break
                    for days_before in days_before_list:
                        remaining_results = max_results - len(all_channels)
                        if remaining_results <= 0:
                            should_stop = True
                            break

                        # Update activity log with current combination
                        activity.details.update({
                            'current_keyword': keyword,
                            'current_region': region,
                            'current_days_before': days_before,
                            'status': f'Searching {keyword} in {region} for {days_before} days on {platform_name}'
                        })
                        activity.save()

                        try:
                            # Perform search for this combination
                            logger.info(f"Searching: {keyword} in {region} for {days_before} days on {platform_name}")
                            search_results = search_service.search_channels(
                                keyword=keyword,
                                region=region if region else None,
                                max_results=remaining_results,
                                days_before=days_before,
                                batch_id=activity.batch_id,
                                language=language,
                                company=write_company,
                            )
                        except HttpError as e:
                            error_msg = f"{platform_name} API error: {e.reason}"
                            logger.error(error_msg)
                            activity.mark_error(error_msg)
                            messages.error(request, error_msg)
                            return render(request, 'search.html', {'form': form, 'has_errors': True})
                        except Exception as e:
                            error_msg = f"Search error: {str(e)}"
                            logger.error(error_msg)
                            activity.mark_error(error_msg)
                            messages.error(request, error_msg)
                            return render(request, 'search.html', {'form': form, 'has_errors': True})
                        if search_results and search_results.get('channels'):
                            for channel in search_results['channels']:
                                channel_id = channel['channel_id']
                                if channel_id in seen_channel_ids:
                                    duplicate_count += 1
                                    logger.debug(f"Skipping duplicate channel in current search run: {channel_id}")
                                    continue
                                seen_channel_ids.add(channel_id)
                                all_channels.append(channel)
                                total_channels_found += 1
                                if len(all_channels) >= max_results:
                                    should_stop = True
                                    break

                        if should_stop:
                            break

            # Update activity with final results
            activity.details.update({
                'status': 'completed',
                'total_channels_found': total_channels_found,
                'duplicate_channels': duplicate_count,
                'unique_channels_added': len(all_channels)
            })
            activity.mark_success({
                'channels_found': len(all_channels),
                'total_results': total_channels_found + duplicate_count
            })

            end_time = time.time()
            elapsed_time = round(end_time - start_time, 2)
            total_channels_found = len(all_channels)

            logger.info(f"Search completed in {elapsed_time} seconds")
            logger.info(f"{elapsed_time} seconds invested to fetch {total_channels_found + duplicate_count} channels on {platform_name}")
            print(f"{elapsed_time} seconds invested to fetch {total_channels_found + duplicate_count} channels on {platform_name}")

            # Redirect to channels list
            if all_channels:
                messages.success(request, f"Found {len(all_channels)} unique {platform_name} {'creators' if platform == 'tiktok' else 'channels'} across all searches")
            else:
                messages.warning(request, "No new channels found")
            channels_url = reverse('core:channels_list')
            return redirect(f"{channels_url}?batch_id={activity.batch_id}")

        except (XAIRateLimitError, XAIQuotaExceededError) as e:
            # Handle xAI-specific errors BEFORE the general Exception handler
            logger.error(f"xAI limit reached: {str(e)}")
            
            # Create a log entry
            SearchLog.create_refresh_log(
                batch_id=activity.batch_id,
                status=f"search aborted: {str(e)}"
            )
            
            # Mark the activity as failed
            activity.mark_error(str(e))
            
            # Return a response to the user
            messages.error(request, f"Search aborted: {str(e)}")
            
            # For AJAX requests, return a JSON response
            return JsonResponse({
                'status': 'error',
                'message': str(e),
                'aborted': True
            })
            
        except Exception as e:
            # Handle all other exceptions
            logger.error(f"Search error: {str(e)}\n{traceback.format_exc()}")
            activity.details.update({
                'status': 'error',
                'error': str(e),
                'stack_trace': traceback.format_exc()
            })
            activity.mark_error(str(e))
            messages.error(request, f"Error during search: {str(e)}")
            return render(request, 'search.html', {'form': form})
            
    else:
        form = SearchForm()

    return render(request, 'search.html', {'form': form})
