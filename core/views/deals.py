import logging
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from youtube_channel_finder.settings import ADMIN_EMAIL

from core.company_scope import scoped_queryset
from core.forms import DealForm, VideoDeliveryForm
from core.models import CampaignChannel, Deal, VideoDelivery, Campaign

logger = logging.getLogger(__name__)


def _campaign_queryset(request):
    return scoped_queryset(Campaign.objects.all(), request)


def _campaign_channel_queryset(request):
    return CampaignChannel.objects.select_related("campaign", "search_result").filter(
        campaign__in=_campaign_queryset(request),
        campaign__owner=request.user,
    )

@login_required
def deal_create(request, campaign_channel_id):
    # import pdb; pdb.set_trace()
    """Create a new deal for a campaign channel."""
    campaign_channel = get_object_or_404(
        _campaign_channel_queryset(request),
        id=campaign_channel_id,
    )
    campaign = campaign_channel.campaign
    channel = campaign_channel.search_result

    if request.method == 'POST':
        deal_form = DealForm(request.POST, prefix='deal')

        if deal_form.is_valid():
            deal = deal_form.save()

            # Update campaign channel with deal
            campaign_channel.deal = deal
            campaign_channel.save()

            messages.success(request, f"Deal created for channel '{channel.channel_name}' in campaign '{campaign.name}'")
            return redirect('core:campaign_detail', campaign_id=campaign.id)
    else:
        deal_form = DealForm(prefix='deal')

    context = {
        'deal_form': deal_form,
        'campaign_channel': campaign_channel,
        'campaign': campaign,
        'channel': channel
    }

    return render(request, 'deals/new.html', context)

@login_required
def deal_edit(request, deal_id):
    """Edit an existing deal."""
    campaign_channel = get_object_or_404(
        _campaign_channel_queryset(request).select_related("deal"),
        deal_id=deal_id,
    )
    deal = campaign_channel.deal

    campaign = campaign_channel.campaign
    channel = campaign_channel.search_result
    
    if request.method == 'POST':
        deal_form = DealForm(request.POST, instance=deal, prefix='deal')

        if deal_form.is_valid():
            deal_form.save()
            messages.success(request, f"Deal updated for channel '{channel.channel_name}' in campaign '{campaign.name}'")
            return redirect('core:campaign_detail', campaign_id=campaign.id)
    else:
        deal_form = DealForm(instance=deal, prefix='deal')

    context = {
        'deal_form': deal_form,
        'deal': deal,
        'campaign_channel': campaign_channel,
        'campaign': campaign,
        'channel': channel
    }

    return render(request, 'deals/edit.html', context)

@login_required
def deal_delete(request, deal_id):
    """Delete a deal."""
    campaign_channel = get_object_or_404(
        _campaign_channel_queryset(request).select_related("deal"),
        deal_id=deal_id,
    )
    deal = campaign_channel.deal

    campaign = campaign_channel.campaign

    if request.method == 'POST':
        # Remove deal from campaign channel
        campaign_channel.deal = None
        campaign_channel.save()

        # Delete deal
        deal.delete()

        messages.success(request, "Deal deleted successfully")
        return redirect('core:campaign_detail', campaign_id=campaign.id)

    context = {
        'deal': deal,
        'campaign': campaign,
        'channel': campaign_channel.search_result
    }

    return render(request, 'deals/delete.html', context)
