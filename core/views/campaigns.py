from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
import logging # Added for logging
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.http import JsonResponse
import json # Added for parsing JSON data from request

from core.company_scope import assign_company_for_write, scoped_queryset
from core.forms import CampaignForm, CampaignChannelForm, DealForm # Added DealForm
from core.models import Campaign, CampaignChannel, SearchResult, Deal, ActivityLog # Added ActivityLog import
from core.models import Settings as CoreSettings

logger = logging.getLogger(__name__) # Instantiate logger


def _campaign_queryset(request):
    return scoped_queryset(Campaign.objects.all(), request)


def _search_result_queryset(request):
    return scoped_queryset(SearchResult.objects.all(), request)


@login_required
def campaigns_list(request):
    """List all campaigns separated by ownership."""
    base_queryset = _campaign_queryset(request)
    user_campaigns = base_queryset.filter(owner=request.user).annotate(
        channel_count=Count('channels')
    )
    #todo: hide other campaigns for non-admin roles once company membership permissions are fully enforced.
    other_campaigns = base_queryset.exclude(owner=request.user).annotate(
        channel_count=Count('channels')
    )

    return render(request, 'campaigns/list.html', {
        'user_campaigns': user_campaigns,
        'other_campaigns': other_campaigns
    })

@login_required
def campaign_create(request):
    """Create a new campaign."""
    if request.method == 'POST':
        form = CampaignForm(request.POST, user=request.user)
        if form.is_valid():
            campaign = form.save(commit=False)
            campaign.owner = form.cleaned_data['owner']
            assign_company_for_write(campaign, request)
            campaign.save()

            # --- Activity Logging ---
            ActivityLog.create_activity(
                user_id=request.user.id, # User performing the action
                activity_type=ActivityLog.TYPE_OTHER, # Or a more specific type like TYPE_CAMPAIGN_CREATE if defined
                title=f"Created campaign: {campaign.name}",
                details={
                    'campaign_id': campaign.id,
                    'campaign_name': campaign.name,
                    'owner_id': campaign.owner.id,
                    'owner_username': campaign.owner.username,
                    'action': 'campaign_created'
                }
            ).mark_success() # Mark as success
            # --- End Activity Logging ---

            messages.success(request, f"Campaign '{campaign.name}' created successfully")
            return redirect('core:campaigns_list')
    else:
        form = CampaignForm(user=request.user)

    return render(request, 'campaigns/new.html', {'form': form})

@login_required
def campaign_detail(request, campaign_id):
    """Display campaign details and associated channels."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id, owner=request.user)

    # Get channels in this campaign with their stage
    campaign_channels = CampaignChannel.objects.filter(
        campaign=campaign
    ).select_related('search_result', 'deal')

    # Group channels by stage
    stages = {}
    for stage_choice in CampaignChannel.STAGE_CHOICES:
        stage_code = stage_choice[0]
        stage_name = stage_choice[1]
        stages[stage_code] = {
            'name': stage_name,
            'channels': []
        }

    # Add onboarding stage
    stages['Onboarding'] = {
        'name': 'Onboarding',
        'channels': []
    }

    for cc in campaign_channels:
        if cc.stage == 'Onboarding':
            stages['Onboarding']['channels'].append(cc)
        else:
            stages[cc.stage]['channels'].append(cc)

    context = {
        'campaign': campaign,
        'stages': stages,
        'channel_count': campaign_channels.count(),
        'onboarding_channels': stages['Onboarding']['channels']
    }

    return render(request, 'campaigns/detail.html', context)

@login_required
def campaign_edit(request, campaign_id):
    """Edit campaign details."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id)
    
    original_name = campaign.name # Store original name for logging
    original_owner = campaign.owner # Store original owner for logging

    # Only allow owner or admin to edit
    if not (request.user == campaign.owner or request.user.is_superuser):
        messages.error(request, "You don't have permission to edit this campaign")
        return redirect('core:campaigns_list')

    if request.method == 'POST':
        form = CampaignForm(request.POST, instance=campaign, user=request.user)
        if form.is_valid():
            changed_fields = form.changed_data # Get list of changed fields before saving
            
            campaign = form.save(commit=False)
            # Only update owner if user is admin and owner was changed in the form
            if request.user.is_superuser and 'owner' in changed_fields:
                campaign.owner = form.cleaned_data['owner']
            assign_company_for_write(campaign, request)
            
            campaign.save() # Save the campaign instance

            # --- Activity Logging ---
            if changed_fields: # Log only if something actually changed
                details = {
                    'campaign_id': campaign.id,
                    'campaign_name': campaign.name, # Use the potentially updated name
                    'action': 'campaign_updated',
                    'changes': {}
                }
                if 'name' in changed_fields:
                    details['changes']['name'] = {'old': original_name, 'new': campaign.name}
                if 'owner' in changed_fields and request.user.is_superuser: # Log owner change only if admin did it
                    details['changes']['owner'] = {'old': original_owner.username, 'new': campaign.owner.username}
                # Add other fields if the form allows changing them

                ActivityLog.create_activity(
                    user_id=request.user.id,
                    activity_type=ActivityLog.TYPE_OTHER, # Or TYPE_CAMPAIGN_UPDATE
                    title=f"Updated campaign: {campaign.name}",
                    details=details
                ).mark_success()
            # --- End Activity Logging ---

            messages.success(request, f"Campaign '{campaign.name}' updated successfully")
            return redirect('core:campaigns_list') # Redirect to the list page
    else:
        form = CampaignForm(instance=campaign, user=request.user)

    return render(request, 'campaigns/edit.html', {
        'form': form,
        'campaign': campaign,
        'can_change_owner': request.user.is_superuser
    })

@login_required
def campaign_delete(request, campaign_id):
    """Delete a campaign."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id, owner=request.user)

    if request.method == 'POST':
        campaign_name = campaign.name
        campaign_id = campaign.id # Store ID before deletion
        owner_id = campaign.owner.id
        owner_username = campaign.owner.username

        # --- Activity Logging ---
        ActivityLog.create_activity(
            user_id=request.user.id,
            activity_type=ActivityLog.TYPE_OTHER, # Or TYPE_CAMPAIGN_DELETE
            title=f"Deleted campaign: {campaign_name}",
            details={
                'campaign_id': campaign_id,
                'campaign_name': campaign_name,
                'owner_id': owner_id,
                'owner_username': owner_username,
                'action': 'campaign_deleted'
            }
        ).mark_success() # Log before actual deletion
        # --- End Activity Logging ---

        campaign.delete() # Delete the campaign object
        messages.success(request, f"Campaign '{campaign_name}' deleted successfully")
        return redirect('core:campaigns_list')
    
    # For GET requests, show confirmation page
    return render(request, 'campaigns/delete.html', {
        'campaign': campaign,
        'referer': request.META.get('HTTP_REFERER', reverse('core:campaigns_list'))
    })

@login_required
def add_channel_to_campaign(request, campaign_id, channel_id):
    """Add a channel to a campaign."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id, owner=request.user)
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)

    # Check if channel is already in campaign
    if CampaignChannel.objects.filter(campaign=campaign, search_result=channel).exists():
        messages.warning(request, f"Channel '{channel.channel_name}' is already in campaign '{campaign.name}'")
    else:
        # Add channel to campaign
        campaign_channel = CampaignChannel(
            campaign=campaign,
            search_result=channel,
            stage='Lead'
        )
        campaign_channel.save()

        messages.success(request, f"Added channel '{channel.channel_name}' to campaign '{campaign.name}'")

    # Redirect back to referring page
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    else:
        return redirect('core:channel_detail', channel_id=channel_id)

@login_required
def remove_channel_from_campaign(request, campaign_id, channel_id):
    """Remove a channel from a campaign."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id, owner=request.user)
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)

    # Find and delete the association
    campaign_channel = get_object_or_404(CampaignChannel, campaign=campaign, search_result=channel)
    campaign_channel.delete()

    messages.success(request, f"Removed channel '{channel.channel_name}' from campaign '{campaign.name}'")

    # Redirect back to referring page
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    else:
        return redirect('core:campaign_detail', campaign_id=campaign_id)

@login_required
def update_campaign_channel(request, campaign_id, channel_id):
    """Update campaign channel stage and associated deal if applicable."""
    campaign = get_object_or_404(_campaign_queryset(request), id=campaign_id, owner=request.user)
    channel = get_object_or_404(_search_result_queryset(request), id=channel_id)
    campaign_channel = get_object_or_404(CampaignChannel.objects.select_related('deal'), campaign=campaign, search_result=channel)
    
    deal_initial_data = {}
    if campaign_channel.deal:
        deal_initial_data = {
            'deal_type': campaign_channel.deal.deal_type,
            'guaranteed_amount': campaign_channel.deal.guaranteed_amount,
            'slab_structure': campaign_channel.deal.slab_structure,
            'affiliate_commission': campaign_channel.deal.affiliate_commission,
            'status': campaign_channel.deal.status,
            'deal_stage': campaign_channel.deal.deal_stage,
            'meta': campaign_channel.deal.meta,
        }

    if request.method == 'POST':
        # Check if data is JSON (from slide-in panel) or form-data
        if request.content_type == 'application/json':
            try:
                data = json.loads(request.body)
            except json.JSONDecodeError:
                messages.error(request, "Invalid JSON data.")
                return JsonResponse({'status': 'error', 'message': 'Invalid JSON data.'}, status=400)

            # Update CampaignChannel stage and onboarding_date
            campaign_channel.stage = data.get('campaign_stage', campaign_channel.stage)
            if data.get('onboarding_date'):
                campaign_channel.onboarding_date = data.get('onboarding_date')
            
            campaign_channel.save() # Save campaign_channel first

            if campaign_channel.stage == 'Onboarding':
                deal_data = {
                    'deal_type': data.get('deal_type'),
                    'guaranteed_amount': data.get('guaranteed_amount'),
                    'slab_structure': data.get('slab_structure'),
                    'affiliate_commission': data.get('affiliate_commission'),
                    'status': data.get('status', 'accepted'), # Use submitted status or default
                    'deal_stage': data.get('deal_stage', 'Lead'), # Use submitted deal_stage or default
                    'meta': data.get('meta', {})
                }

                # Ensure numeric fields are correctly handled if empty strings are passed
                if deal_data['guaranteed_amount'] == '':
                    deal_data['guaranteed_amount'] = None
                if deal_data['affiliate_commission'] == '':
                    deal_data['affiliate_commission'] = None
                
                deal_instance = campaign_channel.deal  # Get existing deal if any
                
                if deal_instance: # If a deal is already linked, update it
                    deal_form = DealForm(deal_data, instance=deal_instance)
                else: # No deal linked, create a new one
                    deal_form = DealForm(deal_data)

                if deal_form.is_valid():
                    deal = deal_form.save()
                    campaign_channel.deal = deal
                    campaign_channel.save() # Save campaign_channel again to link the deal
                    messages.success(request, f"Deal and channel '{channel.channel_name}' updated in campaign '{campaign.name}'")
                    return JsonResponse({'status': 'success', 'message': 'Channel and deal updated successfully.'})
                else:
                    errors = deal_form.errors.as_json()
                    # Log the errors for debugging
                    logger.error(f"Deal form errors: {errors} for data: {deal_data}")
                    messages.error(request, f"Error updating deal: {deal_form.errors}")
                    return JsonResponse({'status': 'error', 'message': 'Deal form validation failed.', 'errors': errors}, status=400)
            else: # If not onboarding, ensure no deal is linked or remove existing
                if campaign_channel.deal:
                    # Optionally, you might want to delete the deal or just unlink it.
                    # For now, just unlinking. If the stage changes from Onboarding to something else,
                    # the deal associated should ideally be handled based on business logic (e.g., kept, or nulled).
                    # Current JS logic does not send deal data if not 'Onboarding', so this path might not be hit for deal removal via panel.
                    # However, if stage is changed away from Onboarding, we should nullify the deal link.
                    campaign_channel.deal = None
                    campaign_channel.save()
                messages.success(request, f"Channel '{channel.channel_name}' updated in campaign '{campaign.name}'")
                return JsonResponse({'status': 'success', 'message': 'Channel updated successfully.'})

        else: # Handling traditional form submission (e.g., from a dedicated update page)
            campaign_channel_form = CampaignChannelForm(request.POST, instance=campaign_channel)
            deal_form = DealForm(request.POST, instance=campaign_channel.deal, prefix="deal") # Prefix for deal form

            if campaign_channel_form.is_valid():
                updated_campaign_channel = campaign_channel_form.save()

                if updated_campaign_channel.stage == 'Onboarding':
                    if deal_form.is_valid():
                        deal = deal_form.save()
                        updated_campaign_channel.deal = deal
                        updated_campaign_channel.save()
                        messages.success(request, f"Deal and channel '{channel.channel_name}' updated in campaign '{campaign.name}'")
                    else:
                        messages.error(request, f"Error updating deal: {deal_form.errors}")
                else: # If not onboarding, ensure no deal is linked or remove existing
                    if updated_campaign_channel.deal:
                        # old_deal = updated_campaign_channel.deal
                        updated_campaign_channel.deal = None
                        updated_campaign_channel.save()
                        # old_deal.delete() # Uncomment if deal should be deleted
                    messages.success(request, f"Channel '{channel.channel_name}' updated in campaign '{campaign.name}'")
                
                referer = request.META.get('HTTP_REFERER')
                if referer:
                    return redirect(referer)
                return redirect('core:campaign_detail', campaign_id=campaign.id)
            else:
                messages.error(request, f"Error updating channel: {campaign_channel_form.errors}")

    else: # GET request
        campaign_channel_form = CampaignChannelForm(instance=campaign_channel)
        deal_form = DealForm(instance=campaign_channel.deal, initial=deal_initial_data, prefix="deal")

    context = {
        'campaign_channel_form': campaign_channel_form,
        'deal_form': deal_form,
        'campaign': campaign,
        'channel': channel,
        'campaign_channel': campaign_channel
    }

    return render(request, 'campaigns/update_channel.html', context)
