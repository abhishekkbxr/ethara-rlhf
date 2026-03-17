import os
import logging
import statistics
import numpy as np
import traceback
import time
import gc
from datetime import datetime, timedelta, date
import datetime as dt
from django.conf import settings
from django.utils import timezone
from django.db.models import Q
from apify_client import ApifyClient
from typing import List, Dict, Any, Optional, Union

from core.company_context import CLIPWISE_COMPANY_SLUG
from core.models import Video, SearchLog, SearchResult, Settings
from core.services.xai_service import XAIService
from core.services.about_service import AboutService
from core.utils.email_extractor import extract_emails
from core.utils.channel_evaluator import check_early_eligibility, check_full_eligibility

logger = logging.getLogger(__name__)


class TikTokService:
    """Service for interacting with TikTok data via Apify."""

    def __init__(self, user=None, language=None):
        self.user = user
        self.language = language
        self.client = None
        self.MAX_RESULTS = 200
        self.MAX_VIDEOS_PER_USER = 100
        self.MAX_PAGES = 2
        self.VIDEO_BATCH_SIZE = 20
        self.MIN_CHANNEL_SUBSCRIBERS = 1000
        self.xai_service = XAIService()
        
        # Initialize Apify client
        self.client = self._create_client()

    def _create_client(self):
        """Create and return an Apify client."""
        try:
            apify_token = os.environ.get("APIFY_TOKEN") or getattr(settings, 'APIFY_TOKEN', None)
            if not apify_token:
                raise ValueError("APIFY_TOKEN environment variable not set")
            
            logger.info("Creating Apify client for TikTok scraping")
            apify_client = ApifyClient(apify_token)
            return apify_client

        except Exception as e:
            error_msg = f"Failed to create Apify client: {str(e)}"
            logger.error(f"{error_msg}\nStack trace:\n{traceback.format_exc()}")
            raise Exception(error_msg)

    def _save_video_details(self, video_data, channel_id, playlist_id=None):
        """Save TikTok video details to database."""
        try:
            video_id = video_data.get('video_id')
            if not video_id:
                return None

            # Create or update video
            try:
                video = Video.objects.get(video_id=video_id)
            except Video.DoesNotExist:
                video = Video(video_id=video_id)

            # Basic info
            video.channel_id = channel_id
            video.playlist_id = playlist_id or f"tiktok_{channel_id}"
            video.platform = 'tiktok'  # Set platform for TikTok videos

            # Title (TikTok description becomes title)
            video.title = (video_data.get('description', ''))[:255]

            # Published date
            create_time = video_data.get('create_time')
            if create_time:
                try:
                    if isinstance(create_time, str):
                        # Parse ISO format datetime
                        naive_dt = datetime.fromisoformat(create_time.replace('Z', '+00:00'))
                        if timezone.is_naive(naive_dt):
                            video.published_at = timezone.make_aware(naive_dt, dt.timezone.utc)
                        else:
                            video.published_at = naive_dt
                    else:
                        video.published_at = timezone.now()
                except ValueError as e:
                    logger.warning(f"Invalid date format for TikTok video {video_id}: {create_time} - {str(e)}")
                    video.published_at = timezone.now()
            else:
                video.published_at = timezone.now()

            # Statistics
            video.views = int(video_data.get('views', 0))
            video.likes = int(video_data.get('likes', 0))
            video.comments = int(video_data.get('comments', 0))

            # Store additional TikTok metadata
            video.meta = {
                'description': video_data.get('description'),
                'hashtags': video_data.get('hashtags', []),
                'shares': video_data.get('shares', 0),
                'music_name': video_data.get('music_name'),
                'music_author': video_data.get('music_author'),
                'video_url': video_data.get('video_url'),
            }

            # Duration
            video.duration_seconds = int(video_data.get('duration', 0))
            
            video.save()
            logger.debug(f"Saved TikTok video {video_id} with duration {video.duration_seconds}s to database")
            return video

        except Exception as e:
            logger.error(f"Error saving TikTok video {video_id}: {str(e)}", exc_info=True)
            return None

    def _process_video_batch(self, videos, channel_id, playlist_id):
        """Process a batch of TikTok videos and return their details."""
        if not videos:
            return []
        
        try:
            processed_stats = []
            for video_data in videos:
                try:
                    video = self._save_video_details(video_data, channel_id, playlist_id)
                    # Filter out very short videos (typically under 10 seconds)
                    if video and video.duration_seconds >= 10:
                        processed_stats.append({
                            'views': video.views,
                            'comments': video.comments
                        })
                except Exception as e:
                    logger.error(f"Error processing single TikTok video {video_data.get('video_id')} in batch: {str(e)}")
                    continue

            return processed_stats

        except Exception as e:
            logger.error(f"Error processing TikTok video batch for channel {channel_id}: {str(e)}", exc_info=True)
            return []

    def _get_channel_video_stats(self, user_data):
        """Calculate video statistics for a TikTok user."""
        try:
            channel_id = user_data.get('username')
            logger.info(f"Calculating video stats for TikTok user: {channel_id}")

            settings_obj = Settings.get_current(platform='tiktok')
            months_lookback = settings_obj.stats_months_lookback if settings_obj else 4
            cutoff_date = timezone.now() - timedelta(days=30 * months_lookback)
            logger.info(f"Using lookback period: {months_lookback} months (cutoff: {cutoff_date.date()})")

            videos = user_data.get('videos', [])
            if not videos:
                logger.warning(f"No videos found for TikTok user {channel_id}")
                return self._get_default_stats()

            # Filter videos by date
            recent_videos = []
            for video in videos:
                create_time = video.get('create_time')
                if create_time:
                    try:
                        if isinstance(create_time, str):
                            video_date = datetime.fromisoformat(create_time.replace('Z', '+00:00'))
                            if timezone.is_naive(video_date):
                                video_date = timezone.make_aware(video_date, dt.timezone.utc)
                        else:
                            video_date = timezone.now()
                        
                        if video_date >= cutoff_date:
                            recent_videos.append(video)
                    except ValueError:
                        logger.warning(f"Invalid date format for TikTok video: {create_time}")
                        continue

            if not recent_videos:
                logger.warning(f"No recent videos found within lookback period for TikTok user {channel_id}")
                return self._get_default_stats()

            # Limit videos to prevent processing too many
            recent_videos = recent_videos[:self.MAX_VIDEOS_PER_USER]

            # Process videos and calculate stats
            all_video_stats = self._process_video_batch(recent_videos, channel_id, f"tiktok_{channel_id}")

            if not all_video_stats:
                logger.warning(f"No valid video stats collected for TikTok user {channel_id}")
                return self._get_default_stats()

            logger.info(f"Calculating statistics from {len(all_video_stats)} TikTok videos for user {channel_id}")

            # Calculate statistics
            view_counts = [v['views'] for v in all_video_stats if v and v.get('views') is not None]
            comment_counts = [v['comments'] for v in all_video_stats if v and v.get('comments') is not None]

            if not view_counts:
                view_counts = [0]
            if not comment_counts:
                comment_counts = [0]

            videos_count = len(all_video_stats)
            avg_views = int(np.mean(view_counts))
            max_views = int(np.max(view_counts))
            median_views = int(np.median(view_counts))
            p90_views = int(np.percentile(view_counts, 90))
            p30_views = int(np.percentile(view_counts, 30))
            median_comments = int(np.median(comment_counts))
            comments_views_ratio = round((median_comments * 1000 / median_views), 2) if median_views > 0 else 0.0

            logger.info(f"Calculated stats for TikTok user {channel_id}: "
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

        except Exception as e:
            logger.error(f"Error calculating video stats for TikTok user {channel_id}: {str(e)}", exc_info=True)
            return self._get_default_stats()

    def _get_default_stats(self):
        """Return default zero stats."""
        return {
            'videos_count_last_month': 0,
            'avg_views_last_month': 0,
            'max_views': 0,
            'median_views': 0,
            'p90_views': 0,
            'p30_views': 0,
            'median_comments': 0,
            'comments_views_ratio': 0
        }

    def _extract_tiktok_user_data(self, search_keywords, user_limit, region=None, days_before=90):
        """Extract unique TikTok user data from video search results."""
        try:
            logger.info(f"🔍 Searching TikTok user data for: {search_keywords}, region: {region}, days: {days_before}")

            # Use the parameters from UI instead of hardcoded values
            print(region, "region")
            search_input = {
                "searchQueries": search_keywords,
                "resultsPerPage": user_limit,
            }
            
            # Add proxy configuration only if region is provided
            if region:
                search_input["proxyCountryCode"] = region
            
            logger.info("🎬 Searching for TikTok videos with hashtags...")
            search_run = self.client.actor("clockworks/tiktok-scraper").call(run_input=search_input)
            video_data = list(self.client.dataset(search_run["defaultDatasetId"]).iterate_items())
        
            if not video_data:
                logger.warning("❗ No videos found")
                return []

            # Extract unique users with their data and videos
            users_data = {}
            
            for video in video_data:
                author_meta = video.get("authorMeta", {})
                author_name = author_meta.get("name")
                
                if not author_name:
                    continue
                    
                # Initialize user data if not seen before
                if author_name not in users_data:
                    users_data[author_name] = {
                        "username": author_name,
                        "display_name": author_meta.get("nickName", ""),
                        "user_url": f"https://www.tiktok.com/@{author_name}",
                        "followers": author_meta.get("fans", 0),
                        "following": author_meta.get("following", 0),
                        "hearts": author_meta.get("heart", 0),
                        "videos_count": author_meta.get("video", 0),
                        "bio": author_meta.get("signature", ""),
                        "verified": author_meta.get("verified", False),
                        "videos": []
                    }
                
                # Add video data to the user
                users_data[author_name]["videos"].append({
                    "video_url": video.get("webVideoUrl"),
                    "video_id": video.get("id"),
                    "description": video.get("text", ""),
                    "create_time": video.get("createTimeISO"),
                    "duration": video.get("videoMeta", {}).get("duration", 0),
                    "views": video.get("playCount", 0),
                    "likes": video.get("diggCount", 0),
                    "shares": video.get("shareCount", 0),
                    "comments": video.get("commentCount", 0),
                    "music_name": video.get("musicMeta", {}).get("musicName", ""),
                    "music_author": video.get("musicMeta", {}).get("musicAuthor", ""),
                    "hashtags": [tag.get("name", "") for tag in video.get("hashtags", [])]
                })

            # Convert to list and limit results
            user_data_list = list(users_data.values())[:user_limit]

            if not user_data_list:
                logger.warning("❗ No users found in video data")
                return []

            logger.info(f"👤 Found {len(user_data_list)} unique users with profile data")
            return user_data_list

        except Exception as e:
            logger.error(f"❌ Error extracting TikTok user data: {e}")
            raise

    def _get_user_videos(self, username, region=None, days_before=90):
        """Get detailed profile data and videos for a single TikTok user and save videos to DB."""
        try:
            logger.info(f"📊 Getting profile videos for eligible user: {username}")
            
            # Calculate date filtering
            if days_before:
                oldest_post_date = f"{days_before} days"
            else:
                oldest_post_date = "30 days"
            
            # Get detailed profile data using the profile scraper for single user
            profile_input = {
                "profiles": [username],
                "proxyConfig": {"useApifyProxy": True},
                "resultsPerPage": 50,
                "oldestPostDateUnified": oldest_post_date
            }
            
            # Add region to profile scraper if specified
            if region:
                profile_input["proxyConfig"]["countryCode"] = region
            
            profile_run = self.client.actor("clockworks/tiktok-profile-scraper").call(run_input=profile_input)
            profile_videos = list(self.client.dataset(profile_run["defaultDatasetId"]).iterate_items())

            if not profile_videos:
                logger.warning(f"No profile videos found for user {username}")
                return []

            # Save videos to database
            saved_videos = []
            for video in profile_videos:
                author_meta = video.get("authorMeta", {})
                author_name = author_meta.get("name", "")
                
                if author_name == username:
                    # Prepare video data
                    video_data = {
                        "video_url": video.get("webVideoUrl"),
                        "video_id": video.get("id"),
                        "description": video.get("text", ""),
                        "create_time": video.get("createTimeISO"),
                        "duration": video.get("videoMeta", {}).get("duration", 0),
                        "views": video.get("playCount", 0),
                        "likes": video.get("diggCount", 0),
                        "shares": video.get("shareCount", 0),
                        "comments": video.get("commentCount", 0),
                        "music_name": video.get("musicMeta", {}).get("musicName", ""),
                        "music_author": video.get("musicMeta", {}).get("musicAuthor", ""),
                        "hashtags": [tag.get("name", "") for tag in video.get("hashtags", [])]
                    }
                    
                    # Save video to database
                    saved_video = self._save_video_details(video_data, username, f"tiktok_{username}")
                    if saved_video:
                        saved_videos.append(video_data)

            logger.info(f"💾 Saved {len(saved_videos)} videos to database for eligible user {username}")
            return saved_videos

        except Exception as e:
            logger.error(f"❌ Error getting profile videos for user {username}: {e}")
            return []

    def search_channels(self, keyword, region=None, max_results=None, days_before=90, batch_id=None, language=None, company=None):
        """Search for TikTok creators based on keywords, applying eligibility and relevance checks."""
        try:
            if max_results is None:
                max_results = self.MAX_RESULTS
            logger.info(f"Starting TikTok creator search for keyword='{keyword}', region={region}, lang={language}, days={days_before}, max={max_results}")
            if batch_id:
                SearchLog.create_search_log(batch_id, f"TikTok search started: keyword='{keyword}', region={region}, days={days_before}")

            published_after_str = (timezone.now() - timedelta(days=int(days_before))).strftime("%Y-%m-%dT%H:%M:%SZ")

            # Extract unique user data using the modified method
            try:
                user_data_list = self._extract_tiktok_user_data(
                    [keyword], 
                    max_results, 
                    region=region,  
                    days_before=days_before 
                )
            except Exception as e:
                logger.error(f"Error extracting TikTok user data: {str(e)}")
                if batch_id:
                    SearchLog.create_search_log(batch_id, f"TikTok user data extraction failed: {str(e)}")
                return {"channels": [], "totalResults": 0, "published_after": published_after_str}

            if not user_data_list:
                logger.warning(f"No TikTok users found for keyword '{keyword}'")
                return {"channels": [], "totalResults": 0, "published_after": published_after_str}

            logger.info(f"Found {len(user_data_list)} unique TikTok users from search.")
            if batch_id:
                SearchLog.create_search_log(batch_id, f"Found {len(user_data_list)} unique TikTok users from search.")

            # Filter out users already in DB
            usernames = [user_data['username'] for user_data in user_data_list]
            existing_channels_queryset = SearchResult.objects.filter(channel_id__in=usernames)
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

            new_user_data_list = [user_data for user_data in user_data_list if user_data['username'] not in existing_channel_ids]
            
            logger.info(
                f"{len(existing_channel_ids)} users already exist in current scope. "
                f"Processing {len(new_user_data_list)} new users."
            )
            if batch_id:
                SearchLog.create_search_log(batch_id, f"Processing {len(new_user_data_list)} new users (duplicates removed).")

            # Process each new user individually
            processed_channels_output = []
            
            for i, user_data in enumerate(new_user_data_list):
                username = user_data['username']
                logger.info(f"Processing new TikTok user {i+1}/{len(new_user_data_list)}: {username}")
                if batch_id:
                    SearchLog.create_channel_log(batch_id, username, f"Processing TikTok user {i+1}/{len(new_user_data_list)}")

                try:
                    # Get full channel details (includes basic info, stats, eligibility)
                    channel_details = self.get_channel_details(user_data, include_eligibility=True, region=region, days_before=days_before)
                    print(channel_details, "channel_details")
                    if not channel_details:
                        logger.warning(f"Could not process details for TikTok user {username}. Skipping.")
                        if batch_id:
                            SearchLog.create_channel_log(batch_id, username, "Failed to process details. Skipping.")
                        continue

                    subscriber_count = int(channel_details.get('subscriber_count') or 0)
                    if subscriber_count < self.MIN_CHANNEL_SUBSCRIBERS:
                        logger.info(
                            f"Skipping TikTok user {username}: subscriber_count={subscriber_count} "
                            f"(minimum required {self.MIN_CHANNEL_SUBSCRIBERS})"
                        )
                        if batch_id:
                            SearchLog.create_channel_log(
                                batch_id,
                                username,
                                (
                                    f"Skipped user due to subscribers below threshold: "
                                    f"{subscriber_count} < {self.MIN_CHANNEL_SUBSCRIBERS}"
                                ),
                            )
                        continue

                    # Generate About (only if eligible)
                    if channel_details.get('is_eligible'):
                        logger.debug(f"TikTok user {username} is eligible. Getting profile videos and saving to DB...")
                        # Get recent video titles for about generation
                        recent_videos = [
                            video.get('description', '')[:100] + '...' if len(video.get('description', '')) > 100 
                            else video.get('description', '')
                            for video in user_data.get('videos', [])[:10]
                        ]
                        # Initialize AboutService and generate about and tags
                        about_service = AboutService()
                        about_result = about_service.generate_about_and_tags(
                            channel_name=channel_details.get('channel_name', ''),
                            channel_description=channel_details.get('channel_description', ''),
                            latest_videos=recent_videos
                        )
                        # Add about and tags to channel data
                        channel_details['about'] = about_result.get('about', '')
                        about_tags_str = about_result.get('about_tags', '')
                        if about_tags_str:
                            about_tags_list = [tag.strip() for tag in about_tags_str.split(',') if tag.strip()]
                            channel_details['tags'] = about_tags_list
                        else:
                            channel_details['tags'] = []
                        channel_details['relevant_category'] = about_result.get('category', '')
                        # Add language from AboutService result - update channel_language if detected
                        detected_language = about_result.get('language', '')
                        if detected_language:
                            channel_details['channel_language'] = detected_language
                            logger.info(f"Updated channel language to '{detected_language}' for TikTok user {username}")
                        logger.debug(f"Generated about for TikTok user {username}: About='{channel_details['about']}', Tags={channel_details['tags']}, Category='{channel_details['relevant_category']}', Language='{channel_details.get('channel_language', 'N/A')}'")
                    else:
                        logger.debug(f"TikTok user {username} is not eligible ({channel_details.get('ineligible_reason')}). Skipping about generation.")
                        channel_details.update({
                            'about': '',
                            'tags': [],
                            'relevant_category': ''
                        })

                    # Save to Database immediately
                    logger.debug(f"Saving TikTok user {username} to database.")
                    SearchResult.create_from_channel_data(
                        channel_data=channel_details,
                        keyword=keyword,
                        region=region,
                        published_after=published_after_str,
                        batch_id=batch_id,
                        company=company,
                    )
                    processed_channels_output.append(channel_details)
                    if batch_id:
                        SearchLog.create_channel_log(batch_id, username, f"Successfully processed and saved.")

                except Exception as channel_error:
                    logger.error(f"Error processing TikTok user {username}: {channel_error}", exc_info=True)
                    if batch_id:
                        SearchLog.create_channel_log(batch_id, username, f"Error processing: {channel_error}")
                    continue

            logger.info(f"TikTok search completed for keyword '{keyword}'. Processed {len(processed_channels_output)} new users.")
            if batch_id:
                SearchLog.create_search_log(batch_id, f"TikTok search completed. Processed {len(processed_channels_output)} new users.")

            return {
                "channels": processed_channels_output,
                "totalResults": len(processed_channels_output),
                "published_after": published_after_str
            }

        except Exception as e:
            error_msg = f"Error during TikTok creator search for '{keyword}': {str(e)}"
            logger.error(error_msg, exc_info=True)
            if batch_id:
                SearchLog.create_search_log(batch_id, f"TikTok search failed: {str(e)}")
            raise

    def get_channel_details(self, user_data, include_eligibility=False, region=None, days_before=90):
        """
        Process TikTok user data to get channel details including stats and optionally eligibility.
        Fetch profile videos before eligibility check to ensure accurate video count.
        """
        try:
            username = user_data.get('username')
            logger.debug(f"Processing details for TikTok user {username}")

            # Map TikTok data to channel structure
            basic_details = {
                'channel_id': username,
                'channel_name': user_data.get('display_name', ''),
                'channel_description': user_data.get('bio', ''),
                'channel_country': None,
                'channel_language': None,
                'channel_custom_url': user_data.get('user_url', ''),
                'subscriber_count': int(user_data.get('followers', 0)),
                'uploads_playlist_id': f"tiktok_{username}",
                'platform': 'tiktok',
                # Initialize video stats
                'videos_count_last_month': 0,
                'avg_views_last_month': 0,
                'max_views': 0,
                'median_views': 0,
                'p90_views': 0,
                'p30_views': 0,
                'median_comments': 0,
                'comments_views_ratio': 0.0,
            }

            # Fetch and save profile videos before eligibility check
            saved_videos = self._get_user_videos(username, region=region, days_before=days_before)
            basic_details['videos_count_last_month'] = len(saved_videos) if saved_videos is not None else 0
            user_data['videos'] = saved_videos
            print(basic_details['videos_count_last_month'], "basic_details -> videos_count_last_month")
            # Early eligibility check
            settings_obj = Settings.get_current(platform='tiktok')
            if not settings_obj:
                logger.error("Could not retrieve settings. Cannot perform eligibility checks.")
                early_eligible = True
                early_reason = "Settings unavailable"
            else:
                mock_channel_data = {
                    'id': username,
                    'statistics': {
                        'subscriberCount': str(user_data.get('followers', 0))
                    },
                    'snippet': {
                        'country': None
                    }
                }
                early_eligible, early_reason = check_early_eligibility(mock_channel_data, settings_obj)

            result_details = basic_details.copy()

            # Get video stats if early eligible and videos exist
            if early_eligible and basic_details['videos_count_last_month'] > 0:
                logger.debug(f"TikTok user {username} passed early checks. Calculating video stats...")
                video_stats = self._get_channel_video_stats(user_data)
                result_details.update(video_stats)
            else:
                logger.info(f"Skipping video stats for TikTok user {username} due to early eligibility failure or no videos: {early_reason}")

            # Full eligibility check if requested
            if include_eligibility:
                if not settings_obj:
                    result_details['is_eligible'] = None
                    result_details['ineligible_reason'] = "Settings unavailable"
                elif not early_eligible:
                    result_details['is_eligible'] = False
                    result_details['ineligible_reason'] = early_reason
                else:
                    tiktok_video_count = result_details.get('videos_count_last_month', 0)
                    if tiktok_video_count >= 1:
                        full_eligible, full_reason = check_full_eligibility(result_details, settings_obj)
                        result_details['is_eligible'] = full_eligible
                        result_details['ineligible_reason'] = full_reason
                    else:
                        result_details['is_eligible'] = False
                        result_details['ineligible_reason'] = f"TikTok channel has {tiktok_video_count} videos (minimum required: 1)"
                        logger.info(f"TikTok user {username} ineligible: only {tiktok_video_count} videos (minimum required: 1)")

            return result_details

        except Exception as e:
            logger.error(f"Error processing TikTok user details for {user_data.get('username', 'unknown')}: {str(e)}", exc_info=True)
            return {}

    @staticmethod
    def get_supported_languages():
        """
        Returns a list of supported language codes and names for TikTok.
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
        Note: TikTok regions may be different from YouTube regions.
        """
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
        
        return language_regions.get(language_code, [])

    @staticmethod
    def get_all_regions():
        """
        Returns a list of all available regions for TikTok.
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
