from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone # Import timezone

from core.company_scope import assign_company_for_write, scoped_queryset
from core.forms import YouTubeApiKeyForm
from core.models import YouTubeApiKey
from core.services.youtube_service import validate_api_key # Import the validation function


@login_required
def api_keys(request):
    """List all YouTube API keys and handle creation."""
    if request.method == 'POST':
        form = YouTubeApiKeyForm(request.POST)
        if form.is_valid():
            try:
                api_key = form.save(commit=False)
                if request.user.is_authenticated:
                    api_key.added_by = request.user.email
                else:
                    api_key.added_by = 'anonymous' # Fallback, though @login_required should prevent
                assign_company_for_write(api_key, request, force=True)

                # Validate the API key
                is_valid, error_msg = validate_api_key(api_key.key)
                api_key.is_valid = is_valid
                api_key.validation_error = error_msg or ""
                api_key.last_validated = timezone.now()

                if is_valid:
                    api_key.save()
                    messages.success(request, f"API key added successfully.")
                    return redirect('core:api_keys')
                else:
                    messages.error(request, f"Invalid API key: {error_msg}")
            except Exception as e:
                messages.error(request, f"An unexpected error occurred: {str(e)}")
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        # GET request, create an empty form
        form = YouTubeApiKeyForm()

    # For both GET and POST (if validation fails), fetch existing keys and render the list page
    api_keys_list = scoped_queryset(YouTubeApiKey.objects.all(), request)
    return render(request, 'api_keys/list.html', {'api_keys': api_keys_list, 'form': form})

@login_required
def api_key_edit(request, key_id):
    """Edit an existing YouTube API key."""
    api_key = get_object_or_404(scoped_queryset(YouTubeApiKey.objects.all(), request), id=key_id)

    if request.method == 'POST':
        form = YouTubeApiKeyForm(request.POST, instance=api_key)
        if form.is_valid():
            try:
                updated_api_key = form.save(commit=False)
                
                # Validate the API key
                is_valid, error_msg = validate_api_key(updated_api_key.key)
                updated_api_key.is_valid = is_valid
                updated_api_key.validation_error = error_msg or ""
                updated_api_key.last_validated = timezone.now()
                
                if is_valid:
                    assign_company_for_write(updated_api_key, request, force=True)
                    updated_api_key.save()
                    messages.success(request, f"API key '{updated_api_key.id}' updated successfully.")
                    return redirect('core:api_keys')
                else:
                    messages.error(request, f"Invalid API key: {error_msg}")
            except Exception as e:
                messages.error(request, f"Error updating API key: {str(e)}")
    else:
        form = YouTubeApiKeyForm(instance=api_key)

    # Pass the key_id to the template context as well
    return render(request, 'api_keys/edit.html', {'form': form, 'api_key': api_key, 'key_id': key_id})

@login_required
def api_key_delete(request, key_id):
    """Delete a YouTube API key."""
    api_key = get_object_or_404(scoped_queryset(YouTubeApiKey.objects.all(), request), id=key_id)

    if request.method == 'POST':
        api_key_id_str = str(api_key.id) # Store id before deletion
        api_key.delete()

        messages.success(request, f"API key '{api_key_id_str}' deleted successfully")
        return redirect('core:api_keys')

    # Pass the key_id to the template context for the confirmation form
    return render(request, 'api_keys/delete.html', {'api_key': api_key, 'key_id': key_id})
