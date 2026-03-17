from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required # Assuming these views require login

from core.forms import WhitelistedUserForm
from core.models import WhitelistedUser

@login_required
def whitelisted_users(request):
    """List all whitelisted users."""
    users = WhitelistedUser.objects.all()
    # Assuming a template exists at 'whitelisted_users/list.html' within the core app's templates
    return render(request, 'whitelisted_users/list.html', {'users': users})

@login_required
def whitelisted_user_create(request):
    """Create a new whitelisted user."""
    if request.method == 'POST':
        form = WhitelistedUserForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            # Ensure request.user is available and has an email attribute
            if hasattr(request.user, 'email') and request.user.email:
                 user.added_by = request.user.email
            else:
                 # Handle cases where user might not have email or is anonymous
                 # Maybe set a default or log a warning
                 user.added_by = 'system' # Or some default placeholder
            user.save()

            messages.success(request, f"Whitelisted user '{user.email}' created successfully")
            # Assuming the URL name is 'core:whitelisted_users'
            return redirect('core:whitelisted_users')
    else:
        form = WhitelistedUserForm()

    # Assuming a template exists at 'whitelisted_users/new.html'
    return render(request, 'whitelisted_users/new.html', {'form': form})

@login_required
def whitelisted_user_edit(request, user_id):
    """Edit an existing whitelisted user."""
    whitelisted_user = get_object_or_404(WhitelistedUser, id=user_id)

    if request.method == 'POST':
        form = WhitelistedUserForm(request.POST, instance=whitelisted_user)
        if form.is_valid():
            form.save()

            messages.success(request, f"Whitelisted user '{whitelisted_user.email}' updated successfully")
            return redirect('core:whitelisted_users')
    else:
        form = WhitelistedUserForm(instance=whitelisted_user)

    # Assuming a template exists at 'whitelisted_users/edit.html'
    return render(request, 'whitelisted_users/edit.html', {'form': form, 'whitelisted_user': whitelisted_user})

@login_required
def whitelisted_user_delete(request, user_id):
    """Delete a whitelisted user."""
    whitelisted_user = get_object_or_404(WhitelistedUser, id=user_id)

    if request.method == 'POST':
        email = whitelisted_user.email
        whitelisted_user.delete()

        messages.success(request, f"Whitelisted user '{email}' deleted successfully")
        return redirect('core:whitelisted_users')

    # Assuming a template exists at 'whitelisted_users/delete.html'
    return render(request, 'whitelisted_users/delete.html', {'whitelisted_user': whitelisted_user})
