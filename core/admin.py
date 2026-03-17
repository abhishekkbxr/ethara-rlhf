from django.contrib import admin
from django.utils import timezone
from core.company_context import get_or_create_clipwise_company
from .models import (
    WhitelistedUser, Company, CompanyMembership, Settings, ActivityLog, SearchLog, SearchResult,
    Campaign, CampaignChannel, VideoDelivery, Deal, Video, YouTubeApiKey, Payment,
    Keyword, KeywordGroup, KeywordExecution, SystemSettings, Tag
)


@admin.register(WhitelistedUser)
class WhitelistedUserAdmin(admin.ModelAdmin):
    list_display = ('email', 'added_by', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('email', 'added_by')
    ordering = ('-created_at',)


class CompanyMembershipInline(admin.TabularInline):
    model = CompanyMembership
    extra = 0
    fields = ('user', 'role', 'is_active', 'invited_by', 'joined_at')
    readonly_fields = ('joined_at',)
    autocomplete_fields = ('user', 'invited_by')
    show_change_link = True


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'slug', 'status', 'is_active', 'created_by', 'approved_by', 'approved_at', 'created_at')
    list_filter = ('status', 'is_active', 'created_at', 'approved_at')
    search_fields = ('name', 'slug')
    ordering = ('-created_at',)
    readonly_fields = ('created_at', 'updated_at', 'approved_at')
    autocomplete_fields = ('created_by', 'approved_by')
    prepopulated_fields = {'slug': ('name',)}
    list_select_related = ('created_by', 'approved_by')
    inlines = [CompanyMembershipInline]
    actions = ('approve_companies', 'reject_companies')

    @admin.action(description='Approve selected companies')
    def approve_companies(self, request, queryset):
        updated = queryset.update(
            status=Company.STATUS_APPROVED,
            approved_by=request.user,
            approved_at=timezone.now(),
            is_active=True,
        )
        self.message_user(request, f"{updated} compan{'y' if updated == 1 else 'ies'} approved.")

    @admin.action(description='Reject selected companies')
    def reject_companies(self, request, queryset):
        updated = queryset.update(
            status=Company.STATUS_REJECTED,
            approved_by=request.user,
            approved_at=timezone.now(),
            is_active=False,
        )
        self.message_user(request, f"{updated} compan{'y' if updated == 1 else 'ies'} rejected.")


@admin.register(CompanyMembership)
class CompanyMembershipAdmin(admin.ModelAdmin):
    list_display = ('id', 'company', 'user', 'role', 'is_active', 'invited_by', 'joined_at')
    list_filter = ('role', 'is_active', 'joined_at', 'company')
    search_fields = ('company__name', 'user__username', 'user__email')
    ordering = ('-joined_at',)
    readonly_fields = ('joined_at', 'updated_at')
    autocomplete_fields = ('company', 'user', 'invited_by')
    list_select_related = ('company', 'user', 'invited_by')

@admin.register(Settings)
class SettingsAdmin(admin.ModelAdmin):
    list_display = ('id', 'platform', 'min_subscriber_count', 'min_median_views', 'min_comments_views_ratio', 'updated_at')
    fieldsets = (
        (None, {
            'fields': ('platform', 'min_subscriber_count', 'min_median_views', 'min_comments_views_ratio', 'min_videos_last_month')
        }),
        ('Advanced', {
            'fields': ('banned_countries', 'stats_months_lookback'),
            'classes': ('collapse',),
        }),
    )


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('batch_id', 'user', 'activity_type', 'title', 'status', 'timestamp')
    list_filter = ('activity_type', 'status', 'timestamp')
    search_fields = ('title', 'error_message')
    readonly_fields = ('batch_id', 'timestamp')
    ordering = ('-timestamp',)


@admin.register(SearchLog)
class SearchLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'batch_id', 'log_type', 'channel_id', 'timestamp')
    list_filter = ('log_type', 'timestamp')
    search_fields = ('batch_id', 'channel_id', 'log_message')
    readonly_fields = ('id', 'timestamp')
    ordering = ('-timestamp',)


@admin.register(SearchResult)
class SearchResultAdmin(admin.ModelAdmin):
    list_display = ('id', 'channel_name', 'channel_id', 'company', 'subscriber_count', 'median_views', 'is_eligible', 'is_relevant')
    list_filter = ('company', 'is_eligible', 'is_relevant', 'channel_language', 'channel_country', 'search_date')
    search_fields = ('channel_name', 'channel_id', 'keyword')
    readonly_fields = ('id', 'search_date', 'updated_at')
    ordering = ('-search_date',)
    fieldsets = (
        ('Basic Info', {
            'fields': ('keyword', 'region', 'published_after', 'batch_id')
        }),
        ('Channel Info', {
            'fields': ('channel_id', 'channel_name', 'channel_country', 'channel_language', 'channel_custom_url', 
                      'subscriber_count', 'channel_email', 'email_status')
        }),
        ('Video Stats', {
            'fields': ('videos_count_last_month', 'avg_views_last_month', 'max_views', 'median_views', 
                      'p90_views', 'p30_views', 'median_comments', 'comments_views_ratio')
        }),
        ('Sample Video', {
            'fields': ('video_id', 'video_title', 'video_published_at'),
            'classes': ('collapse',),
        }),
        ('Eligibility', {
            'fields': ('is_eligible', 'ineligible_reason')
        }),
        ('Relevance', {
            'fields': ('is_relevant', 'relevant_category', 'not_relevant_reason')
        }),
        ('Metadata', {
            'fields': ('meta', 'search_date', 'data_refreshed_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'company', 'owner', 'created_at')
    list_filter = ('company', 'created_at',)
    search_fields = ('name', 'description', 'instantly_campaign_id')
    ordering = ('-created_at',)


# Removed DealInline as it's incorrectly placed here due to FK direction

@admin.register(CampaignChannel)
class CampaignChannelAdmin(admin.ModelAdmin):
    list_display = ('id', 'campaign', 'search_result', 'stage', 'deal', 'payment', 'video_delivery', 'created_at') 
    list_filter = ('stage', 'created_at', 'campaign') 
    search_fields = ('campaign__name', 'search_result__channel_name', 'search_result__channel_id', 'payment__id')
    ordering = ('-created_at',)


@admin.register(VideoDelivery)
class VideoDeliveryAdmin(admin.ModelAdmin):
    list_display = ('id', 'delivery_type', 'duration_seconds', 'created_at')
    list_filter = ('delivery_type', 'created_at')
    search_fields = ('talking_points', 'requirements', 'video_performance_remarks')
    ordering = ('-created_at',)


@admin.register(Deal)
class DealAdmin(admin.ModelAdmin):
    list_display = ['id', 'deal_type', 'guaranteed_amount', 'status', 'deal_stage', 'created_at']
    list_filter = ['deal_type', 'status', 'deal_stage']
    search_fields = ['id', 'deal_type', 'status', 'deal_stage']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ['id', 'payment_type', 'amount', 'currency', 'status', 'paid_date', 'extra_paid_amount', 'extra_amount_paid_date']
    list_filter = ['payment_type', 'status', 'currency', 'paid_date', 'extra_amount_paid_date']
    search_fields = ['id', 'payment_reference', 'payment_method', 'bank_details', 'extra_payment_remarks'] # Removed campaign_channel searches
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = ('video_id', 'channel_id', 'title', 'published_at', 'views', 'comments')
    list_filter = ('published_at',)
    search_fields = ('video_id', 'channel_id', 'title')
    ordering = ('-published_at',)


@admin.register(YouTubeApiKey)
class YouTubeApiKeyAdmin(admin.ModelAdmin):
    list_display = ('id', 'company', 'key', 'added_by', 'language', 'is_active', 'is_available', 'is_valid', 'last_validated', 'created_at')
    list_filter = ('company', 'is_active', 'is_available', 'is_valid', 'language', 'created_at')
    search_fields = ('key', 'added_by', 'language')
    ordering = ('-created_at',)
    readonly_fields = ('identifier', 'validation_error', 'last_validated')
    autocomplete_fields = ('company',)
    list_select_related = ('company',)

    def save_model(self, request, obj, form, change):
        """
        Platform admins can seed keys for any company in admin.
        If no company is chosen, default to Clipwise.
        """
        if obj.company_id is None:
            obj.company = get_or_create_clipwise_company()
        if not obj.added_by and request.user and request.user.is_authenticated:
            obj.added_by = request.user.email or "admin"
        super().save_model(request, obj, form, change)


@admin.register(KeywordGroup)
class KeywordGroupAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'company', 'owner', 'created_at', 'keyword_count')
    list_filter = ('company', 'created_at', 'owner')
    search_fields = ('name', 'description')
    ordering = ('-created_at',)
    readonly_fields = ('created_at', 'updated_at')

    def keyword_count(self, obj):
        return obj.keywords.count()
    keyword_count.short_description = 'Keyword Count'


@admin.register(Keyword)
class KeywordAdmin(admin.ModelAdmin):
    list_display = ('id', 'phrase', 'company', 'platform', 'language', 'status', 'processing_status', 'group', 'use_case', 'owner', 'last_run', 'created_at')
    list_filter = ('company', 'status', 'processing_status', 'platform', 'language', 'created_at', 'last_run', 'group')
    search_fields = ('phrase', 'use_case', 'owner__username', 'group__name')
    ordering = ('-updated_at',)
    readonly_fields = ('created_at', 'updated_at', 'last_run', 'last_error_at')
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('phrase', 'use_case', 'group', 'owner')
        }),
        ('Search Configuration', {
            'fields': ('platform', 'language', 'regions', 'max_results', 'days_before')
        }),
        ('Status', {
            'fields': ('status', 'processing_status', 'is_processing')
        }),
        ('Error Information', {
            'fields': ('error_message', 'last_error_at'),
            'classes': ('collapse',),
        }),
        ('Timestamps', {
            'fields': ('last_run', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('group', 'owner')


@admin.register(KeywordExecution)
class KeywordExecutionAdmin(admin.ModelAdmin):
    list_display = ('id', 'keyword', 'status', 'started_at', 'completed_at', 'results_count', 'task_id')
    list_filter = ('status', 'started_at', 'completed_at')
    search_fields = ('keyword__phrase', 'task_id', 'error_message')
    ordering = ('-started_at',)
    readonly_fields = ('task_id', 'started_at', 'completed_at')
    
    fieldsets = (
        ('Execution Info', {
            'fields': ('keyword', 'task_id', 'status')
        }),
        ('Timing', {
            'fields': ('started_at', 'completed_at')
        }),
        ('Results', {
            'fields': ('results_count', 'error_message')
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('keyword')


@admin.register(SystemSettings)
class SystemSettingsAdmin(admin.ModelAdmin):
    list_display = ('id', 'language', 'display_regions', 'display_days', 'max_results', 'created_at')
    list_filter = ('language', 'created_at')
    search_fields = ('language',)
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)
    
    fieldsets = (
        ('Basic Settings', {
            'fields': ('language', 'regions', 'days', 'max_results')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    def display_regions(self, obj):
        if obj.regions:
            return ', '.join(obj.regions[:3]) + ('...' if len(obj.regions) > 3 else '')
        return 'No regions'
    display_regions.short_description = 'Regions'

    def display_days(self, obj):
        if obj.days:
            return ', '.join(map(str, obj.days))
        return 'No days set'
    display_days.short_description = 'Search Days'


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ('id', 'display_tags', 'group', 'created_at')
    list_filter = ('group', 'created_at')
    search_fields = ('tags', 'group')
    ordering = ('-created_at',)
    readonly_fields = ('created_at',)
    
    def display_tags(self, obj):
        if obj.tags:
            return ', '.join(obj.tags[:5]) + ('...' if len(obj.tags) > 5 else '')
        return 'No tags'
    display_tags.short_description = 'Tags'
