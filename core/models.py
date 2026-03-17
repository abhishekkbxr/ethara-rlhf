import uuid
import json
import re # Import re module
from datetime import datetime, timedelta
from django.db import IntegrityError, models
from django.contrib.auth.models import User
from django.utils import timezone
from django.conf import settings
import logging
from django.core.exceptions import ValidationError
from django.forms import ModelForm
from django import forms
from django.contrib.postgres.indexes import GinIndex

logger = logging.getLogger(__name__)
# Function to generate the custom batch ID format
def generate_batch_id():
    return f"act_{str(uuid.uuid4())[:8]}"


class WhitelistedUser(models.Model):
    """Users who are allowed to access the application."""
    email = models.EmailField(unique=True)
    added_by = models.EmailField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.email


class Company(models.Model):
    """Tenant/company account that owns data and members."""
    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending Approval'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    name = models.CharField(max_length=255, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    is_active = models.BooleanField(default=True)
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_companies',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_companies',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['status', 'is_active'], name='core_compan_status_8aca1b_idx'),
            models.Index(fields=['slug'], name='core_compan_slug_45a3da_idx'),
        ]
        ordering = ['name']

    def __str__(self):
        return self.name


class CompanyMembership(models.Model):
    """Membership mapping of users to companies with role-based access."""
    ROLE_OWNER = 'owner'
    ROLE_ADMIN = 'admin'
    ROLE_MEMBER = 'member'
    ROLE_CHOICES = [
        (ROLE_OWNER, 'Owner'),
        (ROLE_ADMIN, 'Admin'),
        (ROLE_MEMBER, 'Member'),
    ]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='company_memberships')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_MEMBER)
    is_active = models.BooleanField(default=True)
    invited_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='invited_company_memberships',
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['company', 'user'], name='unique_company_membership')
        ]
        indexes = [
            models.Index(fields=['company', 'is_active'], name='core_compan_company_13ccdc_idx'),
            models.Index(fields=['user', 'is_active'], name='core_compan_user_id_ed8783_idx'),
            models.Index(fields=['role'], name='core_compan_role_21d06b_idx'),
        ]
        ordering = ['company_id', 'user_id']

    def __str__(self):
        return f"{self.company.name} - {self.user.username} ({self.role})"

class Settings(models.Model):
    """Application settings."""
    min_subscriber_count = models.IntegerField(default=1000)
    min_median_views = models.IntegerField(default=1000)
    min_comments_views_ratio = models.FloatField(default=0.5)
    min_videos_last_month = models.IntegerField(default=1)
    banned_countries = models.TextField(blank=True, help_text="Comma-separated list of country codes")
    stats_months_lookback = models.IntegerField(default=4, help_text="Number of months to look back for video statistics")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    platform = models.CharField(max_length=20, default='youtube', help_text="Platform for these settings (e.g., 'youtube', 'tiktok')")

    class Meta:
        verbose_name_plural = "Settings"
        unique_together = ('platform',) # Ensure one settings row per platform

    @classmethod
    def get_current(cls, platform='youtube'):
        """Get the current settings for the given platform, or create default if none exist."""
        settings = cls.objects.filter(platform=platform).first()
        if not settings:
            settings = cls.objects.create(platform=platform)
        return settings

    def is_channel_eligible(self, channel_country, median_views, comments_views_ratio, subscriber_count, videos_count_last_month):
        """
        Check if a channel is eligible based on the current settings.
        
        Returns:
            tuple: (is_eligible, reason_if_not_eligible)
        """
        # Check country
        if channel_country:
            banned_list = [c.strip() for c in self.banned_countries.split(',') if c.strip()]
            if channel_country in banned_list:
                return False, "Banned country"
        
        # Check subscriber count
        if subscriber_count < self.min_subscriber_count:
            return False, "Lesser subscriber count"
        
        # Check median views
        if median_views < self.min_median_views:
            return False, "Lesser median views"
        
        # Check comments to views ratio
        if comments_views_ratio < self.min_comments_views_ratio:
            return False, "Lesser comments to views ratio"
        
        # Check videos count last month
        if videos_count_last_month < self.min_videos_last_month:
            return False, "Lesser videos count last month"
        
        # All checks passed
        return True, None


class KeywordGroup(models.Model):
    """Group of keywords for batch execution."""
    #todo: `name` is globally unique; migrate to company-scoped uniqueness after full tenant backfill.
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True)
    company = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='keyword_groups')
    owner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Keyword(models.Model):
    """Keyword for YouTube search."""
    STATUS_ACTIVE = 'active'
    STATUS_INACTIVE = 'inactive'
    STATUS_SCHEDULED = 'scheduled'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, 'Active'),
        (STATUS_INACTIVE, 'Inactive'),
        (STATUS_SCHEDULED, 'Scheduled'),
    ]

    group = models.ForeignKey(KeywordGroup, on_delete=models.CASCADE, related_name='keywords', null=True, blank=True)
    use_case = models.CharField(max_length=255, blank=True, null=True, help_text="The intended use case for this keyword")
    phrase = models.CharField(max_length=255)
    platform = models.CharField(max_length=20, default='youtube', help_text="Platform to search on")
    language = models.CharField(max_length=10, default='en')
    regions = models.JSONField(default=list, help_text="List of region codes (e.g., ['US', 'GB'])")
    max_results = models.IntegerField(default=50)
    days_before = models.IntegerField(default=90, help_text="Search for videos published within the last N days")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    company = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='keywords')
    owner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    last_run = models.DateTimeField(null=True, blank=True, help_text="Timestamp of the last successful execution")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Fields for auto-execution tracking
    PROCESSING_PENDING = 'pending'
    PROCESSING_RUNNING = 'running'
    PROCESSING_ERROR = 'error'
    PROCESSING_COMPLETED = 'completed' # Indicates successful completion of the last scheduled run
    PROCESSING_SKIPPED = 'skipped' # Indicates skipped due to config error

    PROCESSING_STATUS_CHOICES = [
        (PROCESSING_PENDING, 'Pending'),
        (PROCESSING_RUNNING, 'Running'),
        (PROCESSING_ERROR, 'Error'),
        (PROCESSING_COMPLETED, 'Completed'),
        (PROCESSING_SKIPPED, 'Skipped'),
    ]

    processing_status = models.CharField(
        max_length=15,
        choices=PROCESSING_STATUS_CHOICES,
        default=PROCESSING_PENDING,
        help_text="Current status of the auto-execution process for this keyword"
    )
    is_processing = models.BooleanField(default=False, help_text="Flag to prevent concurrent processing")
    error_message = models.TextField(blank=True, null=True, help_text="Last error message during auto-execution")
    last_error_at = models.DateTimeField(null=True, blank=True, help_text="Timestamp of the last error")


    class Meta:
        indexes = [
            models.Index(fields=['processing_status']), # Add index for new status field
            models.Index(fields=['phrase', 'language']),
            models.Index(fields=['status']),
            models.Index(fields=['group']),
            models.Index(fields=['platform']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['phrase', 'language', 'owner'],
                condition=models.Q(company__isnull=True),
                name='unique_legacy_keyword_owner_phrase_lang',
            ),
            models.UniqueConstraint(
                fields=['company', 'phrase', 'language', 'owner'],
                condition=models.Q(company__isnull=False),
                name='unique_company_keyword_owner_phrase_lang',
            ),
        ]

    def __str__(self):
        return self.phrase


class KeywordExecution(models.Model):
    """Record of a keyword search execution."""
    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_RETRY = 'retry'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_RUNNING, 'Running'),
        (STATUS_SUCCESS, 'Success'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_RETRY, 'Retry'),
    ]

    keyword = models.ForeignKey(Keyword, on_delete=models.CASCADE, related_name='executions')
    task_id = models.CharField(max_length=255, unique=True, help_text="Celery task ID")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    results_count = models.IntegerField(default=0)
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['keyword']),
            models.Index(fields=['task_id']),
        ]

    def __str__(self):
        return f"Execution for '{self.keyword.phrase}' ({self.status})"


class ActivityLog(models.Model):
    """Log of user activities."""
    TYPE_SEARCH = 'search'
    TYPE_REFRESH = 'refresh'
    TYPE_UPLOAD = 'upload'
    TYPE_EXPORT = 'export'
    TYPE_SETTINGS = 'settings'
    TYPE_OTHER = 'other'
    
    ACTIVITY_TYPE_CHOICES = [
        (TYPE_SEARCH, 'Search'),
        (TYPE_REFRESH, 'Refresh'),
        (TYPE_UPLOAD, 'Upload'),
        (TYPE_EXPORT, 'Export'),
        (TYPE_SETTINGS, 'Settings'),
        (TYPE_OTHER, 'Other'),
    ]
    
    STATUS_STARTED = 'started'
    STATUS_SUCCESS = 'success'
    STATUS_ERROR = 'error'
    
    STATUS_CHOICES = [
        (STATUS_STARTED, 'Started'),
        (STATUS_SUCCESS, 'Success'),
        (STATUS_ERROR, 'Error'),
    ]
    
    # Changed from UUIDField to CharField with custom format using a named function
    batch_id = models.CharField(max_length=36, primary_key=True, default=generate_batch_id, editable=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    activity_type = models.CharField(max_length=20, choices=ACTIVITY_TYPE_CHOICES)
    title = models.CharField(max_length=255)
    details = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_STARTED)
    result = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['batch_id']),
            models.Index(fields=['timestamp']),
        ]
    
    def __str__(self):
        return f"{self.activity_type} - {self.title} ({self.status})"
    
    @classmethod
    def create_activity(cls, user_id, activity_type, title, details=None):
        """Create a new activity log entry."""
        try:
            user = User.objects.get(id=user_id) if user_id else None
        except User.DoesNotExist:
            user = None
        
        return cls.objects.create(
            user=user,
            activity_type=activity_type,
            title=title,
            details=details or {},
            status=cls.STATUS_STARTED
        )
    
    def mark_success(self, result=None):
        """Mark the activity as successful."""
        self.status = self.STATUS_SUCCESS
        self.result = result or {}
        self.save()
        return self
    
    def mark_error(self, error_message):
        """Mark the activity as failed."""
        self.status = self.STATUS_ERROR
        self.error_message = error_message
        self.save()
        return self


class SearchLog(models.Model):
    """Log of search operations."""
    TYPE_SEARCH_STARTED = 'search_started'
    TYPE_SEARCH_COMPLETED = 'search_completed'
    TYPE_SEARCH_ERROR = 'search_error'
    TYPE_CHANNEL_FOUND = 'channel_found'
    TYPE_CHANNEL_PROCESSED = 'channel_processed'
    TYPE_REFRESH_STARTED = 'refresh_started'
    TYPE_REFRESH_COMPLETED = 'refresh_completed'
    TYPE_REFRESH_ERROR = 'refresh_error'
    TYPE_UPLOAD_STARTED = 'upload_started'
    TYPE_UPLOAD_COMPLETED = 'upload_completed'
    TYPE_UPLOAD_ERROR = 'upload_error'
    TYPE_OTHER = 'other'
    
    LOG_TYPE_CHOICES = [
        (TYPE_SEARCH_STARTED, 'Search Started'),
        (TYPE_SEARCH_COMPLETED, 'Search Completed'),
        (TYPE_SEARCH_ERROR, 'Search Error'),
        (TYPE_CHANNEL_FOUND, 'Channel Found'),
        (TYPE_CHANNEL_PROCESSED, 'Channel Processed'),
        (TYPE_REFRESH_STARTED, 'Refresh Started'),
        (TYPE_REFRESH_COMPLETED, 'Refresh Completed'),
        (TYPE_REFRESH_ERROR, 'Refresh Error'),
        (TYPE_UPLOAD_STARTED, 'Upload Started'),
        (TYPE_UPLOAD_COMPLETED, 'Upload Completed'),
        (TYPE_UPLOAD_ERROR, 'Upload Error'),
        (TYPE_OTHER, 'Other'),
    ]
    
    id = models.AutoField(primary_key=True)
    # Changed from UUIDField to CharField
    batch_id = models.CharField(max_length=12, db_index=True)
    log_type = models.CharField(max_length=30, choices=LOG_TYPE_CHOICES, default=TYPE_OTHER)
    channel_id = models.CharField(max_length=100, blank=True, null=True)
    log_message = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['batch_id', 'timestamp']),
            models.Index(fields=['channel_id']),
        ]
    
    def __str__(self):
        return f"{self.log_type} - {self.log_message[:50]}"
    
    @classmethod
    def create_search_log(cls, batch_id, message, channel_id=None):
        """Create a search log entry."""
        return cls.objects.create(
            batch_id=batch_id,
            log_type=cls.TYPE_SEARCH_STARTED if 'started' in message.lower() else 
                    cls.TYPE_SEARCH_COMPLETED if 'completed' in message.lower() else
                    cls.TYPE_SEARCH_ERROR if 'error' in message.lower() else
                    cls.TYPE_OTHER,
            channel_id=channel_id,
            log_message=message
        )
    
    @classmethod
    def create_channel_log(cls, batch_id, channel_id, message):
        """Create a channel log entry."""
        return cls.objects.create(
            batch_id=batch_id,
            log_type=cls.TYPE_CHANNEL_FOUND if 'found' in message.lower() else
                    cls.TYPE_CHANNEL_PROCESSED if 'processed' in message.lower() else
                    cls.TYPE_OTHER,
            channel_id=channel_id,
            log_message=message
        )
    
    @classmethod
    def create_refresh_log(cls, batch_id, status, channel_id=None):
        """Create a refresh log entry."""
        return cls.objects.create(
            batch_id=batch_id,
            log_type=cls.TYPE_REFRESH_STARTED if 'started' in status.lower() else
                    cls.TYPE_REFRESH_COMPLETED if 'completed' in status.lower() else
                    cls.TYPE_REFRESH_ERROR if 'failed' in status.lower() or 'error' in status.lower() else
                    cls.TYPE_OTHER,
            channel_id=channel_id,
            log_message=status
        )
    
    @classmethod
    def create_upload_log(cls, batch_id, message, channel_id=None):
        """Create an upload log entry."""
        return cls.objects.create(
            batch_id=batch_id,
            log_type=cls.TYPE_UPLOAD_STARTED if 'started' in message.lower() else
                    cls.TYPE_UPLOAD_COMPLETED if 'completed' in message.lower() else
                    cls.TYPE_UPLOAD_ERROR if 'error' in message.lower() else
                    cls.TYPE_OTHER,
            channel_id=channel_id,
            log_message=message
        )


class SearchResult(models.Model):
    """YouTube channel search results."""
    id = models.AutoField(primary_key=True)
    keyword = models.CharField(max_length=255)
    region = models.CharField(max_length=10, blank=True, null=True)
    published_after = models.CharField(max_length=50, blank=True, null=True)
    # Changed from UUIDField to CharField
    batch_id = models.CharField(max_length=12, db_index=True, null=True, blank=True)
    
    # Platform field
    platform = models.CharField(max_length=20, default='youtube', help_text="Platform where the channel is hosted")
    #todo: Add an index on company in a controlled, concurrent migration after production backfill.
    company = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='search_results', db_index=False)
    
    # Channel basic info
    channel_id = models.CharField(max_length=100, db_index=True)
    channel_name = models.CharField(max_length=255)
    channel_description = models.TextField(blank=True, null=True)
    about = models.TextField(blank=True, null=True)
    channel_country = models.CharField(max_length=10, blank=True, null=True)
    channel_language = models.CharField(max_length=10, blank=True, null=True)
    channel_custom_url = models.CharField(max_length=255, blank=True, null=True)
    subscriber_count = models.IntegerField(default=0)
    channel_email = models.EmailField(blank=True, null=True)
    email_status = models.CharField(max_length=50, blank=True, null=True)
    
    # Tags
    tags = models.JSONField(default=list, blank=True, help_text="List of tags describing the channel's content")
    
    # Video statistics
    videos_count_last_month = models.IntegerField(default=0)
    avg_views_last_month = models.IntegerField(default=0)
    max_views = models.IntegerField(default=0)
    median_views = models.IntegerField(default=0)
    p90_views = models.IntegerField(default=0)
    p30_views = models.IntegerField(default=0)
    median_comments = models.IntegerField(default=0)
    comments_views_ratio = models.FloatField(default=0)
    
    # Sample video
    video_id = models.CharField(max_length=100, blank=True, null=True)
    video_title = models.CharField(max_length=255, blank=True, null=True)
    video_published_at = models.DateTimeField(blank=True, null=True)
    
    # Additional data
    meta = models.JSONField(default=dict, blank=True)
    
    # Eligibility
    is_eligible = models.BooleanField(default=False)
    ineligible_reason = models.CharField(max_length=255, blank=True, null=True)
    
    # Relevance
    is_relevant = models.BooleanField(default=False)
    is_relevant_text = models.CharField(max_length=255, blank=True, null=True)
    relevant_category = models.CharField(max_length=100, blank=True, null=True)
    not_relevant_reason = models.CharField(max_length=255, blank=True, null=True)
    
    # Timestamps
    search_date = models.DateTimeField(auto_now_add=True)
    data_refreshed_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        indexes = [
            models.Index(fields=['is_eligible']),
            models.Index(fields=['is_relevant']),
            models.Index(fields=['channel_language']),
            models.Index(fields=['search_date']),
            models.Index(fields=['email_status']),
            models.Index(fields=['data_refreshed_at']),
            models.Index(fields=['batch_id']),
            models.Index(fields=['median_views']),
            models.Index(fields=['videos_count_last_month']),
            models.Index(fields=['comments_views_ratio']),
            models.Index(fields=['is_relevant_text']),
            models.Index(fields=['relevant_category']),
            models.Index(fields=['channel_country']),
            models.Index(fields=['keyword']),
            models.Index(fields=['platform']),
            models.Index(fields=['company'], name='sr_company_idx'),
            models.Index(
                fields=['company', '-updated_at', '-id'],
                name='sr_company_upd_id_idx',
            ),
            models.Index(
                fields=['company', 'data_refreshed_at', 'id'],
                name='sr_company_refresh_idx',
            ),
            models.Index(fields=['subscriber_count'], name='searchresult_subscriber_idx'),
            GinIndex(fields=['tags'], name='searchresult_tags_gin_idx'),
            models.Index(fields=['is_eligible', 'is_relevant', 'data_refreshed_at'], 
                        name='channel_eligibility_idx'),
            models.Index(fields=['median_views', 'videos_count_last_month', 'comments_views_ratio'], 
                        name='channel_metrics_idx'),
            models.Index(fields=['updated_at'], name='searchresult_updated_at_idx'),
            models.Index(fields=['is_eligible', 'channel_language', 'median_views'],
                         name='searchresult_filter_idx'),
        ]
        constraints = [
            # Legacy null-company rows should still remain unique during transition.
            models.UniqueConstraint(
                fields=['channel_id'],
                condition=models.Q(company__isnull=True),
                name='unique_legacy_channel_id',
            ),
            # Allow the same channel_id to exist across different companies.
            models.UniqueConstraint(
                fields=['company', 'channel_id'],
                condition=models.Q(company__isnull=False),
                name='unique_company_channel_id',
            ),
        ]
    
    def __str__(self):
        return f"{self.channel_name} ({self.channel_id})"
    
    def save(self, *args, **kwargs):
        if not self.is_relevant_text:  # Only auto-set if not manually set
            if self.is_relevant is True:
                self.is_relevant_text = 'relevant'
            elif self.is_relevant is False:
                self.is_relevant_text = 'not relevant'
            else:
                self.is_relevant_text = 'not specified'
        super().save(*args, **kwargs)

    def get_youtube_url(self):
        """Return the standard YouTube channel URL."""
        return f"https://www.youtube.com/channel/{self.channel_id}"

    @property
    def activity_user(self):
        """Get the user who created this channel's activity."""
        # Simple caching to avoid multiple lookups per request cycle
        if not hasattr(self, '_activity_user_cache'):
            try:
                # Assuming ActivityLog is imported
                activity = ActivityLog.objects.filter(batch_id=self.batch_id).select_related('user').first()
                self._activity_user_cache = activity.user if activity and activity.user else None
            except ActivityLog.DoesNotExist: # Should not happen with .first() but good practice
                self._activity_user_cache = None
            except Exception as e: # Catch potential errors during lookup
                logger.error(f"Error looking up activity user for batch {self.batch_id}: {e}")
                self._activity_user_cache = None
        return self._activity_user_cache
    
    @classmethod
    def create_from_channel_data(cls, channel_data, keyword, region, published_after, batch_id=None, company=None):
        """Create a new search result from channel data."""
        channel_id = channel_data['channel_id']
        channel = None

        if company is not None:
            channel = cls.objects.filter(channel_id=channel_id, company=company).first()
            if channel is None and getattr(company, 'slug', None) == 'clipwise':
                # Clipwise can adopt legacy rows that were created before company backfill.
                channel = cls.objects.filter(channel_id=channel_id, company__isnull=True).first()
        else:
            channel = cls.objects.filter(channel_id=channel_id, company__isnull=True).first()

        if channel:
            # Update existing channel
            for key, value in channel_data.items():
                if hasattr(channel, key):
                    setattr(channel, key, value)

            # Explicitly handle email and email status
            if 'channel_email' in channel_data:
                channel.channel_email = channel_data['channel_email']
                # Set email status based on email presence
                if channel.channel_email:
                    channel.email_status = 'Available'
                else:
                    channel.email_status = None

            channel.keyword = keyword
            channel.region = region
            channel.published_after = published_after
            channel.batch_id = batch_id
            channel.platform = channel_data.get('platform', 'youtube')  # Add platform field
            if company is not None and channel.company_id is None:
                channel.company = company
            channel.data_refreshed_at = timezone.now()
            channel.channel_description = channel_data.get('channel_description', channel.channel_description)
            channel.about = channel_data.get('about', channel.about)
            if 'description' in channel.meta:
                del channel.meta['description']
            channel.save()
            return channel

        # Create new channel with proper email status
        email = channel_data.get('channel_email')
        # Set initial email status
        if email:
            email_status = 'Available'
        else:
            email_status = None

        channel = cls(
            keyword=keyword,
            region=region,
            published_after=published_after,
            batch_id=batch_id,
            platform=channel_data.get('platform', 'youtube'),  # Add platform field
            company=company,
            channel_id=channel_id,
            channel_name=channel_data.get('channel_name', ''),
            channel_country=channel_data.get('channel_country'),
            channel_language=channel_data.get('channel_language'),
            channel_custom_url=channel_data.get('channel_custom_url'),
            subscriber_count=channel_data.get('subscriber_count', 0),
            channel_email=email,
            email_status=email_status,  # Set the email status explicitly
            videos_count_last_month=channel_data.get('videos_count_last_month', 0),
            avg_views_last_month=channel_data.get('avg_views_last_month', 0),
            max_views=channel_data.get('max_views', 0),
            median_views=channel_data.get('median_views', 0),
            p90_views=channel_data.get('p90_views', 0),
            p30_views=channel_data.get('p30_views', 0),
            median_comments=channel_data.get('median_comments', 0),
            comments_views_ratio=channel_data.get('comments_views_ratio', 0),
            video_id=channel_data.get('video_id'),
            video_title=channel_data.get('video_title'),
            is_eligible=channel_data.get('is_eligible', False),
            ineligible_reason=channel_data.get('ineligible_reason'),
            is_relevant=channel_data.get('is_relevant', False),
            relevant_category=channel_data.get('relevant_category'),
            not_relevant_reason=channel_data.get('not_relevant_reason'),
            data_refreshed_at=timezone.now(),
            channel_description=channel_data.get('channel_description', ''), # Add description field
            about=channel_data.get('about', ''),  # Add about field
            meta={}, # Initialize meta without description
            tags=channel_data.get('tags', [])  # Add tags field
        )

        # Handle video published date
        if 'published_at' in channel_data and channel_data['published_at']:
            try:
                naive_dt = datetime.strptime(
                    channel_data['published_at'], 
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                channel.video_published_at = timezone.make_aware(naive_dt)
            except (ValueError, TypeError):
                pass

        try:
            channel.save()
        except IntegrityError as exc:
            existing = None
            if company is not None:
                existing = cls.objects.filter(channel_id=channel_id, company=company).first()
            else:
                existing = cls.objects.filter(channel_id=channel_id, company__isnull=True).first()
            if existing is not None:
                return existing
            raise ValidationError(
                "Channel already exists for this company."
            ) from exc
        return channel


class Campaign(models.Model):
    """Campaign for organizing channels."""
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True,null=True)
    instantly_campaign_id = models.CharField(max_length=100, blank=True, null=True)
    company = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='campaigns')
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='campaigns')
    channels = models.ManyToManyField(SearchResult, through='CampaignChannel', related_name='campaign_list')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['owner']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['instantly_campaign_id', 'owner'], 
                name='unique_instantly_campaign_per_owner',
                condition=models.Q(instantly_campaign_id__isnull=False)
            )
        ]
    
    def __str__(self):
        return self.name


class VideoDelivery(models.Model):
    """Video delivery requirements."""
    TYPE_DEDICATED = 'dedicated'
    TYPE_INTEGRATED = 'integrated'
    TYPE_REVIEW = 'review'
    TYPE_OTHER = 'other'
    
    DELIVERY_TYPE_CHOICES = [
        (TYPE_DEDICATED, 'Dedicated'),
        (TYPE_INTEGRATED, 'Integrated'),
        (TYPE_REVIEW, 'Review'),
        (TYPE_OTHER, 'Other'),
    ]
    
    delivery_type = models.CharField(max_length=20, choices=DELIVERY_TYPE_CHOICES, default=TYPE_DEDICATED)
    duration_seconds = models.IntegerField(default=60)
    talking_points = models.TextField(blank=True)
    requirements = models.TextField(blank=True)
    committed_video_date = models.DateTimeField(null=True, blank=True)
    views_target = models.IntegerField(null=True, blank=True)
    video_released_date = models.DateTimeField(null=True, blank=True)
    video_released_youtube_id = models.CharField(max_length=100, null=True, blank=True)
    views_achieved = models.IntegerField(null=True, blank=True)
    video_performance_remarks = models.TextField(blank=True, null=True, help_text='Free text field for video performance remarks')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.get_delivery_type_display()} - {self.duration_seconds}s"


class Deal(models.Model):
    """Model for storing deal information."""
    DEAL_TYPE_CHOICES = [
        ('slab', 'Slab'),
        ('fixed', 'Fixed'),
        ('fixed_affiliate', 'Fixed+Affiliate Commission'),
        ('slab_affiliate', 'Slab + Affiliate Commission'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
        ('completed', 'Completed'),
    ]

    STAGE_CHOICES = [
        ('Lead', 'Lead'),
        ('Contacted', 'Contacted'),
        ('Negotiating', 'Negotiating'),
        ('Deal Made', 'Deal Made'),
        ('Content Delivered', 'Content Delivered'),
        ('Completed', 'Completed'),
        ('Rejected', 'Rejected'),
    ]
    
    deal_type = models.CharField(max_length=20, choices=DEAL_TYPE_CHOICES)
    guaranteed_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    slab_structure = models.TextField(null=True, blank=True, help_text="Required for Slab and Slab + Affiliate Commission deals")
    affiliate_commission = models.DecimalField(
        max_digits=5, 
        decimal_places=2, 
        null=True, 
        blank=True, 
        help_text="Required for Fixed+Affiliate Commission and Slab + Affiliate Commission deals"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='accepted')
    deal_stage = models.CharField(max_length=50, choices=STAGE_CHOICES, default='Lead')
    meta = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def clean(self):
        """Validate deal data based on deal type."""
        super().clean()
        
        # All deal types require guaranteed_amount
        if not self.guaranteed_amount:
            raise ValidationError({'guaranteed_amount': 'Guaranteed amount is required for all deal types.'})
        
        # Validate slab structure for slab-based deals
        if self.deal_type in ['slab', 'slab_affiliate']:
            if not self.slab_structure:
                raise ValidationError({'slab_structure': 'Slab structure is required for slab-based deals.'})
        
        # Validate affiliate commission for affiliate-based deals
        if self.deal_type in ['fixed_affiliate', 'slab_affiliate']:
            if self.affiliate_commission is None:
                raise ValidationError({'affiliate_commission': 'Affiliate commission percentage is required for affiliate-based deals.'})
            
            # Validate commission percentage range
            if self.affiliate_commission < 0 or self.affiliate_commission > 100:
                raise ValidationError({'affiliate_commission': 'Affiliate commission percentage must be between 0 and 100.'})
        
        # Clear fields that shouldn't be set for certain deal types
        if self.deal_type in ['fixed', 'fixed_affiliate']:
            self.slab_structure = None
        
        if self.deal_type in ['fixed', 'slab']:
            self.affiliate_commission = None
    
    def __str__(self):
        return f"{self.get_deal_type_display()} Deal - {self.guaranteed_amount}"


class Payment(models.Model):
    """Model for storing payment information."""
    PAYMENT_TYPE_CHOICES = [
        ('Advance', 'Advance'),
        ('Full guaranteed paid', 'Full Guaranteed Paid'),
        ('Bonus paid', 'Bonus Paid'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ]
    
    payment_type = models.CharField(max_length=50, choices=PAYMENT_TYPE_CHOICES) 
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00) 
    currency = models.CharField(max_length=3, default="USD")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    paid_date = models.DateTimeField(null=True, blank=True)
    payment_reference = models.CharField(max_length=100, blank=True, null=True)
    payment_method = models.CharField(max_length=50, blank=True, null=True)
    bank_details = models.TextField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    # New fields
    extra_paid_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, help_text="Extra amount paid in USD")
    extra_amount_paid_date = models.DateTimeField(null=True, blank=True, help_text="Date when extra amount was paid")
    extra_payment_remarks = models.TextField(blank=True, null=True, help_text="Remarks for extra payment")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.get_payment_type_display()} Payment - {self.amount} {self.currency}"


class CampaignChannel(models.Model):
    """Association between Campaign and SearchResult."""
    STAGE_LEAD = 'Lead'
    STAGE_CONTACTED = 'Contacted'
    STAGE_NEGOTIATING = 'Negotiating'
    STAGE_DEAL_MADE = 'Deal Made'
    STAGE_CONTENT_DELIVERED = 'Content Delivered'
    STAGE_COMPLETED = 'Completed'
    STAGE_REJECTED = 'Rejected' # This might be for the Deal's perspective of rejection
    STAGE_NOT_INTERESTED = 'Not Interested' # New stage for CampaignChannel
    
    STAGE_CHOICES = [
        (STAGE_LEAD, 'Lead'),
        (STAGE_CONTACTED, 'Contacted'),
        (STAGE_NEGOTIATING, 'Negotiating'),
        (STAGE_DEAL_MADE, 'Deal Made'),
        (STAGE_CONTENT_DELIVERED, 'Content Delivered'),
        (STAGE_COMPLETED, 'Completed'),
        (STAGE_REJECTED, 'Rejected'),
        (STAGE_NOT_INTERESTED, 'Not Interested'), # Added new choice
    ]
    
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE)
    search_result = models.ForeignKey(SearchResult, on_delete=models.CASCADE)
    stage = models.CharField(max_length=50, choices=STAGE_CHOICES, default='Lead')
    onboarding_date = models.DateField(null=True, blank=True)
    won_date = models.DateField(null=True, blank=True)
    deal = models.ForeignKey(Deal, on_delete=models.SET_NULL, null=True, blank=True, related_name='campaign_channels')
    video_delivery = models.ForeignKey(VideoDelivery, on_delete=models.SET_NULL, null=True, blank=True, related_name='campaign_channels')
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name='campaign_channel_association') # Changed to ForeignKey
    notes = models.TextField(blank=True,null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    not_interested_reason = models.TextField(blank=True, null=True, help_text="Reason for marking channel as not interested")

    
    class Meta:
        unique_together = ('campaign', 'search_result')
    
    def __str__(self):
        return f"{self.campaign.name} - {self.search_result.channel_name} ({self.stage})"


class Video(models.Model):
    """YouTube video details."""
    video_id = models.CharField(max_length=100, primary_key=True)
    channel_id = models.CharField(max_length=100, db_index=True)
    playlist_id = models.CharField(max_length=100, blank=True, null=True)
    
    # Platform field
    platform = models.CharField(max_length=20, default='youtube', help_text="Platform where the video is hosted")
    
    title = models.CharField(max_length=255)
    published_at = models.DateTimeField()
    duration_seconds = models.IntegerField(default=0)
    views = models.IntegerField(default=0)
    likes = models.IntegerField(default=0)
    comments = models.IntegerField(default=0)
    meta = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        indexes = [
            models.Index(fields=['channel_id']),
            models.Index(fields=['published_at']),
            models.Index(fields=['platform']),
        ]
    
    def __str__(self):
        return self.title


class YouTubeApiKey(models.Model):
    """YouTube API keys."""
    key = models.CharField(max_length=255)
    identifier = models.CharField(max_length=255, unique=True, null=True, blank=True, editable=False, help_text="Unique identifier for the key (e.g., username_1)")
    company = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='youtube_api_keys')
    added_by = models.EmailField()
    language = models.CharField(max_length=10, default='en', help_text="Primary language this key is used for")
    is_active = models.BooleanField(default=False)  # True if currently used by the service
    is_available = models.BooleanField(default=True)  # False when quota exhausted
    last_used_date = models.DateTimeField(null=True, blank=True) # Timestamp of last successful API call
    
    # New validation fields
    is_valid = models.BooleanField(default=True) # Assume valid until proven otherwise
    last_validated = models.DateTimeField(null=True, blank=True) # Timestamp of last validation check
    validation_error = models.TextField(blank=True) # Store error if validation fails
    meta = models.JSONField(default=dict, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'YouTube API Key'
        verbose_name_plural = 'YouTube API Keys'
        ordering = ['-is_active', '-is_available', 'created_at'] # Prioritize active, then available keys

    def __str__(self):
        # Display identifier if it exists, otherwise fallback to truncated key
        display_name = self.identifier if self.identifier else f"{self.key[:5]}...{self.key[-4:]}"
        return f"{display_name} {'(Active)' if self.is_active else ''}"

    def save(self, *args, **kwargs):
        """Generate identifier on first save using the alphabetic part of the username."""
        if not self.pk and not self.identifier and self.added_by:
            # Extract username part before '@'
            email_username = self.added_by.split('@')[0]
            # Extract the initial alphabetic part of the username
            match = re.match(r"([a-zA-Z]+)", email_username)
            username_base = match.group(1) if match else email_username # Fallback to full username if no letters found
            
            # Find the highest existing suffix for this username_base
            last_key = YouTubeApiKey.objects.filter(
                identifier__startswith=f"{username_base}_"
            ).order_by('-identifier').first()

            if last_key and last_key.identifier:
                try:
                    last_suffix = int(last_key.identifier.split('_')[-1])
                    new_suffix = last_suffix + 1
                except (IndexError, ValueError):
                    # Fallback if parsing fails
                    new_suffix = 1
            else:
                new_suffix = 1
            
            self.identifier = f"{username_base}_{new_suffix}"
            
            # Ensure uniqueness (rare case of race condition)
            while YouTubeApiKey.objects.filter(identifier=self.identifier).exists():
                new_suffix += 1
                self.identifier = f"{username_base}_{new_suffix}"

        super().save(*args, **kwargs) # Call the "real" save() method.

    @classmethod
    def _base_queryset(cls, company=None):
        queryset = cls.objects.all()
        if company is not None:
            if getattr(company, "slug", None) == "clipwise":
                queryset = queryset.filter(models.Q(company=company) | models.Q(company__isnull=True))
            else:
                queryset = queryset.filter(company=company)
        return queryset

    @classmethod
    def get_key_for_language(cls, language_code, company=None):
        """Get an available API key for the specified language."""
        # Only try to get a key specifically for this language
        lang_key = cls._base_queryset(company=company).filter(
            language=language_code,
            is_active=True,
            is_available=True,
            is_valid=True
        ).first()
        
        # Return the language-specific key or None (no fallback)
        print(f"lang_key: {lang_key}")
        return lang_key

    @classmethod
    def get_active_key(cls, company=None):
        """Get the currently active API key."""
        return cls._base_queryset(company=company).filter(is_active=True).first()

    @classmethod
    def get_next_available_key(cls, company=None):
        """
        Get the next key that is inactive, available (quota not exhausted), and valid.
        """
        return cls._base_queryset(company=company).filter(
            is_active=False,
            is_available=True,
            is_valid=True  # Ensure the key is valid
        ).order_by('created_at').first()

    @classmethod
    def reset_all_keys(cls):
        """
        Reset all keys at midnight.
        Marks all keys as available and not active, then activates the oldest available one.
        This is triggered when needed (e.g., new day or all keys exhausted).
        """
        logger.info("Attempting to reset YouTube API keys...")
        # Mark all keys as available and inactive
        updated_count = cls.objects.update(
            is_active=False,
            is_available=True
        )
        logger.info(f"Marked {updated_count} keys as available and inactive.")
        
        # Find the oldest available key (based on creation date) and activate it
        # Ensure we only try to activate a key that is now marked as available
        oldest_available_key = cls.objects.filter(is_available=True).order_by('created_at').first()
        
        if oldest_available_key:
            oldest_available_key.is_active = True
            # Reset last_used_date as it's starting fresh
            oldest_available_key.last_used_date = None 
            oldest_available_key.save()
            logger.info(f"Successfully reset keys. Activated oldest available API key (ID: {oldest_available_key.id}).")
        else:
            logger.warning("Key reset complete, but no available API keys found to activate.")

    @classmethod
    def get_active_key_for_language(cls, language_code, company=None):
        """Get the currently active API key for a specific language."""
        return cls._base_queryset(company=company).filter(
            language=language_code,
            is_active=True,
            is_available=True,
            is_valid=True
        ).first()

    @classmethod
    def get_next_available_key_for_language(cls, language_code, company=None):
        """Get the next available key for a specific language."""
        return cls._base_queryset(company=company).filter(
            language=language_code,
            is_active=False,
            is_available=True,
            is_valid=True
        ).order_by('created_at').first()

    @classmethod
    def switch_key_for_language(cls, language_code, company=None):
        """Switch to next available key for a specific language."""
        # Deactivate current key for this language ONLY
        current_key = cls.get_active_key_for_language(language_code, company=company)
        if current_key:
            current_key.is_active = False
            current_key.is_available = False
            current_key.save()
            
        # Activate next available key for this language ONLY
        next_key = cls.get_next_available_key_for_language(language_code, company=company)
        if next_key:
            next_key.is_active = True
            next_key.save()
            return next_key
        return None


    @classmethod
    def reset_keys_for_language(cls, language_code, company=None):
        """Reset all keys for a specific language - ONLY when manually triggered."""
        # Don't auto-reset during execution
        logger.warning(f"No available API keys for language '{language_code}'. Manual intervention required.")
        return None

    @classmethod
    def reset_keys(cls, company=None):
        """Reset all keys (general method for backward compatibility)."""
        # Mark all keys as available and inactive
        cls._base_queryset(company=company).update(
            is_active=False,
            is_available=True
        )
        
        # Activate the oldest available key
        oldest_key = cls._base_queryset(company=company).filter(
            is_available=True
        ).order_by('created_at').first()
        
        if oldest_key:
            oldest_key.is_active = True
            oldest_key.save()
            return oldest_key
        return None


class SystemSettings(models.Model):
    """System settings for auto search configuration."""
    language = models.CharField(max_length=10, default='en')
    regions = models.JSONField(default=list, help_text="List of region codes (e.g., ['US', 'GB'])")
    days = models.JSONField(default=list, help_text="List of days to search for videos (e.g., [90, 180])")
    max_results = models.IntegerField(default=80, help_text="Maximum number of results to return")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "System Settings"

    @classmethod
    def get_for_language(cls, language_code):
        """Get settings for a specific language or create default."""
        # Move import inside method to avoid circular import
        from core.services.youtube_service import YouTubeService
        settings, created = cls.objects.get_or_create(
            language=language_code,
            defaults={
                'regions': [r['code'] for r in YouTubeService.get_regions_for_language(language_code) if r['code']],
                'days': [90],
                'max_results': 80
            }
        )
        return settings


class Tag(models.Model):
    """Simple tag model for channels."""
    id = models.AutoField(primary_key=True)
    tags = models.JSONField(default=list, help_text="List of tags")
    group = models.CharField(max_length=255, null=True, blank=True, help_text="Group name for the tags")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        group_info = f" (Group: {self.group})" if self.group else ""
        return f"Tags: {', '.join(self.tags)}{group_info}"

    def clean(self):
        """Validate that tags is a list."""
        if not isinstance(self.tags, list):
            raise ValidationError({'tags': 'Tags must be a list'})
        
        # Ensure all tags are strings
        if not all(isinstance(tag, str) for tag in self.tags):
            raise ValidationError({'tags': 'All tags must be strings'})

    def add_tag(self, tag):
        """Add a single tag to the list if it doesn't exist."""
        if not isinstance(tag, str):
            raise ValueError('Tag must be a string')
        
        if tag not in self.tags:
            self.tags.append(tag)
            self.save()

    def remove_tag(self, tag):
        """Remove a tag from the list if it exists."""
        if tag in self.tags:
            self.tags.remove(tag)
            self.save()

    def clear_tags(self):
        """Remove all tags."""
        self.tags = []
        self.save()

    def has_tag(self, tag):
        """Check if a tag exists in the list."""
        return tag in self.tags

    def get_tags(self):
        """Get the list of tags."""
        return self.tags.copy()  # Return a copy to prevent direct modification


class DealForm(ModelForm):
    """Form for creating and editing deals."""
    class Meta:
        model = Deal
        fields = [
            'deal_type',
            'guaranteed_amount',
            'slab_structure',
            'affiliate_commission',
            'status',
            'meta'
        ]
        widgets = {
            'deal_type': forms.Select(attrs={'class': 'form-select'}),
            'guaranteed_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'slab_structure': forms.Textarea(attrs={
                'class': 'form-control', 
                'rows': 3, 
                'placeholder': 'Enter slab structure details'
            }),
            'affiliate_commission': forms.NumberInput(attrs={
                'class': 'form-control', 
                'step': '0.01',
                'placeholder': 'Enter affiliate commission percentage'
            }),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'meta': forms.Textarea(attrs={
                'class': 'form-control', 
                'rows': 3, 
                'placeholder': 'Additional JSON metadata'
            }),
        }
    
    def clean_meta(self):
        """Validate and convert meta field to JSON."""
        meta = self.cleaned_data.get('meta')
        if not meta:
            return {}
        
        if isinstance(meta, str):
            try:
                import json
                return json.loads(meta)
            except json.JSONDecodeError:
                raise forms.ValidationError("Meta field must be valid JSON")
        
        return meta

    def clean_slab_structure(self):
        """Validate slab structure."""
        slab = self.cleaned_data.get('slab_structure')
        if not slab:
            return None
        
        # Just return the text as is
        return slab


class PaymentForm(forms.ModelForm):
    """Form for creating and editing payments."""
    class Meta:
        model = Payment
        fields = [
            'payment_type',
            'amount',
            'currency',
            'status',
            # 'due_date', # Removed due_date
            'paid_date',
            'payment_reference',
            'payment_method',
            'notes'
        ]
        widgets = {
            'payment_type': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'currency': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 3}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            # 'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}), # Removed due_date
            'paid_date': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}), # Changed to DateTimeInput
            'payment_reference': forms.TextInput(attrs={'class': 'form-control'}),
            'payment_method': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
