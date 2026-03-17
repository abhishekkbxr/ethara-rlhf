from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from core.models import VideoDelivery
from core.forms import VideoDeliveryForm

# Video Delivery views (Moved from core/views.py)
def video_delivery_create(request):
    """Create a new video delivery."""
    if request.method == 'POST':
        form = VideoDeliveryForm(request.POST)
        if form.is_valid():
            video_delivery = form.save()
            messages.success(request, "Video delivery created successfully")
            # Assuming the redirect should still go to settings page based on original code
            return redirect('core:settings')
    else:
        form = VideoDeliveryForm()

    # Assuming template path is relative to the main templates directory
    return render(request, 'video_delivery/new.html', {'form': form})


def video_delivery_edit(request, video_delivery_id):
    """Edit an existing video delivery."""
    video_delivery = get_object_or_404(VideoDelivery, id=video_delivery_id)

    if request.method == 'POST':
        form = VideoDeliveryForm(request.POST, instance=video_delivery)
        if form.is_valid():
            form.save()
            messages.success(request, "Video delivery updated successfully")
            return redirect('core:settings')
    else:
        form = VideoDeliveryForm(instance=video_delivery)

    # Assuming template path is relative to the main templates directory
    return render(request, 'video_delivery/edit.html', {'form': form, 'video_delivery': video_delivery})


def video_delivery_delete(request, video_delivery_id):
    """Delete a video delivery."""
    video_delivery = get_object_or_404(VideoDelivery, id=video_delivery_id)

    if request.method == 'POST':
        video_delivery.delete()
        messages.success(request, "Video delivery deleted successfully")
        return redirect('core:settings')

    # Assuming template path is relative to the main templates directory
    return render(request, 'video_delivery/delete.html', {'video_delivery': video_delivery})
