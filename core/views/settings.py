from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from core.company_scope import scoped_queryset
from core.forms import SettingsForm, YouTubeApiKeyForm, WhitelistedUserForm
from core.models import Settings as CoreSettings, YouTubeApiKey, WhitelistedUser

@login_required
def settings(request):
    """View and edit application settings."""
    settings_obj = CoreSettings.get_current()

    # Initialize forms
    general_form = SettingsForm(instance=settings_obj)
    api_key_form = YouTubeApiKeyForm() # For modal
    user_form = WhitelistedUserForm()   # For modal
    # xai_form = XAISettingsForm(instance=...) # If xAI settings are separate

    if request.method == 'POST':
        # This view will only handle the General Settings form submission
        # API Key, Whitelisted User, and xAI submissions should ideally
        # be handled by separate views linked from the modals/tabs.
        # Check if the submitted form is the general settings form (e.g., check button name or hidden field)
        if 'save_general_settings' in request.POST: # Assuming a button name="save_general_settings"
            general_form = SettingsForm(request.POST, instance=settings_obj)
            if general_form.is_valid():
                general_form.save()
                messages.success(request, "General settings updated successfully.")
                # Redirect to prevent form resubmission
                return redirect('core:settings')
            else:
                # If form is invalid, errors will be displayed by the template
                messages.error(request, "Please correct the errors in the General Settings form.")
        # Add elif blocks here if this view were to handle other form submissions
        # elif 'add_api_key' in request.POST: ...
        # elif 'add_whitelisted_user' in request.POST: ...

    # GET request or POST with form errors: Prepare context for rendering
    api_keys = scoped_queryset(YouTubeApiKey.objects.all(), request)
    whitelisted_users = WhitelistedUser.objects.all()
    # Fetch xAI settings if needed for xai_form

    context = {
        'general_form': general_form, # Pass the initialized or invalid form
        'api_keys': api_keys,
        'whitelisted_users': whitelisted_users,
        'api_key_form': api_key_form, # Pass empty form for modal
        'user_form': user_form,       # Pass empty form for modal
        # 'xai_form': xai_form, # Pass initialized xAI form if applicable
    }
    return render(request, 'settings.html', context)
