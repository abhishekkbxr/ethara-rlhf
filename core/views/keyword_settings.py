import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from django.urls import reverse_lazy, reverse
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST

from core.models import SystemSettings, ActivityLog
from core.services.youtube_service import YouTubeService

LANGUAGE_CHOICES = [
    ('en', 'English'),
    ('es', 'Spanish'),
    ('fr', 'French'),
    ('de', 'German'),
    ('pt', 'Portuguese'),
    ('it', 'Italian'),
    ('nl', 'Dutch'),
    ('ar', 'Arabic'),
    ('ru', 'Russian'),
    ('ja', 'Japanese'),
    ('ko', 'Korean'),
    ('hi', 'Hindi'),
    ('ta', 'Tamil'),
    ('te', 'Telugu'),
    ('ml', 'Malayalam'),
    ('kn', 'Kannada'),
    ('vi', 'Vietnamese'),
]

class SystemSettingsListView(LoginRequiredMixin, ListView):
    model = SystemSettings
    template_name = 'keywords/settings.html'
    context_object_name = 'settings_list'
    
    def get_queryset(self):
        return SystemSettings.objects.all().order_by('language')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['language_choices'] = LANGUAGE_CHOICES
        
        # Add languages that don't have settings yet
        existing_languages = [s.language for s in context['settings_list']]
        context['available_languages'] = [lang for lang, name in LANGUAGE_CHOICES 
                                          if lang not in existing_languages]
        
        return context

@login_required
def add_system_settings(request):
    if request.method == 'POST':
        language = request.POST.get('language')
        days = request.POST.getlist('days[]', [90])  # Default to [90] if no days selected
        max_results = int(request.POST.get('max_results', 80))
        regions = request.POST.getlist('regions[]', [])
        
        if not language:
            messages.error(request, "Language is required")
            return redirect('core:system_settings')
        
        # Check if settings already exist for this language
        if SystemSettings.objects.filter(language=language).exists():
            messages.error(request, f"Settings for {language} already exist. Please edit existing settings.")
            return redirect('core:system_settings')
        
        # Convert days to integers
        try:
            days = [int(day) for day in days]
        except ValueError:
            days = [90]
        
        # Create new settings
        settings = SystemSettings.objects.create(
            language=language,
            regions=regions,
            days=days,
            max_results=max_results
        )
        
        # Log activity
        ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SETTINGS,
            title=f"Added system settings for {language}",
            details={
                'language': language,
                'regions': regions,
                'days': days,
                'max_results': max_results
            }
        ).mark_success()
        
        messages.success(request, f"Settings for {language} added successfully")
        return redirect('core:system_settings')
    
    # GET request displays settings list (handled by ListView)
    return redirect('core:system_settings')

@login_required
def edit_system_settings(request, pk):
    settings = get_object_or_404(SystemSettings, pk=pk)
    
    if request.method == 'POST':
        days = request.POST.getlist('days[]', [90])  # Default to [90] if no days selected
        max_results = int(request.POST.get('max_results', 80))
        regions = request.POST.getlist('regions[]', [])
        
        # Convert days to integers
        try:
            days = [int(day) for day in days]
        except ValueError:
            days = [90]
        
        # Update settings
        settings.regions = regions
        settings.days = days
        settings.max_results = max_results
        settings.save()
        
        # Log activity
        ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SETTINGS,
            title=f"Updated system settings for {settings.language}",
            details={
                'language': settings.language,
                'regions': regions,
                'days': days,
                'max_results': max_results
            }
        ).mark_success()
        
        messages.success(request, f"Settings for {settings.language} updated successfully")
        return redirect('core:system_settings')
    
    # GET request displays the edit form
    lang_name = dict(LANGUAGE_CHOICES).get(settings.language, settings.language)
    
    return render(request, 'keywords/settings_edit.html', {
        'settings': settings,
        'language_name': lang_name,
        'regions': json.dumps(settings.regions),
        'all_regions': YouTubeService.get_all_regions(),
        'language_regions': YouTubeService.get_regions_for_language(settings.language)
    })

@login_required
def delete_system_settings(request, pk):
    settings = get_object_or_404(SystemSettings, pk=pk)
    language = settings.language
    
    if request.method == 'POST':
        # Log activity before deleting
        ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SETTINGS,
            title=f"Deleted system settings for {language}",
            details={'language': language}
        ).mark_success()
        
        settings.delete()
        messages.success(request, f"Settings for {language} deleted successfully")
    
    return redirect('core:system_settings')

@login_required
def get_regions_for_language(request, language_code):
    """
    API endpoint to get available regions for a language.
    """
    regions = YouTubeService.get_regions_for_language(language_code)
    return JsonResponse(regions, safe=False) 
