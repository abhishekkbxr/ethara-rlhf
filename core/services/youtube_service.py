import os
import logging
import statistics
import numpy as np
import isodate
import traceback
import time
import gc
from datetime import datetime, timedelta, date # Added date
import datetime as dt # Added for timezone.utc replacement
from django.conf import settings
from django.utils import timezone
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from django.db.models import F, Q # Added F for atomic updates

from core.company_context import CLIPWISE_COMPANY_SLUG
from core.models import Video, SearchLog, SearchResult, Settings, YouTubeApiKey
from core.services.xai_service import XAIService
from core.utils.api_key_switcher import (
    should_reset_keys,
    switch_or_reset_keys,
    handle_api_error,
    api_call_with_retry,
    get_active_api_key_string,
    get_active_api_key_string_for_language,
    switch_or_reset_keys_for_language,
    record_api_key_failure,
    record_api_key_success
)

from core.services.about_service import AboutService
from core.utils.email_extractor import extract_emails
from core.utils.channel_evaluator import check_early_eligibility, check_full_eligibility

# Disable verbose debug logging from googleapiclient
logging.getLogger('googleapiclient.discovery').setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


# --- validation function to check Valid api key ----
def validate_api_key(api_key_string):

    if not api_key_string:
        return False, "API key string is empty."

    try:
        # Build a temporary client for validation
        validation_client = build(
            "youtube", "v3",
            developerKey=api_key_string,
            cache_discovery=False # Avoid caching issues
        )
        # Perform a lightweight request that only requires an API key (not user auth)
        # Listing video categories is a common way to check key validity.
        validation_client.videoCategories().list(part='snippet', regionCode='US').execute()
        logger.debug(f"API key ending in ...{api_key_string[-4:]} validated successfully.")
        return True, None # Key is valid
    except HttpError as e:
        error_reason = getattr(e, 'reason', str(e))
        error_status = getattr(e.resp, 'status', 'Unknown')
        logger.warning(f"Validation failed for key ending ...{api_key_string[-4:]}: Status {error_status}, Reason: {error_reason}")
        # Consider quota exceeded (403) as 'valid' for rotation purposes,
        # but other errors (e.g., 400 Bad Request - invalid key) as 'invalid'.
        if error_status == 403 and "quotaExceeded" in str(e):
            return True, "Quota Exceeded" # Still valid, just exhausted for now
        elif error_status == 400:
             return False, f"Invalid Key (HTTP 400: {error_reason})"
        else:
            return False, f"Validation Error (HTTP {error_status}: {error_reason})"
    except Exception as e:
        # Catch other potential errors during build or execute
        logger.error(f"Unexpected error validating key ending ...{api_key_string[-4:]}: {str(e)}", exc_info=True)
        return False, f"Unexpected Validation Error: {str(e)}"


class YouTubeService:
    """Service for interacting with the YouTube API."""

    def __init__(self, user=None, language=None, company=None):
        self.user = user
        self.language = language  # Store language for key management
        self.company = company
        self.client = None
        self.MAX_RESULTS = 50
        self.API_REQUEST_TIMEOUT = 10
        self.API_QUOTA_DELAY = 0.5
        self.MAX_RETRIES = 1
        self.VIDEO_BATCH_SIZE = 20
        self.MAX_VIDEOS_PER_CHANNEL = 100
        self.MAX_PAGES = 2
        self.MIN_CHANNEL_SUBSCRIBERS = 1000
        self.MIN_VIDEO_DURATION_SECONDS = 60
        self.MAX_STORED_VIDEOS_PER_CHANNEL = 10
        self.xai_service = XAIService()
        
        if language:
            # Initialize with language-specific key
            self.client = self._create_client_for_language(language)
        else:
            # Fallback to old behavior for backward compatibility
            self.client = self._create_client()

# ......... Logic For Automatic Youtube API switching on Exaust and Automatic Reset ..........

    def _should_reset_keys(self):
        """
        Check if keys should be reset.
        Delegated to the utility function in api_key_switcher.py
        """
        return should_reset_keys(company=self.company)

    def youtubeApiKeySwitcher(self, failure_reason=None):
        """
        Handle key switching when quota is hit or when a reset is needed.
        Uses language-specific switching if language is set, otherwise falls back to general switching.
        """
        if self.language:
            return switch_or_reset_keys_for_language(
                self.language,
                lambda: self.refresh_client_for_language(self.language),
                failure_reason=failure_reason,
                company=self.company,
            )
        else:
            return switch_or_reset_keys(self.refresh_client, failure_reason=failure_reason, company=self.company)

    def _handle_api_error(self, error, operation):
        """
        Handle YouTube API errors after retries and switching attempts.
        Uses language-specific error handling if language is set.
        """
        if self.language:
            # Use language-specific switcher
            switcher_func = lambda failure_reason=None: switch_or_reset_keys_for_language(
                self.language,
                lambda: self.refresh_client_for_language(self.language),
                failure_reason=failure_reason,
                company=self.company,
            )
        else:
            switcher_func = self.youtubeApiKeySwitcher
        
        return handle_api_error(
            error,
            operation,
            switcher_func,
            language_code=self.language,
            company=self.company,
        )

    def _api_call_with_retry(self, api_call, operation_name):
        """
        Execute API call with retry logic, rate limiting, key switching, and last_used_date update.
        Uses language-specific switching if language is set.
        """
        if self.language:
            # Use language-specific switcher
            switcher_func = lambda failure_reason=None: switch_or_reset_keys_for_language(
                self.language,
                lambda: self.refresh_client_for_language(self.language),
                failure_reason=failure_reason,
                company=self.company,
            )
        else:
            switcher_func = self.youtubeApiKeySwitcher
        
        return api_call_with_retry(
            api_call,
            operation_name,
            self.client,
            self.MAX_RETRIES,
            self.API_QUOTA_DELAY,
            switcher_func,
            language_code=self.language,
            company=self.company,
        )

    def _get_active_api_key_string(self):
        """
        Gets the key string of the active and valid key. Handles switching and validation.
        Delegated to the utility function in api_key_switcher.py
        """
        if self.language:
            return get_active_api_key_string_for_language(
                self.language,
                self.refresh_client,
                company=self.company,
            )
        return get_active_api_key_string(self.refresh_client, company=self.company)

    def _sync_key_context(self, language=None, company=None):
        """
        Sync language/company context and refresh client if context changed.
        """
        context_changed = False

        if language and language != self.language:
            self.language = language
            context_changed = True

        if company is not None and getattr(self.company, "id", None) != company.id:
            self.company = company
            context_changed = True

        if context_changed:
            if self.language:
                self.refresh_client_for_language(self.language)
            else:
                self.refresh_client()
        

    def _create_client(self):
        """Create and return a YouTube API client using the determined active key."""
        try:
            api_key_string = self._get_active_api_key_string()
            print(f"api_key_string: {api_key_string}")
            if not api_key_string:
                raise ValueError("No YouTube API key available (checked DB, fallback, and settings). Please add a valid key.")

            logger.info(f"Creating YouTube client with API key ending in: ...{api_key_string[-4:]}")
            youtube_client = build(
                "youtube", "v3",
                developerKey=api_key_string,
                cache_discovery=False # Important for key switching
            )
            active_keys = YouTubeApiKey.objects.filter(is_active=True)
            if self.company is not None:
                active_keys = active_keys.filter(company=self.company)
            active_key = active_keys.first()
            record_api_key_success(active_key)
            return youtube_client

        except Exception as e:
            error_msg = f"Failed to create YouTube client: {str(e)}"
            active_keys = YouTubeApiKey.objects.filter(is_active=True)
            if self.company is not None:
                active_keys = active_keys.filter(company=self.company)
            active_key = active_keys.first()
            record_api_key_failure(active_key, error_msg)
            logger.error(f"{error_msg}\nStack trace:\n{traceback.format_exc()}")
            raise Exception(error_msg)

    def refresh_client(self):
        """Ensure the client is using the currently active API key."""
        try:
            logger.debug("Attempting to refresh YouTube client...")
            new_api_key_string = self._get_active_api_key_string() # Gets current active key string, handles fallback
            if not new_api_key_string:
                 raise ValueError("Cannot refresh client: No API key could be determined as active.")

            current_key_string = getattr(self.client, '_developerKey', None)

            # Refresh only if the key string is different or client is None
            if new_api_key_string != current_key_string or self.client is None:
                logger.info(f"API key changed or client not initialized. Recreating client.")
                self.client = self._create_client() # Recreate using the latest active key
                logger.info(f"YouTube client refreshed successfully.")
            else:
                logger.debug("API key string has not changed. No client refresh needed.")

            return True
        except Exception as e:
            error_msg = f"Failed to refresh YouTube client: {str(e)}"
            logger.error(f"{error_msg}\nStack trace:\n{traceback.format_exc()}")
            # Don't raise here, allow operations to potentially continue if client exists
            return False

    def _create_client_for_language(self, language_code):
        """Create YouTube API client using language-specific key."""
        try:
            api_key_string = get_active_api_key_string_for_language(
                language_code, 
                lambda: self.refresh_client_for_language(language_code),
                company=self.company,
            )
            if not api_key_string:
                raise ValueError(f"No YouTube API key available for language '{language_code}'")

            logger.info(f"Creating YouTube client for language '{language_code}' with API key ending in: ...{api_key_string[-4:]}")
            youtube_client = build(
                "youtube", "v3",
                developerKey=api_key_string,
                cache_discovery=False
            )
            active_keys = YouTubeApiKey.objects.filter(language=language_code, is_active=True)
            if self.company is not None:
                active_keys = active_keys.filter(company=self.company)
            active_key = active_keys.first()
            record_api_key_success(active_key)
            return youtube_client

        except Exception as e:
            error_msg = f"Failed to create YouTube client for language '{language_code}': {str(e)}"
            active_keys = YouTubeApiKey.objects.filter(language=language_code, is_active=True)
            if self.company is not None:
                active_keys = active_keys.filter(company=self.company)
            active_key = active_keys.first()
            record_api_key_failure(active_key, error_msg)
            logger.error(error_msg)
            raise Exception(error_msg)

    def refresh_client_for_language(self, language_code):
        """Refresh client with current active key for specific language."""
        try:
            new_api_key_string = get_active_api_key_string_for_language(
                language_code,
                lambda: self.refresh_client_for_language(language_code),
                company=self.company,
            )
            
            current_key_string = getattr(self.client, '_developerKey', None)
            
            if new_api_key_string != current_key_string or self.client is None:
                logger.info(f"API key changed for language '{language_code}'. Recreating client.")
                self.client = self._create_client_for_language(language_code)
                logger.info(f"YouTube client refreshed successfully for language '{language_code}'.")
            
            return True
        except Exception as e:
            logger.error(f"Failed to refresh YouTube client for language '{language_code}': {str(e)}")
            return False

    def handle_quota_error_for_language(self, language_code):
        """Handle quota exceeded error for specific language."""
        logger.warning(f"Quota exceeded for language '{language_code}'. Attempting key switch...")
        return switch_or_reset_keys_for_language(
            language_code,
            lambda: self.refresh_client_for_language(language_code),
            failure_reason="Quota Exceeded",
            company=self.company,
        )

# .............................................................................................

# ......... Logic to Fetch channels, get video stats and check eligibility and relavency  ..........

    def _save_video_details(self, video_data, channel_id, playlist_id):
        """Save video details to database."""
        try:
            video_id = video_data.get('id')
            if not video_id:
                return None

            # Create or update video
            try:
                video = Video.objects.get(video_id=video_id)
            except Video.DoesNotExist:
                video = Video(video_id=video_id)

            # Basic info
            video.channel_id = channel_id
            video.playlist_id = playlist_id
            video.platform = 'youtube'

            # Title - try both locations in response
            video.title = (
                video_data.get('snippet', {}).get('title') or
                video_data.get('title') or
                ''
            )[:255] # Match model max_length

            # Published date
            published_at_str = (
                video_data.get('snippet', {}).get('publishedAt') or
                video_data.get('contentDetails', {}).get('videoPublishedAt')
            )
            if published_at_str:
                try:
                    # Handle different possible formats, prioritize ISO format
                    if published_at_str.endswith('Z'):
                        naive_dt = datetime.strptime(published_at_str, "%Y-%m-%dT%H:%M:%SZ")
                    else: # Attempt parsing without Z if needed
                         naive_dt = datetime.fromisoformat(published_at_str)
                    video.published_at = timezone.make_aware(naive_dt, dt.timezone.utc)
                except ValueError as e:
                    logger.warning(f"Invalid date format for video {video_id}: {published_at_str} - {str(e)}")
                    video.published_at = timezone.now() # Fallback
            else:
                logger.warning(f"No published date for video {video_id}, using current time")
                video.published_at = timezone.now()

            # Statistics
            statistics_data = video_data.get('statistics', {})
            video.views = int(statistics_data.get('viewCount', 0))
            video.likes = int(statistics_data.get('likeCount', 0))
            video.comments = int(statistics_data.get('commentCount', 0))

            # Store additional metadata
            snippet_data = video_data.get('snippet', {})
            video.meta = {
                'description': snippet_data.get('description'),
                'tags': snippet_data.get('tags', []),
                'categoryId': snippet_data.get('categoryId'),
                'language': snippet_data.get('defaultLanguage'),
                'privacyStatus': video_data.get('status', {}).get('privacyStatus')
            }

            # Update duration
            content_details = video_data.get('contentDetails', {})
            duration_str = content_details.get('duration', 'PT0S')
            try:
                video.duration_seconds = int(isodate.parse_duration(duration_str).total_seconds())
            except isodate.ISO8601Error:
                 logger.warning(f"Could not parse duration '{duration_str}' for video {video_id}. Setting to 0.")
                 video.duration_seconds = 0

            if video.duration_seconds <= self.MIN_VIDEO_DURATION_SECONDS:
                logger.debug(
                    f"Skipping video {video_id} storage because duration "
                    f"{video.duration_seconds}s is <= {self.MIN_VIDEO_DURATION_SECONDS}s"
                )
                return None
            
            video.save()
            logger.debug(f"Saved video {video_id} with duration {video.duration_seconds}s to database")
            return video
            

        except Exception as e:
            logger.error(f"Error saving video {video_id}: {str(e)}", exc_info=True)
            return None

    def _process_video_batch(self, video_ids, channel_id, playlist_id, max_videos=None):
        """Process a batch of video IDs and return their details."""
        if not video_ids:
            return []
        try:
            response = self._api_call_with_retry(
                lambda: self.client.videos().list(
                    part='statistics,contentDetails,snippet',
                    id=','.join(video_ids[:50])  # API limit of 50
                ).execute(),
                "fetching video details batch"
            )

            if not response or 'items' not in response:
                logger.warning(f"No items in video details response for batch starting with {video_ids[0]}")
                return []

            processed_stats = []
            for item in response['items']:
                try:
                    video = self._save_video_details(item, channel_id, playlist_id)
                    if video:
                        processed_stats.append({
                            'views': video.views,
                            'comments': video.comments
                        })
                    if max_videos and len(processed_stats) >= max_videos:
                        break
                except Exception as e:
                    logger.error(f"Error processing single video {item.get('id')} in batch: {str(e)}")
                    continue # Skip this video

            return processed_stats

        except Exception as e:
            # Log error specific to batch processing
            logger.error(f"Error processing video batch for channel {channel_id}: {str(e)}", exc_info=True)
            return [] # Return empty list on batch error

    def _enforce_channel_video_storage_limit(self, channel_id):
        """Keep only latest long-form videos per channel in storage."""
        channel_videos = Video.objects.filter(channel_id=channel_id, platform='youtube')
        channel_videos.filter(duration_seconds__lte=self.MIN_VIDEO_DURATION_SECONDS).delete()

        keep_video_ids = list(
            channel_videos.filter(duration_seconds__gt=self.MIN_VIDEO_DURATION_SECONDS)
            .order_by('-published_at', '-updated_at')
            .values_list('video_id', flat=True)[:self.MAX_STORED_VIDEOS_PER_CHANNEL]
        )

        if keep_video_ids:
            channel_videos.filter(duration_seconds__gt=self.MIN_VIDEO_DURATION_SECONDS).exclude(
                video_id__in=keep_video_ids
            ).delete()
        else:
            channel_videos.filter(duration_seconds__gt=self.MIN_VIDEO_DURATION_SECONDS).delete()

    def _get_channel_video_stats(self, channel_id, uploads_playlist_id):
        """Calculate video statistics for a channel with memory optimization."""
        try:
            logger.info(f"Calculating video stats for channel ID: {channel_id}")

            settings_obj = Settings.get_current(platform='youtube')
            months_lookback = settings_obj.stats_months_lookback if settings_obj else 4
            cutoff_date = timezone.now() - timedelta(days=30 * months_lookback)
            logger.info(f"Using lookback period: {months_lookback} months (cutoff: {cutoff_date.date()})")


            all_video_stats = []
            next_page_token = None
            page_count = 0
            total_videos_fetched = 0

            while (
                page_count < self.MAX_PAGES
                and total_videos_fetched < self.MAX_VIDEOS_PER_CHANNEL
                and len(all_video_stats) < self.MAX_STORED_VIDEOS_PER_CHANNEL
            ):
                try:
                    max_results_this_page = min(50, self.MAX_VIDEOS_PER_CHANNEL - total_videos_fetched)
                    if max_results_this_page <= 0: break # Exit if limit reached

                    response = self._api_call_with_retry(
                        lambda: self.client.playlistItems().list(
                            part='contentDetails,snippet',
                            playlistId=uploads_playlist_id,
                            maxResults=max_results_this_page,
                            pageToken=next_page_token
                        ).execute(),
                        f"fetching playlist items page {page_count + 1} for {uploads_playlist_id}"
                    )

                    if not response or 'items' not in response:
                        logger.debug(f"No more items found in playlist {uploads_playlist_id} for channel {channel_id}")
                        break

                    items = response.get('items', [])
                    logger.debug(f"Fetched {len(items)} playlist items on page {page_count + 1}")

                    video_ids_to_process = []
                    latest_video_date = None # Track latest date for cutoff check

                    for item in items:
                        content_details = item.get('contentDetails', {})
                        snippet = item.get('snippet', {})
                        video_id = content_details.get('videoId')
                        published_at_str = snippet.get('publishedAt')

                        if video_id and published_at_str:
                            try:
                                # Parse publish date
                                # Parse publish date
                                if published_at_str.endswith('Z'):
                                    # YouTube 'Z' means UTC. Parse as naive, then make aware using UTC.
                                    naive_dt = datetime.strptime(published_at_str, "%Y-%m-%dT%H:%M:%SZ")
                                    publish_date = timezone.make_aware(naive_dt, dt.timezone.utc) # Use Python's UTC
                                else:
                                    # Attempt parsing other ISO formats, which might include timezone info
                                    publish_date = datetime.fromisoformat(published_at_str)
                                    # If parsing resulted in a naive datetime, make it aware using UTC.
                                    # APIs generally return UTC or timezone-aware strings.
                                    if timezone.is_naive(publish_date):
                                        # Assume UTC if naive after parsing non-'Z' format
                                        publish_date = timezone.make_aware(publish_date, dt.timezone.utc)


                                # Update latest date seen
                                if latest_video_date is None or publish_date > latest_video_date:
                                     latest_video_date = publish_date

                                # Check if video is within lookback period
                                if publish_date >= cutoff_date:
                                    video_ids_to_process.append(video_id)
                                    total_videos_fetched += 1
                                    if total_videos_fetched >= self.MAX_VIDEOS_PER_CHANNEL:
                                        break # Stop collecting if max videos reached
                                else:
                                    # If we encounter a video older than the cutoff, assume subsequent ones are too (optimization)
                                    logger.debug(f"Video {video_id} ({publish_date.date()}) is older than cutoff {cutoff_date.date()}, stopping playlist scan.")
                                    next_page_token = None # Force loop exit
                                    break

                            except ValueError:
                                logger.warning(f"Invalid date format for video {video_id}: {published_at_str}")
                                continue # Skip this item

                    # Process the collected batch of video IDs
                    if video_ids_to_process:
                         logger.debug(f"Processing batch of {len(video_ids_to_process)} video IDs.")
                         remaining_video_slots = self.MAX_STORED_VIDEOS_PER_CHANNEL - len(all_video_stats)
                         batch_stats = self._process_video_batch(
                             video_ids_to_process,
                             channel_id,
                             uploads_playlist_id,
                             max_videos=remaining_video_slots,
                         )
                         if batch_stats:
                             all_video_stats.extend(batch_stats)
                         if len(all_video_stats) >= self.MAX_STORED_VIDEOS_PER_CHANNEL:
                             logger.info(
                                 f"Reached channel storage limit ({self.MAX_STORED_VIDEOS_PER_CHANNEL}) "
                                 f"for channel {channel_id}."
                             )
                             break
                         # Explicitly clear list to potentially help GC
                         video_ids_to_process.clear()
                         gc.collect() # Suggest garbage collection

                    # Check if we should stop fetching pages
                    if total_videos_fetched >= self.MAX_VIDEOS_PER_CHANNEL:
                         logger.info(f"Reached video fetch limit ({self.MAX_VIDEOS_PER_CHANNEL}) for channel {channel_id}.")
                         break

                    page_count += 1
                    next_page_token = response.get('nextPageToken')
                    if not next_page_token:
                        logger.debug("No more pages in playlist response.")
                        break # Exit outer loop if no more pages

                except Exception as page_error:
                    logger.error(f"Error fetching or processing playlist page {page_count + 1} for channel {channel_id}: {page_error}", exc_info=True)
                    # Decide whether to break or continue based on error type if needed
                    break # Stop processing this channel on page error

            # --- Calculate final statistics ---
            all_video_stats = all_video_stats[:self.MAX_STORED_VIDEOS_PER_CHANNEL]
            self._enforce_channel_video_storage_limit(channel_id)

            if not all_video_stats:
                logger.warning(f"No valid video stats collected within lookback period for channel {channel_id}")
                # Return default zero stats
                return {
                    'videos_count_last_month': 0, 'avg_views_last_month': 0, 'max_views': 0,
                    'median_views': 0, 'p90_views': 0, 'p30_views': 0,
                    'median_comments': 0, 'comments_views_ratio': 0
                }

            logger.info(f"Calculating statistics from {len(all_video_stats)} videos for channel {channel_id}")

            try:
                # Filter out potential None values if processing failed for some videos
                view_counts = [v['views'] for v in all_video_stats if v and v.get('views') is not None]
                comment_counts = [v['comments'] for v in all_video_stats if v and v.get('comments') is not None]

                # Handle cases with no valid data points
                if not view_counts: view_counts = [0]
                if not comment_counts: comment_counts = [0]

                # Calculate statistics safely
                videos_count = len(all_video_stats) # Count based on successfully processed items
                avg_views = int(np.mean(view_counts))
                max_views = int(np.max(view_counts))
                median_views = int(np.median(view_counts))
                p90_views = int(np.percentile(view_counts, 90))
                p30_views = int(np.percentile(view_counts, 30))
                median_comments = int(np.median(comment_counts))
                # Avoid division by zero for ratio
                comments_views_ratio = round((median_comments * 1000 / median_views), 2) if median_views > 0 else 0.0

                logger.info(f"Calculated stats for channel {channel_id}: "
                          f"videos={videos_count}, avg_views={avg_views}, median_views={median_views}, "
                          f"max_views={max_views}, comments_ratio={comments_views_ratio}")

                return {
                    'videos_count_last_month': videos_count,
                    'avg_views_last_month': avg_views,
                    'max_views': max_views,
                    'median_views': median_views,
                    'p90_views': p90_views,
                    'p30_views': p30_views,
                    'median_comments': median_comments,
                    'comments_views_ratio': comments_views_ratio
                }

            except Exception as calc_error:
                logger.error(f"Error calculating final statistics for channel {channel_id}: {calc_error}", exc_info=True)
                # Return default zero stats on calculation error
                return {
                    'videos_count_last_month': 0, 'avg_views_last_month': 0, 'max_views': 0,
                    'median_views': 0, 'p90_views': 0, 'p30_views': 0,
                    'median_comments': 0, 'comments_views_ratio': 0
                }

        except Exception as e:
            logger.error(f"Overall error calculating video stats for channel {channel_id}: {str(e)}", exc_info=True)
            # Return default zero stats on major error
            return {
                'videos_count_last_month': 0, 'avg_views_last_month': 0, 'max_views': 0,
                'median_views': 0, 'p90_views': 0, 'p30_views': 0,
                'median_comments': 0, 'comments_views_ratio': 0
            }


    def search_channels(self, keyword, region=None, max_results=50, days_before=90, batch_id=None, language=None, company=None):
        """Search for channels based on video keywords, applying eligibility and relevance checks."""
        try:
            self._sync_key_context(language=language, company=company)
            logger.info(f"Starting channel search for keyword='{keyword}', region={region}, lang={language}, days={days_before}, max={max_results}")
            if batch_id:
                SearchLog.create_search_log(batch_id, f"Search started: keyword='{keyword}', region={region}, days={days_before}")

            published_after_dt = timezone.now() - timedelta(days=int(days_before))
            published_after_str = published_after_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

            results_per_page = min(max_results, 50) # API max is 50
            total_results_to_fetch = max_results
            items = []
            next_page_token = None
            pages_fetched = 0

            # Fetch video search results page by page
            while len(items) < total_results_to_fetch and pages_fetched < self.MAX_PAGES * 2: # Limit total pages
                current_page_size = min(results_per_page, total_results_to_fetch - len(items))
                if current_page_size <= 0: break

                search_params = {
                    'q': keyword,
                    'type': 'video', # Search for videos first
                    'part': 'snippet',
                    'maxResults': current_page_size,
                    'publishedAfter': published_after_str
                }
                
                if region: search_params['regionCode'] = region
                if language: search_params['relevanceLanguage'] = language
                if next_page_token: search_params['pageToken'] = next_page_token

                logger.debug(f"Fetching video search page {pages_fetched + 1} with params: {search_params}")
                search_response = self._api_call_with_retry(
                    lambda: self.client.search().list(**search_params).execute(),
                    "searching YouTube videos"
                )

                page_items = search_response.get('items', [])
                items.extend(page_items)
                logger.debug(f"Fetched {len(page_items)} items. Total items now: {len(items)}")

                pages_fetched += 1
                next_page_token = search_response.get('nextPageToken')
                if not next_page_token:
                    logger.debug("No more pages in video search results.")
                    break # Exit if no more pages

            if not items:
                logger.warning(f"No videos found for keyword '{keyword}' with given criteria.")
                return {"channels": [], "totalResults": 0, "published_after": published_after_str}

            # --- Process fetched videos to get unique channel IDs ---
            channel_data_map = {} # Store snippet data per channel ID
            for item in items:
                snippet = item.get('snippet', {})
                channel_id = snippet.get('channelId')
                video_id = item.get('id', {}).get('videoId')
                if channel_id and video_id:
                    # Store the first encountered video's data for each channel
                    if channel_id not in channel_data_map:
                         channel_data_map[channel_id] = {
                             'channelTitle': snippet.get('channelTitle', ''),
                             'video_id': video_id,
                             'video_title': snippet.get('title', ''),
                             'video_description': snippet.get('description', ''),
                             'published_at': snippet.get('publishedAt')
                         }

            unique_channel_ids = set(channel_data_map.keys())
            logger.info(f"Found {len(unique_channel_ids)} unique channels from {len(items)} videos.")
            if batch_id:
                 SearchLog.create_search_log(batch_id, f"Found {len(unique_channel_ids)} unique channels from video search.")

            # --- Filter out channels already in current company scope ---
            existing_channels_queryset = SearchResult.objects.filter(channel_id__in=unique_channel_ids)
            if company is not None:
                if company.slug == CLIPWISE_COMPANY_SLUG:
                    existing_channels_queryset = existing_channels_queryset.filter(
                        Q(company=company) | Q(company__isnull=True)
                    )
                else:
                    existing_channels_queryset = existing_channels_queryset.filter(company=company)
            else:
                existing_channels_queryset = existing_channels_queryset.filter(company__isnull=True)

            existing_channel_ids = set(existing_channels_queryset.values_list('channel_id', flat=True))
            new_channel_ids = unique_channel_ids - existing_channel_ids
            logger.info(
                f"{len(existing_channel_ids)} channels already exist in current scope. "
                f"Processing {len(new_channel_ids)} new channels."
            )
            if batch_id:
                 SearchLog.create_search_log(batch_id, f"Processing {len(new_channel_ids)} new channels (duplicates removed).")


            # --- Process New Channels ---
            processed_channels_output = []
            settings_obj = Settings.get_current(platform='youtube') # Get settings once

            for i, channel_id in enumerate(new_channel_ids):
                
                logger.info(f"Processing new channel {i+1}/{len(new_channel_ids)}: {channel_id}")
                if batch_id:
                    SearchLog.create_channel_log(batch_id, channel_id, f"Processing channel {i+1}/{len(new_channel_ids)}")

                try:
                    # 1. Get Full Channel Details (includes basic info, stats, eligibility)
                    channel_details = self.get_channel_details(channel_id, include_eligibility=True)

                    if not channel_details:
                        logger.warning(f"Could not fetch details for channel {channel_id}. Skipping.")
                        if batch_id: SearchLog.create_channel_log(batch_id, channel_id, "Failed to fetch details. Skipping.")
                        continue

                    # Combine initial video data with full channel details
                    initial_data = channel_data_map[channel_id]
                    full_channel_data = {**initial_data, **channel_details}

                    subscriber_count = int(full_channel_data.get('subscriber_count') or 0)
                    if subscriber_count < self.MIN_CHANNEL_SUBSCRIBERS:
                        logger.info(
                            f"Skipping channel {channel_id}: subscriber_count={subscriber_count} "
                            f"(minimum required {self.MIN_CHANNEL_SUBSCRIBERS})"
                        )
                        if batch_id:
                            SearchLog.create_channel_log(
                                batch_id,
                                channel_id,
                                (
                                    f"Skipped channel due to subscribers below threshold: "
                                    f"{subscriber_count} < {self.MIN_CHANNEL_SUBSCRIBERS}"
                                ),
                        )
                        continue

                    if not full_channel_data.get('is_eligible'):
                        logger.info(
                            "Skipping channel %s because it is ineligible: %s",
                            channel_id,
                            full_channel_data.get('ineligible_reason') or 'No eligibility reason provided',
                        )
                        if batch_id:
                            SearchLog.create_channel_log(
                                batch_id,
                                channel_id,
                                (
                                    "Skipped channel due to ineligibility: "
                                    f"{full_channel_data.get('ineligible_reason') or 'No eligibility reason provided'}"
                                ),
                            )
                        continue

                    # 2. Generate About (only for eligible channels)
                    logger.debug(f"Channel {channel_id} is eligible. Generating about information...")
                    recent_videos = self.xai_service.get_channel_video_titles(channel_id)
                    about_service = AboutService()
                    about_result = about_service.generate_about_and_tags(
                        channel_name=full_channel_data.get('channel_name', ''),
                        channel_description=full_channel_data.get('channel_description', ''),
                        latest_videos=recent_videos
                    )

                    full_channel_data['about'] = about_result.get('about', '')
                    about_tags_str = about_result.get('about_tags', '')
                    if about_tags_str:
                        about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                        full_channel_data['tags'] = about_tags_list
                    else:
                        full_channel_data['tags'] = []

                    full_channel_data['relevant_category'] = about_result.get('category', '')

                    detected_language = about_result.get('language', '')
                    if detected_language:
                        full_channel_data['channel_language'] = detected_language
                        logger.info(f"Updated channel language to '{detected_language}' for channel {channel_id}")

                    logger.debug(f"Generated about for {channel_id}: About='{full_channel_data['about']}', Tags={full_channel_data['tags']}, Category='{full_channel_data['relevant_category']}', Language='{full_channel_data['channel_language']}'")

                    # 3. Save to Database
                    logger.debug(f"Saving channel {channel_id} to database.")
                    search_result_obj = SearchResult.create_from_channel_data(
                        channel_data=full_channel_data,
                        keyword=keyword,
                        region=region,
                        published_after=published_after_str, # Use the string format consistent with API
                        batch_id=batch_id,
                        company=company,
                    )
                    processed_channels_output.append(full_channel_data) # Append data for return
                    if batch_id: SearchLog.create_channel_log(batch_id, channel_id, f"Successfully processed and saved.")

                except Exception as channel_error:
                    logger.error(f"Error processing channel {channel_id}: {channel_error}", exc_info=True)
                    if batch_id: SearchLog.create_channel_log(batch_id, channel_id, f"Error processing: {channel_error}")
                    continue # Skip to next channel on error

            logger.info(f"Search completed for keyword '{keyword}'. Processed {len(processed_channels_output)} new channels.")
            if batch_id: SearchLog.create_search_log(batch_id, f"Search completed. Processed {len(processed_channels_output)} new channels.")

            return {
                "channels": processed_channels_output,
                "totalResults": len(processed_channels_output), # Return count of *newly processed* channels
                "published_after": published_after_str
                # Note: nextPageToken/prevPageToken are not relevant here as we process all results internally
            }

        except Exception as e:
            # Catch errors during the overall search process
            error_msg = f"Error during YouTube channel search for '{keyword}': {str(e)}"
            logger.error(error_msg, exc_info=True)
            if batch_id:
                SearchLog.create_search_log(batch_id, f"Search failed: {str(e)}")
            # Re-raise the exception to be handled by the caller (e.g., Celery task)
            raise


    def get_channel_details(self, channel_id, include_eligibility=False):
        """
        Fetch comprehensive channel details including stats and optionally eligibility.
        Combines basic channel info, video statistics (if eligible), and eligibility checks.

        Args:
            channel_id (str): The YouTube channel ID.
            include_eligibility (bool): If True, perform full eligibility check and include
                                        'is_eligible' and 'ineligible_reason' in the result.

        Returns:
            dict: A dictionary containing channel details. Returns an empty dict if
                  the channel is not found or an error occurs.
                  Includes keys like 'channel_id', 'channel_name', 'subscriber_count',
                  'videos_count_last_month', 'median_views', 'uploads_playlist_id' (if found),
                  and eligibility fields if requested.
        """
        try:
            logger.debug(f"Fetching details for channel {channel_id}")

            # --- 1. Get Basic Channel Info ---
            response = self._api_call_with_retry(
                lambda: self.client.channels().list(
                    part='snippet,statistics,contentDetails', # Need contentDetails for uploads playlist ID
                    id=channel_id
                ).execute(),
                f"fetching basic channel details for {channel_id}"
            )

            if not response or 'items' not in response:
                logger.warning(f"No basic details found for channel {channel_id}")
                return {} # Return empty if channel not found or error

            channel_data = response['items'][0]
            snippet = channel_data.get('snippet', {})
            stats = channel_data.get('statistics', {})
            content_details = channel_data.get('contentDetails', {})

            # Extract basic info
            custom_url_handle = snippet.get('customUrl') # This is the @handle
            channel_link = f"https://www.youtube.com/{custom_url_handle}" if custom_url_handle else f"https://youtube.com/channel/{channel_id}"

            basic_details = {
                'channel_id': channel_id, # Ensure ID is included
                'channel_name': snippet.get('title', ''),
                'channel_description': snippet.get('description', ''),
                'channel_country': snippet.get('country'),
                'channel_language': snippet.get('defaultLanguage'),
                'channel_custom_url': channel_link, # Use constructed link
                'subscriber_count': int(stats.get('subscriberCount', 0)),
                # Initialize video stats - will be overwritten if calculated
                'videos_count_last_month': 0,
                'avg_views_last_month': 0,
                'max_views': 0,
                'median_views': 0,
                'p90_views': 0,
                'p30_views': 0,
                'median_comments': 0,
                'comments_views_ratio': 0.0,
                'uploads_playlist_id': None # Initialize playlist ID
            }

            # --- 2. Early Eligibility Check ---
            settings_obj = Settings.get_current(platform='youtube')
            if not settings_obj:
                logger.error("Could not retrieve settings. Cannot perform eligibility checks.")
                # Decide how to handle this - maybe return basic details only?
                # For now, let's assume eligibility checks are skipped if settings fail.
                early_eligible = True # Default to allow video stats fetch if settings missing
                early_reason = "Settings unavailable"
            else:
                early_eligible, early_reason = check_early_eligibility(channel_data, settings_obj)

            result_details = basic_details.copy() # Start with basic info

            # --- 3. Get Video Stats (if early eligible) ---
            uploads_playlist_id = content_details.get('relatedPlaylists', {}).get('uploads')
            result_details['uploads_playlist_id'] = uploads_playlist_id # Store playlist ID regardless

            if early_eligible:
                if uploads_playlist_id:
                    logger.debug(f"Channel {channel_id} passed early checks. Fetching video stats...")
                    video_stats = self._get_channel_video_stats(channel_id, uploads_playlist_id)
                    # Note: uploads_playlist_id is already in result_details
                    result_details.update(video_stats) # Add video stats to results
                else:
                    logger.warning(f"Could not find uploads playlist ID for channel {channel_id}. Cannot calculate video stats.")
            else:
                logger.info(f"Skipping video stats for channel {channel_id} due to early eligibility failure: {early_reason}")

            # --- 4. Full Eligibility Check (if requested) ---
            if include_eligibility:
                if not settings_obj:
                    # If settings were unavailable, mark eligibility as unknown or default
                    result_details['is_eligible'] = None # Or False, depending on desired behavior
                    result_details['ineligible_reason'] = "Settings unavailable"
                elif not early_eligible:
                    # If failed early, use that result
                    result_details['is_eligible'] = False
                    result_details['ineligible_reason'] = early_reason
                else:
                    # If passed early (and settings available), perform full check using potentially updated stats
                    full_eligible, full_reason = check_full_eligibility(result_details, settings_obj)
                    result_details['is_eligible'] = full_eligible
                    result_details['ineligible_reason'] = full_reason

            return result_details

        except Exception as e:
            logger.error(f"Error fetching full channel details for {channel_id}: {str(e)}", exc_info=True)
            return {} # Return empty dict on error

    @staticmethod
    def get_supported_languages():
        """
        Returns a list of supported language codes and names.
        """
        languages = [
            ('en', 'English'),
            ('es', 'Spanish'),
            ('fr', 'French'),
            ('de', 'German'),
            ('it', 'Italian'),
            ('pt', 'Portuguese'),
            ('ru', 'Russian'),
            ('ja', 'Japanese'),
            ('ko', 'Korean'),
            ('zh', 'Chinese'),
            ('ar', 'Arabic'),
            ('hi', 'Hindi'),
            ('ta', 'Tamil'),
            ('te', 'Telugu'),
            ('ml', 'Malayalam'),
            ('kn', 'Kannada'),
        ]
        return languages
    
    @staticmethod
    def get_regions_for_language(language_code):
        """
        Returns a list of available regions for a specific language.
        """
        # Map of language to regions
        language_regions = {
            'en': [
                {'code': 'US', 'name': 'United States'},
                {'code': 'GB', 'name': 'United Kingdom'},
                {'code': 'CA', 'name': 'Canada'},
                {'code': 'AU', 'name': 'Australia'},
                {'code': 'IN', 'name': 'India'},
            ],
            'es': [
                {'code': 'ES', 'name': 'Spain'},
                {'code': 'MX', 'name': 'Mexico'},
                {'code': 'AR', 'name': 'Argentina'},
                {'code': 'CO', 'name': 'Colombia'},
                {'code': 'CL', 'name': 'Chile'},
            ],
            'fr': [
                {'code': 'FR', 'name': 'France'},
                {'code': 'CA', 'name': 'Canada'},
                {'code': 'BE', 'name': 'Belgium'},
                {'code': 'CH', 'name': 'Switzerland'},
            ],
            'de': [
                {'code': 'DE', 'name': 'Germany'},
                {'code': 'AT', 'name': 'Austria'},
                {'code': 'CH', 'name': 'Switzerland'},
            ],
            'it': [
                {'code': 'IT', 'name': 'Italy'},
                {'code': 'CH', 'name': 'Switzerland'},
            ],
            'pt': [
                {'code': 'PT', 'name': 'Portugal'},
                {'code': 'BR', 'name': 'Brazil'},
            ],
            'ru': [
                {'code': 'RU', 'name': 'Russia'},
            ],
            'ja': [
                {'code': 'JP', 'name': 'Japan'},
            ],
            'ko': [
                {'code': 'KR', 'name': 'South Korea'},
            ],
            'zh': [
                {'code': 'CN', 'name': 'China'},
                {'code': 'TW', 'name': 'Taiwan'},
                {'code': 'HK', 'name': 'Hong Kong'},
                {'code': 'SG', 'name': 'Singapore'},
            ],
            'ar': [
                {'code': 'SA', 'name': 'Saudi Arabia'},
                {'code': 'AE', 'name': 'United Arab Emirates'},
                {'code': 'EG', 'name': 'Egypt'},
            ],
            'hi': [
                {'code': 'IN', 'name': 'India'},
            ],
            'ta': [
                {'code': 'IN', 'name': 'India'},
            ],
            'te': [
                {'code': 'IN', 'name': 'India'},
            ],
            'ml': [
                {'code': 'IN', 'name': 'India'},
            ],
            'kn': [
                {'code': 'IN', 'name': 'India'},
            ],
        }
        
        # Return regions for the specified language or an empty list if not found
        return language_regions.get(language_code, [])

    @staticmethod
    def get_all_regions():
        """
        Returns a list of all available regions across all languages.
        """
        return [
            {'code': 'US', 'name': 'United States'},
            {'code': 'GB', 'name': 'United Kingdom'},
            {'code': 'CA', 'name': 'Canada'},
            {'code': 'AU', 'name': 'Australia'},
            {'code': 'BR', 'name': 'Brazil'},
            {'code': 'MX', 'name': 'Mexico'},
            {'code': 'ES', 'name': 'Spain'},
            {'code': 'AR', 'name': 'Argentina'},
            {'code': 'CL', 'name': 'Chile'},
            {'code': 'CO', 'name': 'Colombia'},
            {'code': 'PE', 'name': 'Peru'},
            {'code': 'EC', 'name': 'Ecuador'},
            {'code': 'VE', 'name': 'Venezuela'},
            {'code': 'FR', 'name': 'France'},
            {'code': 'BE', 'name': 'Belgium'},
            {'code': 'CH', 'name': 'Switzerland'},
            {'code': 'DE', 'name': 'Germany'},
            {'code': 'AT', 'name': 'Austria'},
            {'code': 'PT', 'name': 'Portugal'},
            {'code': 'AO', 'name': 'Angola'},
            {'code': 'MZ', 'name': 'Mozambique'},
            {'code': 'IT', 'name': 'Italy'},
            {'code': 'RU', 'name': 'Russia'},
            {'code': 'SA', 'name': 'Saudi Arabia'},
            {'code': 'AE', 'name': 'United Arab Emirates'},
            {'code': 'EG', 'name': 'Egypt'},
            {'code': 'IN', 'name': 'India'},
            {'code': 'JP', 'name': 'Japan'},
            {'code': 'KR', 'name': 'South Korea'},
            {'code': 'TW', 'name': 'Taiwan'},
            {'code': 'HK', 'name': 'Hong Kong'},
            {'code': 'SG', 'name': 'Singapore'},
        ]
