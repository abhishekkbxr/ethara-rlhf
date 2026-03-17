import logging
from core.models import Settings
from core.utils.email_extractor import extract_emails

logger = logging.getLogger(__name__)


def check_early_eligibility(channel_data, settings_obj):
    """Check eligibility based on basic channel stats (subscribers, country)."""
    try:
        channel_id = channel_data.get('id', 'Unknown ID')
        stats = channel_data.get('statistics', {})
        snippet = channel_data.get('snippet', {})

        # Initialize banned_details with None
        banned_details = None

        # Check country
        channel_country = snippet.get('country')
        if channel_country and settings_obj.banned_countries:
            banned_list = {c.strip().upper() for c in settings_obj.banned_countries.split(',') if c.strip()}
            if channel_country.upper() in banned_list:
                logger.info(f"Channel {channel_id} rejected early: Banned country ({channel_country})")
                return False, "Banned country"

        # Check subscriber count
        subscriber_count = int(stats.get('subscriberCount', 0))
        min_subs = settings_obj.min_subscriber_count
        if subscriber_count < min_subs:
            logger.info(f"Channel {channel_id} rejected early: Insufficient subscribers ({subscriber_count} < {min_subs})")
            return False, "Lesser subscriber count"

        return True, None # Eligible based on early checks

    except Exception as e:
        logger.error(f"Error in early eligibility check for channel data: {channel_data}: {str(e)}", exc_info=True)
        # Default to potentially eligible if check fails, let full check decide
        return True, "Error during early check"


def check_full_eligibility(channel_details, settings_obj):
    """Perform full eligibility check using all details including video stats."""
    try:
        # Use the dedicated method on the Settings model
        is_eligible, reason = settings_obj.is_channel_eligible(
            channel_country=channel_details.get('channel_country'),
            median_views=channel_details.get('median_views', 0),
            comments_views_ratio=channel_details.get('comments_views_ratio', 0.0),
            subscriber_count=channel_details.get('subscriber_count', 0),
            videos_count_last_month=channel_details.get('videos_count_last_month', 0)
        )
        
        # If channel is eligible, try to extract email from description
        if is_eligible:
            channel_description = channel_details.get('channel_description', '')
            email = extract_emails(channel_description)
            
            # Update channel details with email if found
            if email:
                channel_details['channel_email'] = email
                channel_details['email_status'] = 'Available'
            else:
                # Only set to 'Not found' if we actually checked for an email
                channel_details['email_status'] = 'Not found'
                channel_details['channel_email'] = None
        
        if not is_eligible:
            logger.info(f"Channel {channel_details.get('channel_id', 'Unknown ID')} failed full eligibility: {reason}")
        return is_eligible, reason
    except Exception as e:
        logger.error(f"Error in full eligibility check for channel {channel_details.get('channel_id', 'Unknown ID')}: {str(e)}", exc_info=True)
        return False, "Error during full eligibility check"
