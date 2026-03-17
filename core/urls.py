from django.urls import path
from django.contrib.auth.decorators import login_required

# Import views using the standardized grouped format
from core.views.dashboard import (dashboard, dashboard_presence_ping)
from core.views.activity_logs import (
    activity_details_json, activity_page, activity_log_detail # Removed activity_logs
)
from core.views.logs import (view_search_logs) # Added import for the new view
from core.views.search import (
    search, search_results
)
from core.views.channels import (
    channels_list, channel_detail, refresh_channel, update_channel_email,
    channel_details_json, channel_update_json, refresh_all_channels, export_channels,
    add_tags, refresh_tags, refresh_category, get_campaign_channel_data_json,
    update_campaign_channel_section, update_relevance_text, refresh_language # Added refresh_category import
)
from core.views.settings import (settings)
from core.views.api_keys import (
    api_keys, api_key_edit, api_key_delete # Removed api_key_create
)
from core.views.video_delivery import (
    video_delivery_create, video_delivery_edit, video_delivery_delete
)
from core.views.whitelisted_users import (
    whitelisted_users, whitelisted_user_create, whitelisted_user_edit, whitelisted_user_delete
)
from core.views.upload import (upload)
from core.views.campaigns import (
    campaigns_list, campaign_create, campaign_detail, campaign_edit, campaign_delete,
    add_channel_to_campaign, remove_channel_from_campaign, update_campaign_channel
)
from core.views.deals import (
    deal_create, deal_edit, deal_delete
)
# Add keyword manager views import
from core.views.keywords import (
    keyword_manager, get_regions_for_language, get_keyword_details,
    update_keyword, delete_keyword, run_keyword, upload_keywords_csv, get_system_settings, save_system_settings
)
# Import the new view
from core.views import keyword_settings

app_name = 'core'

urlpatterns = [
    # Authentication URLs - REMOVED in favor of allauth
    # path('accounts/login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    # path('accounts/register/', register, name='register'),

    # Dashboard
    path('', login_required(search), name='dashboard'),
    path('dashboard/ping/', login_required(dashboard_presence_ping), name='dashboard_presence_ping'),

    # Search
    path('search/', login_required(search), name='search'),
    path('search/results/', login_required(search_results), name='search_results'),

    # Channels
    path('channels/', login_required(channels_list), name='channels_list'),
    path('channels/<int:channel_id>/', login_required(channel_detail), name='channel_detail'),
    path('channels/<int:channel_id>/refresh/', login_required(refresh_channel), name='refresh_channel'),
    path('channels/<int:channel_id>/update-email/', login_required(update_channel_email), name='update_channel_email'), # AJAX for table email update
    path('channels/<int:channel_id>/details/', login_required(channel_details_json), name='channel_details_json'), # AJAX GET for panel details
    path('channels/<int:channel_id>/update/', login_required(channel_update_json), name='channel_update_json'), # AJAX POST for panel save
    path('channels/<int:channel_id>/update-relevance-text/', login_required(update_relevance_text), name='update_relevance_text'),
    path('channels/<int:channel_pk>/campaign-channel/<int:campaign_channel_pk>/update-section/', login_required(update_campaign_channel_section), name='update_campaign_channel_section'), # New URL for accordion updates
    path('channels/refresh-all/', login_required(refresh_all_channels), name='refresh_all_channels'),
    path('channels/refresh-language/', login_required(refresh_language), name='refresh_language'),  # Add the new URL pattern
    path('channels/refresh-category/', login_required(refresh_category), name='refresh_category'),  # Add the new URL pattern
    path('channels/refresh-tags/', login_required(refresh_tags), name='refresh_tags'),  # Add the new URL pattern
    path('channels/export/', login_required(export_channels), name='export_channels'),
    path('channels/add-tags/', login_required(add_tags), name='add_tags'),  # Add the new URL pattern
    path('channels/campaign-channel/<int:campaign_channel_id>/data/', login_required(get_campaign_channel_data_json), name='get_campaign_channel_data_json'),

    # Keyword Manager
    path('keywords/', login_required(keyword_manager), name='keyword_manager'),
    path('keywords/<int:keyword_id>/details/', login_required(get_keyword_details), name='get_keyword_details'),
    path('keywords/<int:keyword_id>/update/', login_required(update_keyword), name='update_keyword'),
    path('keywords/<int:keyword_id>/delete/', login_required(delete_keyword), name='delete_keyword'),
    path('keywords/<int:keyword_id>/run/', login_required(run_keyword), name='run_keyword'),
    path('keywords/upload-csv/', login_required(upload_keywords_csv), name='upload_keywords_csv'),
    path('regions-for-language/<str:language_code>/', login_required(get_regions_for_language), name='get_regions_for_language'),
    path('keywords/system-settings/<str:language_code>/', get_system_settings, name='get_system_settings'),
    path('keywords/save-system-settings/', save_system_settings, name='save_system_settings'),

    # Campaigns
    path('campaigns/', login_required(campaigns_list), name='campaigns_list'),
    path('campaigns/new/', login_required(campaign_create), name='campaign_create'),
    path('campaigns/<int:campaign_id>/', login_required(campaign_detail), name='campaign_detail'),
    path('campaigns/<int:campaign_id>/edit/', login_required(campaign_edit), name='campaign_edit'),
    path('campaigns/<int:campaign_id>/delete/', login_required(campaign_delete), name='campaign_delete'),

    # Campaign Channels
    path('campaigns/<int:campaign_id>/channels/<int:channel_id>/add/',
         login_required(add_channel_to_campaign), name='add_channel_to_campaign'),
    path('campaigns/<int:campaign_id>/channels/<int:channel_id>/remove/',
         login_required(remove_channel_from_campaign), name='remove_channel_from_campaign'),
    path('campaigns/<int:campaign_id>/channels/<int:channel_id>/update/',
         login_required(update_campaign_channel), name='update_campaign_channel'),

    # Deals
    path('campaign-channels/<int:campaign_channel_id>/deals/new/',
         login_required(deal_create), name='deal_create'),
    path('deals/<int:deal_id>/edit/', login_required(deal_edit), name='deal_edit'),
    path('deals/<int:deal_id>/delete/', login_required(deal_delete), name='deal_delete'),

    # Video Delivery - Note: References need to be updated here as well
    path('video-deliveries/new/', login_required(video_delivery_create), name='video_delivery_create'),
    path('video-deliveries/<int:video_delivery_id>/edit/',
         login_required(video_delivery_edit), name='video_delivery_edit'),
    path('video-deliveries/<int:video_delivery_id>/delete/',
         login_required(video_delivery_delete), name='video_delivery_delete'),

    # Settings
    path('settings/', login_required(settings), name='settings'),

    # API Keys
    path('api-keys/', login_required(api_keys), name='api_keys'), # Handles both list and create now
    # path('api-keys/new/', login_required(api_key_create), name='api_key_create'), # Removed
    path('api-keys/<int:key_id>/edit/', login_required(api_key_edit), name='api_key_edit'),
    path('api-keys/<int:key_id>/delete/', login_required(api_key_delete), name='api_key_delete'),

    # Whitelisted Users
    path('whitelisted-users/', login_required(whitelisted_users), name='whitelisted_users'),
    path('whitelisted-users/new/',
         login_required(whitelisted_user_create), name='whitelisted_user_create'),
    path('whitelisted-users/<int:user_id>/edit/',
         login_required(whitelisted_user_edit), name='whitelisted_user_edit'),
    path('whitelisted-users/<int:user_id>/delete/',
         login_required(whitelisted_user_delete), name='whitelisted_user_delete'),

    # Activity Logs
    path('activity/', login_required(activity_page), name='activity_page'),
    path('activity/<str:batch_id>/details/', login_required(activity_details_json), name='activity_details_json'),
    path('logs/', login_required(view_search_logs), name='activity_logs'), # Changed view to view_search_logs
    #todo: ActivityLog.batch_id is a CharField (e.g. act_xxxxxxxx), but this route still enforces UUID.
    path('logs/<uuid:batch_id>/', login_required(activity_log_detail), name='activity_log_detail'),

    # Upload
    path('upload/', login_required(upload), name='upload'),

    # Keyword Settings
    path('keywords/settings/', keyword_settings.SystemSettingsListView.as_view(), name='system_settings'),
    path('keywords/settings/add/', keyword_settings.add_system_settings, name='add_system_settings'),
    path('keywords/settings/edit/<int:pk>/', keyword_settings.edit_system_settings, name='edit_system_settings'),
    path('keywords/settings/delete/<int:pk>/', keyword_settings.delete_system_settings, name='delete_system_settings'),
]
