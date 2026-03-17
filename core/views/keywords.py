import csv
import io
import json
import logging
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy, reverse
from django.views.generic import (
    ListView, CreateView, UpdateView, DeleteView, DetailView, View
)
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_http_methods
from django.utils import timezone

from core.company_scope import assign_company_for_write, scoped_queryset
from core.company_context import CLIPWISE_COMPANY_SLUG
from core.models import Keyword, KeywordGroup, KeywordExecution, ActivityLog, SystemSettings, YouTubeApiKey
from core.forms import KeywordForm, KeywordGroupForm, KeywordImportForm # Assuming these forms exist or will be created
from core.services.keyword_manager_service import (
    get_keyword_manager_filter_metadata,
    get_keyword_manager_queryset,
)
# from ..tasks import execute_keyword_search, execute_keyword_group # Removed import causing error
from core.services.youtube_service import YouTubeService
from core.utils.api_key_switcher import record_api_key_keyword_success

logger = logging.getLogger(__name__)

# Use the comprehensive language choices from SearchForm for consistency
# Import SearchForm to access its choices
from core.forms import SearchForm

# Language choices for validation and display
LANGUAGE_CHOICES = SearchForm.LANGUAGE_CHOICES[1:] # Exclude the 'All Languages' option for validation


def _keyword_queryset(request):
    return scoped_queryset(Keyword.objects.all(), request)


def _keyword_group_queryset(request):
    return scoped_queryset(KeywordGroup.objects.all(), request)


def _get_or_create_keyword_group_for_request(request, group_name):
    """
    Create a company-safe keyword group.
    If global name uniqueness collides with another company, create a suffixed
    name for this company instead of failing CSV import rows.
    """
    if not group_name:
        return None

    existing = _keyword_group_queryset(request).filter(name=group_name).first()
    if existing:
        return existing

    group = KeywordGroup(name=group_name, owner=request.user)
    assign_company_for_write(group, request)

    try:
        with transaction.atomic():
            group.save()
        return group
    except IntegrityError:
        active_company = getattr(request, "active_company", None)
        suffix_base = f"{group_name} ({active_company.slug})" if active_company else f"{group_name} ({request.user.id})"
        suffix_base = suffix_base[:245]
        candidate = suffix_base
        counter = 1
        while KeywordGroup.objects.filter(name=candidate).exists():
            counter += 1
            candidate = f"{suffix_base[:240]} {counter}"[:255]
        group.name = candidate
        with transaction.atomic():
            group.save()
        return group


def get_language_code(language_name):
    """
    Convert language name to language code.
    Handles both language codes and full language names, case-insensitive.
    """
    # Create a mapping of language names (lowercase) to codes
    language_name_to_code = {
        'english': 'en',
        'spanish': 'es',
        'french': 'fr',
        'german': 'de',
        'italian': 'it',
        'portuguese': 'pt',
        'russian': 'ru',
        'japanese': 'ja',
        'korean': 'ko',
        'hindi': 'hi',
        'tamil': 'ta',
        'telugu': 'te',
        'malayalam': 'ml',
        'kannada': 'kn',
        'arabic': 'ar',
        'dutch': 'nl',
        'chinese': 'zh',
        'turkish': 'tr',
        'polish': 'pl',
        'vietnamese': 'vi',
        'thai': 'th',
        'indonesian': 'id',
    }
    
    # Also create a mapping for direct code matching
    language_code_to_code = {code: code for code, name in LANGUAGE_CHOICES}
    
    # Normalize the input
    normalized_input = language_name.lower().strip()
    
    # Check if it's already a valid language code
    if normalized_input in language_code_to_code:
        return normalized_input
    
    # Check if it's a language name that we can map
    if normalized_input in language_name_to_code:
        return language_name_to_code[normalized_input]
    
    # Default to English if we can't recognize the language
    return 'en'

class KeywordListView(LoginRequiredMixin, ListView):
    model = Keyword
    template_name = 'keywords/list.html'
    context_object_name = 'object_list'
    paginate_by = 20

    def get_queryset(self):
        queryset = scoped_queryset(super().get_queryset(), self.request).select_related('group').order_by('-updated_at')
        # Apply filters based on GET parameters
        group_id = self.request.GET.get('group')
        status = self.request.GET.get('status')
        language = self.request.GET.get('language')

        if group_id:
            queryset = queryset.filter(group_id=group_id)
        if status:
            queryset = queryset.filter(status=status)
        if language:
            queryset = queryset.filter(language=language)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['groups'] = _keyword_group_queryset(self.request).order_by('name')
        context['status_choices'] = Keyword.STATUS_CHOICES
        context['language_choices'] = LANGUAGE_CHOICES # Use defined choices
        # Add other context needed for filtering/display
        return context

class KeywordCreateView(LoginRequiredMixin, CreateView):
    model = Keyword
    form_class = KeywordForm # Assuming KeywordForm exists
    template_name = 'keywords/form.html'
    success_url = reverse_lazy('core:keyword_list')

    def form_valid(self, form):
        form.instance.owner = self.request.user
        assign_company_for_write(form.instance, self.request)
        messages.success(self.request, "Keyword created successfully.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = "Create New Keyword"
        return context

class KeywordUpdateView(LoginRequiredMixin, UpdateView):
    model = Keyword
    form_class = KeywordForm # Assuming KeywordForm exists
    template_name = 'keywords/form.html'
    success_url = reverse_lazy('core:keyword_list')

    def get_queryset(self):
        # Ensure users can only edit their own keywords if ownership is enforced
        # return super().get_queryset().filter(owner=self.request.user)
        return scoped_queryset(super().get_queryset(), self.request) # Or allow editing all if admin/permission based

    def form_valid(self, form):
        messages.success(self.request, "Keyword updated successfully.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = "Edit Keyword"
        return context

class KeywordDeleteView(LoginRequiredMixin, DeleteView):
    model = Keyword
    template_name = 'keywords/confirm_delete.html'
    success_url = reverse_lazy('core:keyword_list')

    def get_queryset(self):
        # Ensure users can only delete their own keywords if ownership is enforced
        # return super().get_queryset().filter(owner=self.request.user)
        return scoped_queryset(super().get_queryset(), self.request) # Or allow deleting all if admin/permission based

    def form_valid(self, form):
        messages.success(self.request, f"Keyword '{self.object.phrase}' deleted successfully.")
        return super().form_valid(form)

# @login_required
# def keyword_run_view(request, pk):
#     """Triggers an immediate Celery task execution for a keyword."""
#     # This view is likely deprecated as the AJAX run_keyword view handles this now,
#     # and the underlying Celery task 'execute_keyword_search' has been removed.
#     keyword = get_object_or_404(Keyword, pk=pk)
#     try:
#         # Trigger the Celery task - This will cause a NameError as the task is removed
#         # task = execute_keyword_search.delay(keyword.id)
#         # messages.success(request, f"Execution scheduled for keyword '{keyword.phrase}'. Task ID: {task.id}")
#         messages.warning(request, f"Manual execution via this URL is deprecated. Use the 'Run' button in the manager.")
#     except NameError:
#          messages.error(request, f"Failed to schedule execution for '{keyword.phrase}': Task 'execute_keyword_search' not found.")
#     except Exception as e:
#         messages.error(request, f"Failed to schedule execution for '{keyword.phrase}': {str(e)}")
#     return redirect('core:keyword_list')

class KeywordExecutionsView(LoginRequiredMixin, DetailView):
    model = Keyword
    template_name = 'keywords/executions.html'
    context_object_name = 'keyword'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        executions_list = KeywordExecution.objects.filter(keyword=self.object).order_by('-started_at')
        paginator = Paginator(executions_list, 25) # Show 25 executions per page
        page_number = self.request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        context['executions_page'] = page_obj
        return context

# --- Keyword Group Views ---

class KeywordGroupListView(LoginRequiredMixin, ListView):
    model = KeywordGroup
    template_name = 'keywords/group_list.html'
    context_object_name = 'groups'
    paginate_by = 20

    def get_queryset(self):
        # Optionally filter by owner if needed
        # return super().get_queryset().filter(owner=self.request.user).order_by('name')
        return scoped_queryset(super().get_queryset(), self.request).order_by('name')

class KeywordGroupCreateView(LoginRequiredMixin, CreateView):
    model = KeywordGroup
    form_class = KeywordGroupForm # Assuming KeywordGroupForm exists
    template_name = 'keywords/group_form.html'
    success_url = reverse_lazy('core:keyword_group_list')

    def form_valid(self, form):
        form.instance.owner = self.request.user
        assign_company_for_write(form.instance, self.request)
        messages.success(self.request, "Keyword Group created successfully.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = "Create New Keyword Group"
        return context

class KeywordGroupUpdateView(LoginRequiredMixin, UpdateView):
    model = KeywordGroup
    form_class = KeywordGroupForm # Assuming KeywordGroupForm exists
    template_name = 'keywords/group_form.html'
    success_url = reverse_lazy('core:keyword_group_list')

    def get_queryset(self):
        # return super().get_queryset().filter(owner=self.request.user)
        return scoped_queryset(super().get_queryset(), self.request)

    def form_valid(self, form):
        messages.success(self.request, "Keyword Group updated successfully.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = "Edit Keyword Group"
        return context

class KeywordGroupDeleteView(LoginRequiredMixin, DeleteView):
    model = KeywordGroup
    template_name = 'keywords/group_confirm_delete.html'
    success_url = reverse_lazy('core:keyword_group_list')

    def get_queryset(self):
        # return super().get_queryset().filter(owner=self.request.user)
        return scoped_queryset(super().get_queryset(), self.request)

    def form_valid(self, form):
        messages.success(self.request, f"Keyword Group '{self.object.name}' deleted successfully.")
        return super().form_valid(form)


# --- Import/Export Views (Placeholder - Requires more implementation) ---

class KeywordImportView(LoginRequiredMixin, View):
    form_class = KeywordImportForm # Assuming KeywordImportForm exists
    template_name = 'keywords/import_form.html' # Assuming import_form.html exists

    def get(self, request, *args, **kwargs):
        form = self.form_class()
        return render(request, self.template_name, {'form': form})

    def post(self, request, *args, **kwargs):
        form = self.form_class(request.POST, request.FILES)
        if form.is_valid():
            csv_file = request.FILES['csv_file']
            # Basic validation: Check if it's a CSV file
            if not csv_file.name.endswith('.csv'):
                messages.error(request, 'This is not a CSV file.')
                return render(request, self.template_name, {'form': form})

            try:
                # Decode CSV file content
                decoded_file = csv_file.read().decode('utf-8')
                io_string = io.StringIO(decoded_file)
                reader = csv.DictReader(io_string)

                required_columns = {'Usecase', 'Keyword Group', 'Keyword'} # Adjust as needed
                if not required_columns.issubset(reader.fieldnames):
                    missing = required_columns - set(reader.fieldnames)
                    messages.error(request, f"Missing required columns: {', '.join(missing)}")
                    return render(request, self.template_name, {'form': form})

                created_count = 0
                updated_count = 0
                skipped_count = 0
                errors = []

                for row_num, row in enumerate(reader, start=2): # start=2 for header row
                    try:
                        # Extract data (add error handling for missing keys)
                        usecase = row.get('Usecase', '').strip()
                        group_name = row.get('Keyword Group', '').strip()
                        phrase = row.get('Keyword', '').strip()
                        # Add other fields like language, status etc. if needed

                        if not phrase:
                            errors.append(f"Row {row_num}: Keyword phrase is required.")
                            skipped_count += 1
                            continue

                        # Find or create group
                        group = None
                        if group_name:
                            group = _get_or_create_keyword_group_for_request(request, group_name)

                        # Update or create keyword (using phrase, group, owner as unique key)
                        keyword, created = _keyword_queryset(request).update_or_create(
                            phrase=phrase,
                            group=group,
                            owner=request.user, # Assuming owner is part of uniqueness
                            defaults={
                                'use_case': usecase, # Add other fields from CSV
                                'status': row.get('Status', 'active').strip().lower(),
                                'language': row.get('Language', 'en').strip().lower(),
                                # Add defaults for regions, max_results, days_before if in CSV
                            }
                        )
                        assign_company_for_write(keyword, request)
                        if keyword.company_id is None and getattr(request, 'active_company', None):
                            keyword.save(update_fields=['company'])

                        if created:
                            created_count += 1
                        else:
                            updated_count += 1

                    except Exception as e:
                        errors.append(f"Row {row_num}: Error processing - {str(e)}")
                        skipped_count += 1

                if errors:
                    for error in errors:
                        messages.warning(request, error)
                messages.success(request, f"Import complete: {created_count} created, {updated_count} updated, {skipped_count} skipped.")
                return redirect('core:keyword_list')

            except Exception as e:
                messages.error(request, f"Error reading CSV file: {str(e)}")
                return render(request, self.template_name, {'form': form})

        return render(request, self.template_name, {'form': form})


@login_required
def keyword_export_view(request):
    """Exports keywords (potentially filtered) to CSV."""
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="keywords_export.csv"'

    writer = csv.writer(response)
    # Write header row matching import format + other useful fields
    writer.writerow(['Usecase', 'Keyword Group', 'Keyword', 'Status', 'Language', 'Regions', 'Max Results', 'Days Before', 'Platform', 'Last Run'])

    # Get filtered queryset based on GET parameters (similar to ListView)
    queryset = _keyword_queryset(request).select_related('group').order_by('group__name', 'phrase')
    group_id = request.GET.get('group')
    status = request.GET.get('status')
    language = request.GET.get('language')

    if group_id:
        queryset = queryset.filter(group_id=group_id)
    if status:
        queryset = queryset.filter(status=status)
    if language:
        queryset = queryset.filter(language=language)

    for keyword in queryset:
        writer.writerow([
            keyword.use_case,
            keyword.group.name if keyword.group else '',
            keyword.phrase,
            keyword.get_status_display(),
            keyword.get_language_display(),
            ','.join(keyword.regions) if isinstance(keyword.regions, list) else keyword.regions, # Handle JSON list
            keyword.max_results,
            keyword.days_before,
            keyword.platform,
            keyword.last_run.strftime('%Y-%m-%d %H:%M:%S') if keyword.last_run else ''
        ])

    return response

@login_required
def keyword_template_view(request):
    """Provides a blank CSV template for import."""
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="keyword_import_template.csv"'

    writer = csv.writer(response)
    # Write header row matching expected import format
    writer.writerow(['Usecase', 'Keyword Group', 'Keyword', 'Status', 'Language', 'Regions', 'Max Results', 'Days Before', 'Platform'])
    # Add a sample row (optional)
    # writer.writerow(['Sample Usecase', 'Sample Group', 'Sample Keyword', 'active', 'en', 'US,GB', '50', '90', 'youtube'])

    return response

@login_required
def keyword_manager(request):
    """
    Keyword Manager page - displays all keywords with filtering and bulk actions.
    """
    metadata = get_keyword_manager_filter_metadata(getattr(request, "active_company", None))
    keywords = get_keyword_manager_queryset(request, request.GET)

    # Paginate results
    paginator = Paginator(keywords, 50) 
    page_number = request.GET.get('page', 1)
    keywords_page = paginator.get_page(page_number)

    context = {
        'keywords': keywords_page,
        'keyword_groups': metadata['keyword_groups'],
        'use_cases': metadata['use_cases'], 
        'languages': metadata['languages'],
        'filters': {
            'status': request.GET.get('status', ''),
            'language': request.GET.get('language', ''),
            'last_run': request.GET.get('last_run', ''),
            'start_date': request.GET.get('start_date', ''),
            'end_date': request.GET.get('end_date', ''),
            'uploaded_at': request.GET.get('uploaded_at', ''),
            'upload_start_date': request.GET.get('upload_start_date', ''),
            'upload_end_date': request.GET.get('upload_end_date', ''),
            'processing_status': request.GET.get('processing_status', ''),
            'use_case': request.GET.get('use_case', ''), 
            'keyword_group': request.GET.get('keyword_group', ''), 
            'platform': request.GET.get('platform', ''),
        }
    }
    
    return render(request, 'keywords/keyword_manager.html', context)

@login_required
@require_http_methods(['GET'])
def get_regions_for_language(request, language_code):
    """
    API endpoint to get available regions for a language.
    """
    regions = YouTubeService.get_regions_for_language(language_code)
    return JsonResponse(regions, safe=False)

@login_required
@require_http_methods(['GET'])
def get_keyword_details(request, keyword_id):
    """
    API endpoint to get details of a keyword for editing.
    """
    keyword = get_object_or_404(_keyword_queryset(request), id=keyword_id)
    
    data = {
        'id': keyword.id,
        'use_case': keyword.use_case,
        'group_id': keyword.group_id,
        'phrase': keyword.phrase,
        'language': keyword.language,
        'regions': keyword.regions,
        'max_results': keyword.max_results,
        'days_before': keyword.days_before,
        'status': keyword.status
    }
    
    return JsonResponse(data)

@login_required
@require_POST
def update_keyword(request, keyword_id):
    """
    API endpoint to update a keyword.
    """
    keyword = get_object_or_404(_keyword_queryset(request), id=keyword_id)
    
    try:
        data = json.loads(request.body)
        
        # Update keyword fields
        if 'use_case' in data:
            keyword.use_case = data.get('use_case')
        
        if 'group_id' in data:
            group_id = data.get('group_id')
            keyword.group = get_object_or_404(_keyword_group_queryset(request), id=group_id) if group_id else None
        
        if 'phrase' in data:
            keyword.phrase = data.get('phrase')
        
        if 'language' in data:
            keyword.language = data.get('language')
        
        if 'regions' in data:
            keyword.regions = data.get('regions')
        
        if 'max_results' in data:
            keyword.max_results = data.get('max_results')
        
        if 'days_before' in data:
            keyword.days_before = data.get('days_before')
        
        if 'status' in data:
            keyword.status = data.get('status')
        
        if 'platform' in data:
            keyword.platform = data.get('platform')
        
        assign_company_for_write(keyword, request)
        keyword.save()
        
        return JsonResponse({'success': True, 'message': 'Keyword updated successfully'})
    
    except Exception as e:
        logger.error(f"Error updating keyword: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
@require_POST
def delete_keyword(request, keyword_id):
    """
    API endpoint to delete a keyword.
    """
    keyword = get_object_or_404(_keyword_queryset(request), id=keyword_id)
    
    try:
        keyword_phrase = keyword.phrase
        keyword.delete()
        
        return JsonResponse({
            'success': True, 
            'message': f'Keyword "{keyword_phrase}" deleted successfully'
        })
    
    except Exception as e:
        logger.error(f"Error deleting keyword: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

@login_required
@require_POST
def run_keyword(request, keyword_id):
    """Execute a keyword search."""
    try:
        keyword = get_object_or_404(_keyword_queryset(request), id=keyword_id)
        youtube_service = YouTubeService(
            user=request.user,
            language=keyword.language,
            company=getattr(request, 'active_company', None),
        )
        
        # Create activity log
        activity = ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SEARCH,
            title=f"Manual run of keyword: {keyword.phrase}",
            details={
                'keyword_id': keyword.id,
                'keyword': keyword.phrase,
                'language': keyword.language
            }
        )
        
        # Get system settings for the keyword's language
        language_settings = SystemSettings.objects.filter(language=keyword.language).first()
        
        # Get days from system settings or fallback to keyword's days_before
        days_list = []
        if language_settings and hasattr(language_settings, 'days') and language_settings.days:
            days_list = language_settings.days
            print(f"Days from settings for language {keyword.language}: {days_list}")
        
        # If no days in system settings, use keyword's days_before
        if not days_list:
            days_list = [keyword.days_before]
            print(f"Using keyword's own days_before: {days_list}")
        
        # Get regions (existing code)
        try:
            language_settings = SystemSettings.objects.filter(language=keyword.language).first()
            if language_settings and hasattr(language_settings, 'regions'):
                saved_regions = language_settings.regions
                print(f"Regions from settings for language {keyword.language}: {saved_regions}")
            else:
                saved_regions = YouTubeService.get_regions_for_language(keyword.language)
                print(f"Regions from YouTube API for language {keyword.language}: {saved_regions}")
        except Exception as e:
            print(f"Error getting regions for language {keyword.language}: {str(e)}")
            saved_regions = []
            
        # Default to keyword's regions if no saved regions found
        if not saved_regions and keyword.regions:
            saved_regions = keyword.regions
            print(f"Using keyword's own regions: {saved_regions}")
        
        # If still no regions, use a default
        if not saved_regions:
            saved_regions = ['US']
            print(f"No regions found, using default: {saved_regions}")
        
        # Update activity log with settings
        activity.details.update({
            'regions': saved_regions,
            'days': days_list,
            'max_results': keyword.max_results
        })
        activity.save()
        
        try:
            # Execute search using the YouTube API for each region and days combination
            all_channels = []
            search_results_by_region = {}
            
            for region in saved_regions:
                region_results = {}
                for days in days_list:
                    print(f"Searching keyword '{keyword.phrase}' for region: {region}, days: {days}")
                    try:
                        # Execute search for this region and days combination
                        results = youtube_service.search_channels(
                            keyword=keyword.phrase,
                            region=region,
                            max_results=keyword.max_results,
                            days_before=days,
                            batch_id=activity.batch_id,
                            language=keyword.language,
                            company=getattr(request, 'active_company', None),
                        )
                        
                        region_channels = results.get('channels', [])
                        if region not in search_results_by_region:
                            search_results_by_region[region] = {}
                        search_results_by_region[region][days] = len(region_channels)
                        
                        # Add unique channels to the overall results
                        for channel in region_channels:
                            if not any(c.get('channel_id') == channel.get('channel_id') for c in all_channels):
                                all_channels.append(channel)
                        
                        print(f"Found {len(region_channels)} channels for region {region}, days {days}")
                        
                    except Exception as e:
                        error_msg = f"Error searching in region {region}, days {days}: {str(e)}"
                        print(error_msg)
                        if region not in search_results_by_region:
                            search_results_by_region[region] = {}
                        search_results_by_region[region][days] = f"Error: {str(e)}"
            
            # Create combined search results
            combined_search_results = {
                'channels': all_channels,
                'results_by_region': search_results_by_region
            }
            
            # Update activity with success
            activity.details['status'] = 'completed'
            activity.details['results'] = combined_search_results
            activity.save()
            
            # Update keyword's last_run timestamp and processing status
            keyword.last_run = timezone.now()
            keyword.processing_status = Keyword.PROCESSING_COMPLETED
            keyword.error_message = None  # Clear any previous error
            keyword.last_error_at = None  # Clear error timestamp
            keyword.save()

            active_key = YouTubeApiKey.get_active_key(company=getattr(request, 'active_company', None))
            record_api_key_keyword_success(active_key)
            
            return JsonResponse({
                'success': True,
                'message': f'Found {len(all_channels)} channels',
                'results': combined_search_results,
                'last_run': keyword.last_run.strftime('%b %d, %Y %H:%M')  # Format for display in UI
            })
            
        except Exception as e:
            error_msg = f"Error executing search: {str(e)}"
            print(error_msg)
            activity.details['status'] = 'error'
            activity.details['error'] = error_msg
            activity.save()
            
            # Update keyword with error status
            keyword.processing_status = Keyword.PROCESSING_ERROR
            keyword.error_message = error_msg
            keyword.last_error_at = timezone.now()
            keyword.save()
            
            return JsonResponse({
                'success': False,
                'error': error_msg
            }, status=500)
            
    except Exception as e:
        error_msg = f"Error setting up search: {str(e)}"
        print(error_msg)
        return JsonResponse({
            'success': False,
            'error': error_msg
        }, status=500)

@login_required
@require_POST
def upload_keywords_csv(request):
    """
    API endpoint to upload keywords via CSV.
    """
    if 'csv_file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded'}, status=400)
    
    csv_file = request.FILES['csv_file']
    
    # Check file extension
    if not csv_file.name.endswith('.csv'):
        return JsonResponse({'success': False, 'error': 'File must be a CSV'}, status=400)
    
    # Read CSV file
    try:
       # Read raw bytes
        raw_data = csv_file.read()

        # Try decoding using multiple encodings
        csv_data = None
        for encoding in ['utf-8', 'windows-1252', 'iso-8859-1']:
            try:
                csv_data = raw_data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue

        if csv_data is None:
            raise UnicodeDecodeError("utf-8/windows-1252/latin1", b'', 0, 1, "All decoding attempts failed.")


        csv_io = io.StringIO(csv_data)
        reader = csv.DictReader(csv_io)
        
        # Verify required and optional columns
        required_columns = ['Usecase', 'Keyword Group', 'Keyword']
        optional_columns = ['Language', 'Status', 'Regions', 'Max Results', 'Days Before', 'Platform'] # Add Platform to optional columns
        all_expected_columns = required_columns + optional_columns
        
        lowercase_columns = [col.lower() for col in reader.fieldnames]
        
        # Check for required columns
        missing_required = [col for col in required_columns if col.lower() not in lowercase_columns]
        if missing_required:
            return JsonResponse({
                'success': False,
                'error': f'Missing required columns: {", ".join(missing_required)}'
            }, status=400)
        
        # Create mapping for case-insensitive column lookup for all expected columns
        column_map = {}
        for col_name in reader.fieldnames:
            for expected_col in all_expected_columns:
                if col_name.lower() == expected_col.lower():
                    column_map[expected_col] = col_name
                    break # Found match for this expected column
        
        # Create activity log
        activity = ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_UPLOAD,
            title=f"CSV Upload of keywords",
            details={
                'filename': csv_file.name,
                'file_size': csv_file.size,
                'status': 'Processing'
            }
        )
        
        # Reset file cursor
        csv_io.seek(0)
        next(reader)  # Skip header row
        
        keywords_created = 0
        keywords_skipped_duplicates = 0 # Renamed from keywords_updated
        errors = []
        
        # Process CSV rows
        with transaction.atomic():
            for i, row in enumerate(reader, start=2):  # Start at 2 to account for header row
                try:
                    # Extract data from row using column map (handle potential missing optional columns)
                    use_case = row.get(column_map.get('Usecase', ''), '').strip()
                    group_name = row.get(column_map.get('Keyword Group', ''), '').strip()
                    phrase = row.get(column_map.get('Keyword', ''), '').strip()
                    
                    if not phrase:
                        errors.append(f"Row {i}: Missing keyword phrase")
                        continue # Skip row if essential data is missing
                    
                    # Extract optional fields with defaults
                    language_raw = row.get(column_map.get('Language', ''), 'en').strip().lower()
                    status_raw = row.get(column_map.get('Status', ''), 'active').strip().lower()
                    regions_raw = row.get(column_map.get('Regions', ''), '').strip()
                    max_results_raw = row.get(column_map.get('Max Results', ''), '80').strip()
                    days_before_raw = row.get(column_map.get('Days Before', ''), '90').strip()
                    platform_raw = row.get(column_map.get('Platform', ''), 'youtube').strip().lower()

                    # Map language name to code or use valid code directly
                    language = get_language_code(language_raw)

                    # Validate Status
                    valid_statuses = [stat[0] for stat in Keyword.STATUS_CHOICES]
                    status = status_raw if status_raw in valid_statuses else Keyword.STATUS_ACTIVE

                    # Parse Regions (comma-separated)
                    regions = [r.strip().upper() for r in regions_raw.split(',') if r.strip()] if regions_raw else []

                    # Parse Max Results
                    try:
                        max_results = int(max_results_raw) if max_results_raw else 80
                    except ValueError:
                        max_results = 80 # Default if invalid number

                    # Parse Days Before
                    try:
                        days_before = int(days_before_raw) if days_before_raw else 90
                    except ValueError:
                        days_before = 90 # Default if invalid number

                    if not phrase:
                        errors.append(f"Row {i}: Missing keyword phrase")
                        continue
                    
                    # Get or create keyword group
                    group = None
                    if group_name:
                        group = _get_or_create_keyword_group_for_request(request, group_name)
                    
                    active_company = getattr(request, "active_company", None)
                    keyword_lookup = {
                        'phrase': phrase,
                        'language': language,
                        'owner': request.user,
                    }
                    keyword_defaults = {
                        'use_case': use_case,
                        'group': group,
                        'regions': regions,
                        'days_before': days_before,
                        'max_results': max_results,
                        'status': status,
                        'platform': platform_raw,
                        'company': active_company,
                    }
                    keyword_queryset = Keyword.objects.filter(**keyword_lookup)
                    if active_company is None:
                        keyword = keyword_queryset.filter(company__isnull=True).first()
                    elif active_company.slug == CLIPWISE_COMPANY_SLUG:
                        keyword = keyword_queryset.filter(
                            Q(company=active_company) | Q(company__isnull=True)
                        ).first()
                    else:
                        keyword = keyword_queryset.filter(company=active_company).first()

                    if keyword is None:
                        keyword = Keyword.objects.create(**keyword_lookup, **keyword_defaults)
                        created = True
                    else:
                        created = False
                        if active_company is not None and keyword.company_id is None:
                            keyword.company = active_company
                            keyword.save(update_fields=["company"])

                    if created:
                        keywords_created += 1
                    else:
                        # Keyword already exists based on identifying fields, consider it skipped/rejected
                        keywords_skipped_duplicates += 1
                        # Optionally, log that this row was skipped as a duplicate
                        # logger.info(f"Row {i}: Skipped duplicate keyword '{phrase}'")
                        # No need to update here as the requirement is to reject if all fields match
                
                except Exception as e:
                    errors.append(f"Row {i}: {str(e)}")
        
        # Update activity log
        activity.details.update({
            'status': 'Completed',
            'created_count': keywords_created,
            'skipped_duplicates_count': keywords_skipped_duplicates, # Updated key name
            'error_count': len(errors),
            'errors': errors[:10]  # Limit number of errors in log
        })
        
        if len(errors) > 10:
            activity.details['errors'].append(f"... and {len(errors) - 10} more errors")
        
        activity.mark_success()
        
        # Create success message reflecting created, skipped, and errors
        message_parts = []
        if keywords_created > 0:
            message_parts.append(f"{keywords_created} keywords created")
        if keywords_skipped_duplicates > 0:
            message_parts.append(f"{keywords_skipped_duplicates} duplicates skipped")
        if errors:
            message_parts.append(f"{len(errors)} errors")

        if not message_parts:
             message = "Processed CSV: No changes or errors."
        else:
             message = f"Processed CSV: {', '.join(message_parts)}."

        return JsonResponse({
            'success': True,
            'message': message,
            'created': keywords_created,
            'skipped': keywords_skipped_duplicates, # Use 'skipped' instead of 'updated'
            'errors': len(errors),
            'activity_id': activity.batch_id
        })
    
    except Exception as e:
        logger.error(f"Error processing CSV: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


@login_required
@require_http_methods(['GET'])
def get_system_settings(request, language_code):
    """
    API endpoint to get system settings for a language.
    """
    settings = SystemSettings.get_for_language(language_code)
    return JsonResponse({
        'regions': settings.regions,
        'days': settings.days,
        'max_results': settings.max_results
    })

@login_required
@require_POST
def save_system_settings(request):
    """
    API endpoint to save system settings.
    """
    try:
        language = request.POST.get('language')
        # Get 'days' as a comma-separated string, split, convert to int, handle errors
        days_raw = request.POST.get('days', '90') # Expect comma-separated string e.g., "90,180"
        days_list = []
        try:
            days_list = [int(d.strip()) for d in days_raw.split(',') if d.strip()]
            if not days_list: # Ensure list is not empty after processing
                days_list = [90] # Default if empty or invalid input
        except ValueError:
            days_list = [90] # Default if conversion fails

        max_results = int(request.POST.get('max_results', 80))
        regions = request.POST.getlist('regions[]', []) # Assumes regions are sent correctly

        if not language:
            return JsonResponse({'success': False, 'error': 'Language is required'}, status=400)

        settings, created = SystemSettings.objects.update_or_create(
            language=language,
            defaults={
                'regions': regions,
                'days': days_list, # Save the list of integers
                'max_results': max_results
            }
        )

        # Log activity
        ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_SETTINGS,
            title=f"Updated system settings for {language}",
            details={
                'language': language,
                'regions': regions,
                'days': days_list, # Log the list
                'max_results': max_results
            }
        ).mark_success()
        
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)
