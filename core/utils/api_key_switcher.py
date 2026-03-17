import logging
import traceback
from datetime import timedelta
from django.conf import settings
from django.utils import timezone
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import time  # Add this import at the top if not already present

# Assuming models are in the parent directory's models.py
# Adjust the import path if your project structure is different
try:
    from core.models import YouTubeApiKey
except ImportError:
    # Fallback for potential different execution contexts if needed
    from core.models import YouTubeApiKey


logger = logging.getLogger(__name__)

_KEYWORD_SUCCESS_COUNTS = {}


def _scoped_api_key_queryset(company=None):
    """
    Keep switcher scoping aligned with model-level company fallback behavior.
    """
    return YouTubeApiKey._base_queryset(company=company)


def _get_active_key_any_state(language_code=None, company=None):
    queryset = _scoped_api_key_queryset(company=company).filter(is_active=True)
    if language_code:
        queryset = queryset.filter(language=language_code)
    return queryset.first()


def _get_active_key_for_context(language_code=None, company=None):
    if language_code:
        return YouTubeApiKey.get_active_key_for_language(language_code, company=company)
    return YouTubeApiKey.get_active_key(company=company)

def _consume_local_keyword_success_count(key_obj):
    if not key_obj or not key_obj.id:
        return 0
    return _KEYWORD_SUCCESS_COUNTS.pop(key_obj.id, 0)


def record_api_key_failure(key_obj, reason):
    if not key_obj:
        return
    meta = key_obj.meta or {}
    if reason:
        meta["reason_of_failure"] = reason
    meta["run_status"] = "fail"
    meta["keywords_success_count"] = _consume_local_keyword_success_count(key_obj)
    key_obj.meta = meta
    key_obj.save(update_fields=["meta", "updated_at"])


def record_api_key_success(key_obj):
    if not key_obj:
        return
    meta = key_obj.meta or {}
    meta["run_status"] = "success"
    meta["last_used_at"] = timezone.localtime(timezone.now()).isoformat()
    key_obj.meta = meta
    key_obj.save(update_fields=["meta", "updated_at"])


def record_api_key_keyword_success(key_obj, count=1):
    if not key_obj or not key_obj.id:
        return
    try:
        increment = int(count)
    except (TypeError, ValueError):
        increment = 1
    if increment <= 0:
        return
    _KEYWORD_SUCCESS_COUNTS[key_obj.id] = _KEYWORD_SUCCESS_COUNTS.get(key_obj.id, 0) + increment

# --- Standalone Validation Function ---
def validate_api_key(api_key_string):
    """
    Validates a YouTube API key string by making a lightweight API call.

    Args:
        api_key_string: The YouTube API key string to validate.

    Returns:
        tuple: (is_valid, error_message)
               is_valid (bool): True if the key is valid or quota exceeded, False otherwise.
               error_message (str): Error details if invalid, None otherwise.
    """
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
        validation_client.videoCategories().list(part='snippet', regionCode='US').execute()
        logger.debug(f"API key ending in ...{api_key_string[-4:]} validated successfully.")
        return True, None # Key is valid
    except HttpError as e:
        error_reason = getattr(e, 'reason', str(e))
        error_status = getattr(e.resp, 'status', 'Unknown')
        logger.warning(f"Validation failed for key ending ...{api_key_string[-4:]}: Status {error_status}, Reason: {error_reason}")
        if error_status == 403 and "quotaExceeded" in str(e):
            return True, "Quota Exceeded" # Still valid, just exhausted for now
        elif error_status == 403 and ("accessNotConfigured" in str(e) or "accessNotConfigured" in error_reason):
             return False, f"API Not Enabled (HTTP 403). Enable YouTube Data API v3 in Google Cloud Console."
        elif error_status == 400:
             return False, f"Invalid Key (HTTP 400: {error_reason})"
        else:
            return False, f"Validation Error (HTTP {error_status}: {error_reason})"
    except Exception as e:
        logger.error(f"Unexpected error validating key ending ...{api_key_string[-4:]}: {str(e)}", exc_info=True)
        return False, f"Unexpected Validation Error: {str(e)}"


def should_reset_keys(company=None):
    """
    Check if keys should be reset based on availability or last used date.
    """
    # Condition 1: Check if any keys are available
    if not _scoped_api_key_queryset(company=company).filter(is_available=True).exists():
        logger.warning("Reset condition met: No available API keys.")
        return True

    # Condition 2: Check if the active key's last use was before today
    active_key = YouTubeApiKey.get_active_key(company=company)
    if active_key and active_key.last_used_date:
        if active_key.last_used_date.date() < timezone.now().date():
            logger.warning(f"Reset condition met: Active key {active_key.id} last used on {active_key.last_used_date.date()}, which is before today.")
            return True
    elif active_key and not active_key.last_used_date:
         pass # Fresh key, no need to reset based on date

    return False


def switch_or_reset_keys_for_language(language_code, refresh_client_func, failure_reason=None, company=None):
    """
    Handle key switching/resetting for a specific language.
    """
    logger.warning(f"API Key for language '{language_code}' potentially exhausted. Attempting switch...")
    
    current_key = _get_active_key_any_state(language_code, company=company)
    record_api_key_failure(current_key, failure_reason)

    # Try to switch to next available key for this language
    next_key = YouTubeApiKey.switch_key_for_language(language_code, company=company)
    
    if next_key:
        logger.info(f"Switched to next available API Key: {next_key.id} for language '{language_code}'")
        try:
            if refresh_client_func and callable(refresh_client_func):
                refresh_client_func()
                logger.info(f"Successfully refreshed client with new API Key: {next_key.id}")
                return True
        except Exception as e:
            logger.error(f"Failed to refresh client after switching to key {next_key.id}: {e}")
            record_api_key_failure(next_key, f"Failed to refresh client: {e}")
            next_key.is_active = False
            next_key.save()
    
    # If no next key available, try to reset keys for this language
    logger.warning(f"No available keys to switch to for language '{language_code}'. Checking if reset is needed.")
    reset_key = YouTubeApiKey.reset_keys_for_language(language_code, company=company)
    
    if reset_key:
        logger.info(f"Reset and activated key {reset_key.id} for language '{language_code}'")
        try:
            if refresh_client_func and callable(refresh_client_func):
                refresh_client_func()
                return True
        except Exception as e:
            logger.error(f"Failed to refresh client after reset for language '{language_code}': {e}")
    
    logger.error(f"No valid API keys available for language '{language_code}' after switch/reset attempts.")
    return False


def get_active_api_key_string_for_language(language_code, refresh_client_func, company=None):
    """
    Gets the key string of the active and valid key for a specific language.
    """
    active_key_obj = YouTubeApiKey.get_active_key_for_language(language_code, company=company)
    
    # Validate if active key exists but needs re-validation
    if active_key_obj and (not active_key_obj.is_valid or 
                          not active_key_obj.last_validated or 
                          (timezone.now() - active_key_obj.last_validated > timedelta(hours=1))):
        logger.info(f"Re-validating active key {active_key_obj.id} for language '{language_code}'...")
        is_valid, error_msg = validate_api_key(active_key_obj.key)
        active_key_obj.is_valid = is_valid
        active_key_obj.validation_error = error_msg or ""
        active_key_obj.last_validated = timezone.now()
        active_key_obj.save()
        
        if not is_valid:
            logger.warning(f"Active key {active_key_obj.id} for language '{language_code}' failed validation: {error_msg}")
            record_api_key_failure(active_key_obj, error_msg)
            if switch_or_reset_keys_for_language(language_code, refresh_client_func, failure_reason=error_msg, company=company):
                active_key_obj = YouTubeApiKey.get_active_key_for_language(language_code, company=company)
            else:
                raise Exception(f"No valid API key available for language '{language_code}' after validation failure.")

    # If no active key, try to activate next available FOR THIS LANGUAGE ONLY
    if not active_key_obj:
        logger.warning(f"No active YouTube API key found for language '{language_code}'. Attempting language-specific activation.")
        next_key = YouTubeApiKey.get_next_available_key_for_language(language_code, company=company)
        if next_key:
            is_valid, error_msg = validate_api_key(next_key.key)
            next_key.is_valid = is_valid
            next_key.validation_error = error_msg or ""
            next_key.last_validated = timezone.now()

            if is_valid:
                next_key.is_active = True
                logger.info(f"Activated available valid key ID: {next_key.id} for language '{language_code}'")
            else:
                logger.error(f"Language-specific key {next_key.id} for language '{language_code}' failed validation: {error_msg}")
                record_api_key_failure(next_key, error_msg)

            next_key.save()
            active_key_obj = YouTubeApiKey.get_active_key_for_language(language_code, company=company)
        else:
            logger.error(f"No language-specific keys available for language '{language_code}'. Not falling back to general keys.")

    if not active_key_obj:
        raise Exception(f"No valid YouTube API key available for language '{language_code}'. Please add a valid API key specifically for this language.")

    return active_key_obj.key


def handle_api_error(error, operation, switcher_func, language_code=None, company=None):
    """
    Handle YouTube API errors after retries and switching attempts.
    
    Args:
        error: The API error (usually HttpError)
        operation: Description of the operation that was being performed
        switcher_func: Function to call for key switching
    
    Raises:
        Exception: With appropriate error message
    """
    if isinstance(error, HttpError):
        logger.error(f"Final API error during '{operation}' after retries: Status {error.resp.status}, Reason: {error.reason}")
        if error.resp.status == 403:
             if "quotaExceeded" in str(error):
                 # This means switching/reset failed if we reach here
                 error_msg = "YouTube API quota exceeded, and automatic key switching/reset failed. All keys may be exhausted or invalid."
                 logger.critical(error_msg) # Use critical level
                 raise Exception(error_msg)
             elif "keyInvalid" in str(error) or "forbidden" in error.reason.lower():
                 # Mark the current key as invalid permanently
                 active_key = _get_active_key_for_context(language_code=language_code, company=company)
                 if active_key:
                     logger.error(f"Marking key {active_key.id} as permanently invalid due to 403 Forbidden/Invalid error.")
                     active_key.is_valid = False
                     active_key.validation_error = f"Invalid Key (403 Forbidden/Invalid: {error.reason})"
                     active_key.is_active = False # Deactivate it
                     active_key.is_available = False # Make unavailable
                     active_key.save()
                     # Attempt to switch immediately after marking invalid
                     failure_reason = f"Invalid Key (403 Forbidden/Invalid: {error.reason})"
                     record_api_key_failure(active_key, failure_reason)
                     if switcher_func(failure_reason=failure_reason):
                         logger.info("Successfully switched to a new key after marking current one invalid.")
                         # Re-raise a temporary error to force retry with the new key on the *next* attempt
                         raise HttpError(error.resp, error.content, uri=error.uri) # Re-raise to trigger retry logic
                     else:
                         raise Exception(f"Access denied during '{operation}' and failed to switch to a valid key.")
                 else:
                      raise Exception(f"Access denied during '{operation}': {error.reason} (Could not identify active key to mark invalid)")
             else:
                 # Other 403 errors
                 raise Exception(f"Access denied during '{operation}': {error.reason}")
        elif error.resp.status == 400 and "invalid key" in error.reason.lower():
             # Handle 400 specifically indicating an invalid key
             active_key = _get_active_key_for_context(language_code=language_code, company=company)
             if active_key:
                 logger.error(f"Marking key {active_key.id} as permanently invalid due to 400 Bad Request (Invalid Key).")
                 active_key.is_valid = False
                 active_key.validation_error = f"Invalid Key (400 Bad Request: {error.reason})"
                 active_key.is_active = False
                 active_key.is_available = False
                 active_key.save()
                 failure_reason = f"Invalid Key (400 Bad Request: {error.reason})"
                 record_api_key_failure(active_key, failure_reason)
                 if switcher_func(failure_reason=failure_reason):
                     logger.info("Successfully switched to a new key after marking current one invalid (400).")
                     raise HttpError(error.resp, error.content, uri=error.uri) # Re-raise to trigger retry
                 else:
                     raise Exception(f"Invalid request during '{operation}' (invalid key) and failed to switch.")
             else:
                 raise Exception(f"Invalid request during '{operation}': {error.reason} (Could not identify active key)")
        elif error.resp.status == 404:
            raise Exception(f"Resource not found during '{operation}': {error.reason}")
        elif error.resp.status == 400:
            raise Exception(f"Invalid request during '{operation}': {error.reason}")
        else:
            raise Exception(f"YouTube API HTTP error ({error.resp.status}) during '{operation}': {error.reason}")
    else:
        logger.error(f"Final unexpected error during '{operation}' after retries: {str(error)}", exc_info=True)
        raise Exception(f"Unexpected error during '{operation}' after retries: {str(error)}")


def api_call_with_retry(
    api_call,
    operation_name,
    client,
    max_retries,
    api_quota_delay,
    switcher_func,
    language_code=None,
    company=None,
):
    """
    Execute API call with retry logic, rate limiting, key switching, and last_used_date update.
    
    Args:
        api_call: Function that makes the actual API call (usually a lambda)
        operation_name: Description of what's being done
        client: YouTube API client
        max_retries: Maximum number of retry attempts
        api_quota_delay: Base delay between retries
        switcher_func: Function to call for key switching when quota is exceeded
        language_code: Language code to identify which key to update (optional)
    
    Returns:
        Result of the successful API call
    
    Raises:
        Exception: When operation fails after all retries
    """
    if not client:
         logger.error("YouTube client not initialized before API call.")
         raise Exception("YouTube client not initialized.")

    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                logger.info(f"Retrying '{operation_name}', attempt {attempt + 1}/{max_retries + 1}")
                time.sleep(api_quota_delay * (2 ** (attempt - 1)))

            # --- Execute the actual API call ---
            result = api_call()

            # --- Success ---
            # Update last_used_date for the correct key based on language
            if language_code:
                current_active_key = YouTubeApiKey.get_active_key_for_language(language_code, company=company)
            else:
                current_active_key = YouTubeApiKey.get_active_key(company=company)
            
            if current_active_key:
                # Use update() for atomic operation
                YouTubeApiKey.objects.filter(id=current_active_key.id).update(last_used_date=timezone.now())
                logger.debug(f"Updated last_used_date for API key {current_active_key.id} (language: {language_code or 'general'})")

            return result

        except HttpError as e:
            logger.warning(f"API call '{operation_name}' (Attempt {attempt + 1}) failed with HttpError: {e.resp.status} - {e.reason}")
            # Check specifically for quota exceeded error
            if e.resp.status == 403 and "quotaExceeded" in str(e):
                logger.warning("Quota exceeded detected. Attempting key switch/reset.")
                # Attempt to switch key or reset if needed
                failure_reason = f"Quota Exceeded (HTTP 403: {e.reason})"
                if switcher_func(failure_reason=failure_reason):
                    logger.info("Key switch/reset successful. Continuing to next attempt for API call.")
                    # Key switched/reset, continue to the next attempt in the loop
                    continue
                else:
                    # Switching/reset failed, no usable keys left.
                    error_msg = "Quota exceeded, and failed to switch to a new key or reset keys. All keys might be exhausted."
                    logger.error(error_msg)
                    # Raise a specific, final exception - no more retries
                    raise Exception(error_msg) from e
            elif attempt == max_retries:
                # Max retries reached for *other* HttpErrors
                logger.error(f"Max retries reached for '{operation_name}' with HttpError {e.resp.status}. Raising final error.")
                # Call handle_api_error which will raise the final exception
                handle_api_error(
                    e,
                    operation_name,
                    switcher_func,
                    language_code=language_code,
                    company=company,
                )
            else:
                # For other HttpErrors before max retries, continue the loop to retry
                continue

        except Exception as e:
             # Handle non-HttpErrors (network issues, etc.)
            logger.error(f"API call '{operation_name}' (Attempt {attempt + 1}) failed with unexpected error: {str(e)}", exc_info=True)
            if attempt == max_retries:
                logger.error(f"Max retries reached for '{operation_name}' with unexpected error. Raising final error.")
                # Raise the final error after max retries
                raise Exception(f"Unexpected error during {operation_name} after {max_retries + 1} attempts") from e
            else:
                # Continue loop for retries on non-HttpErrors as well
                continue

    # This safeguard should ideally not be reached if exceptions are handled correctly above.
    raise Exception(f"Operation '{operation_name}' failed unexpectedly after {max_retries + 1} attempts.")


def switch_or_reset_keys(refresh_client_func, failure_reason=None, company=None):
    """
    Handle key switching/resetting for backward compatibility (non-language-specific).
    This is a wrapper around the language-specific function using a default language.
    """
    logger.warning("API Key potentially exhausted. Attempting switch...")
    
    current_key = _get_active_key_any_state(company=company)
    record_api_key_failure(current_key, failure_reason)

    if current_key:
        current_key.is_active = False
        current_key.is_available = False
        current_key.save()

    # Try to switch to next available key (company-scoped when provided)
    next_key = YouTubeApiKey.get_next_available_key(company=company)
    if next_key:
        next_key.is_active = True
        next_key.save(update_fields=["is_active", "updated_at"])
    
    if next_key:
        logger.info(f"Switched to next available API Key: {next_key.id}")
        try:
            if refresh_client_func and callable(refresh_client_func):
                refresh_client_func()
                logger.info(f"Successfully refreshed client with new API Key: {next_key.id}")
                return True
        except Exception as e:
            logger.error(f"Failed to refresh client after switching to key {next_key.id}: {e}")
            record_api_key_failure(next_key, f"Failed to refresh client: {e}")
            next_key.is_active = False
            next_key.save()
    
    # If no next key available, try to reset keys
    logger.warning("No available keys to switch to. Checking if reset is needed.")
    if should_reset_keys(company=company):
        reset_key = YouTubeApiKey.reset_keys(company=company)
        if reset_key:
            logger.info(f"Reset and activated key {reset_key.id}")
            try:
                if refresh_client_func and callable(refresh_client_func):
                    refresh_client_func()
                    return True
            except Exception as e:
                logger.error(f"Failed to refresh client after reset: {e}")
    
    logger.error("No valid API keys available after switch/reset attempts.")
    return False


def get_active_api_key_string(refresh_client_func, company=None):
    """
    Gets the key string of the active and valid key for backward compatibility (non-language-specific).
    """
    active_key_obj = YouTubeApiKey.get_active_key(company=company)
    
    # Validate if active key exists but needs re-validation
    if active_key_obj and (not active_key_obj.is_valid or 
                          not active_key_obj.last_validated or 
                          (timezone.now() - active_key_obj.last_validated > timedelta(hours=1))):
        logger.info(f"Re-validating active key {active_key_obj.id}...")
        is_valid, error_msg = validate_api_key(active_key_obj.key)
        active_key_obj.is_valid = is_valid
        active_key_obj.validation_error = error_msg or ""
        active_key_obj.last_validated = timezone.now()
        active_key_obj.save()
        
        if not is_valid:
            logger.warning(f"Active key {active_key_obj.id} failed validation: {error_msg}")
            record_api_key_failure(active_key_obj, error_msg)
            if switch_or_reset_keys(refresh_client_func, failure_reason=error_msg, company=company):
                active_key_obj = YouTubeApiKey.get_active_key(company=company)
            else:
                raise Exception("No valid API key available after validation failure.")

    # If no active key, try to activate next available
    if not active_key_obj:
        logger.warning("No active YouTube API key found. Attempting fallback activation.")
        next_key = YouTubeApiKey.get_next_available_key(company=company)
        if next_key:
            is_valid, error_msg = validate_api_key(next_key.key)
            next_key.is_valid = is_valid
            next_key.validation_error = error_msg or ""
            next_key.last_validated = timezone.now()

            if is_valid:
                next_key.is_active = True
                logger.info(f"Activated available valid key ID: {next_key.id}")
            else:
                logger.error(f"Fallback key {next_key.id} failed validation: {error_msg}")
                record_api_key_failure(next_key, error_msg)

            next_key.save()
            active_key_obj = YouTubeApiKey.get_active_key(company=company)

    if not active_key_obj:
        raise Exception("No valid YouTube API key available. Please add a valid API key.")

    return active_key_obj.key
