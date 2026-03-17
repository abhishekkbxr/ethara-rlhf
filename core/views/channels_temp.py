def channel_update_json(request, channel_id):
    """Update channel details from JSON data via POST."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Only POST requests allowed'}, status=405)

    channel = get_object_or_404(SearchResult, id=channel_id)
    original_campaign_ids = set(CampaignChannel.objects.filter(search_result=channel).values_list('campaign_id', flat=True)) # Get original state

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON'}, status=400)

    try:
        # --- Update SearchResult fields ---
        channel.channel_email = data.get('channel_email')
        # Determine email_status based on input and existing status
        new_email_status = data.get('email_status') # e.g., "Not found", "Available", "" (Not Set)
        if new_email_status == 'Not found':
            channel.email_status = 'Not found'
        elif channel.channel_email:
            channel.email_status = 'Available'
        else:
            channel.email_status = None # Represent 'Not Set' as null

        channel.is_eligible = data.get('is_eligible', channel.is_eligible)
        channel.is_relevant = data.get('is_relevant', channel.is_relevant)
        channel.relevant_category = data.get('relevant_category')

        # Update ineligible/not relevant reasons based on flags
        if not channel.is_eligible:
             channel.ineligible_reason = data.get('ineligible_reason', 'Updated via panel') # Get reason if provided
        else:
             channel.ineligible_reason = None # Clear reason if eligible
        if not channel.is_relevant:
             channel.not_relevant_reason = data.get('not_relevant_reason', 'Updated via panel') # Get reason if provided
        else:
             channel.not_relevant_reason = None # Clear reason if relevant

        channel.save()

        # --- Update CampaignChannel associations ---
        current_campaign_ids = set(CampaignChannel.objects.filter(search_result=channel).values_list('campaign_id', flat=True))
        target_campaign_ids = set(map(int, data.get('campaign_ids', []))) # Convert incoming IDs to int

        # Add to new campaigns
        ids_to_add = target_campaign_ids - current_campaign_ids
        for campaign_id_to_add in ids_to_add:
            try:
                campaign_to_add = Campaign.objects.get(id=campaign_id_to_add)
                # Optional: Add permission check if needed: if campaign_to_add.owner != request.user: continue
                CampaignChannel.objects.get_or_create(
                    campaign=campaign_to_add,
                    search_result=channel,
                    defaults={'stage': data.get('campaign_stage', CampaignChannel.STAGE_LEAD)}
                )
            except Campaign.DoesNotExist:
                logger.warning(f"Attempted to add channel {channel.id} to non-existent campaign {campaign_id_to_add}")

        # Remove from old campaigns
        ids_to_remove = current_campaign_ids - target_campaign_ids
        CampaignChannel.objects.filter(search_result=channel, campaign_id__in=ids_to_remove).delete()

        # --- Update Stage and Deal info for the *first* associated campaign ---
        # This logic assumes the panel updates the context of one campaign at a time.
        campaign_channel = CampaignChannel.objects.filter(
            search_result=channel,
            campaign_id__in=target_campaign_ids # Only consider campaigns it should be in
        ).select_related('deal', 'deal__video_delivery').order_by('created_at').first()

        if campaign_channel:
            campaign_channel.stage = data.get('campaign_stage', campaign_channel.stage)

            # Update or create Deal/VideoDelivery based on stage and data
            # Storing complex deal info in meta fields for simplicity
            deal = campaign_channel.deal
            video_delivery = deal.video_delivery if deal else None

            # Create Deal/VD if they don't exist and stage requires them
            stage_requires_deal = campaign_channel.stage in ['Won', 'Video released', 'Released Video Reviewed']
            if stage_requires_deal and not deal:
                 if not video_delivery:
                     video_delivery = VideoDelivery.objects.create(meta={}) # Create VD with empty meta
                 deal = Deal.objects.create(video_delivery=video_delivery, amount=0, meta={}) # Create Deal with empty meta
                 campaign_channel.deal = deal

            # Update meta fields if deal exists
            if deal:
                 deal_meta_updates = {
                     'deal_type': data.get('deal_type'),
                     'guaranteed_amount': data.get('guaranteed_amount'),
                     'advance_amount_paid': data.get('advance_amount_paid'),
                     'advance_amount_paid_date': data.get('advance_amount_paid_date'),
                     # Use payment stage from the relevant section in the panel JS
                     'payment_stage': data.get('payment_stage') if campaign_channel.stage == 'Won' else data.get('video_payment_stage'),
                     'deal_details': data.get('deal_details'),
                     'deal_starting_date': data.get('deal_starting_date'),
                     'remaining_guaranteed_amount': data.get('remaining_guaranteed_amount'),
                     'remaining_amount_paid_date': data.get('remaining_amount_paid_date'),
                     'extra_amount_applicable': data.get('extra_amount_applicable', False),
                     'extra_paid_amount': data.get('extra_paid_amount'),
                     'extra_paid_amount_date': data.get('extra_paid_amount_date'),
                     'extra_paid_remarks': data.get('extra_paid_remarks'),
                 }
                 # Clean None values before updating meta
                 deal.meta.update({k: v for k, v in deal_meta_updates.items() if v is not None})
                 deal.save()

                 if video_delivery:
                     vd_meta_updates = {
                         'committed_video_date': data.get('committed_video_date'),
                         'views_target': data.get('views_target'),
                         'video_released_date': data.get('video_released_date'),
                         'video_youtube_id': data.get('video_youtube_id'),
                         'views_achieved': data.get('views_achieved'),
                         'video_remarks': data.get('video_remarks'),
                     }
                     video_delivery.meta.update({k: v for k, v in vd_meta_updates.items() if v is not None})
                     video_delivery.save()

            campaign_channel.save()

        # --- Activity Logging ---
        added_campaign_details = []
        if ids_to_add:
            added_campaigns = Campaign.objects.filter(id__in=ids_to_add).values('id', 'name')
            added_campaign_details = [{'id': c['id'], 'name': c['name']} for c in added_campaigns]

        removed_campaign_details = []
        if ids_to_remove:
            # Fetch names before they are deleted from the association
            removed_campaigns = Campaign.objects.filter(id__in=ids_to_remove).values('id', 'name')
            removed_campaign_details = [{'id': c['id'], 'name': c['name']} for c in removed_campaigns]

        # Log only if campaigns were added or removed
        if added_campaign_details or removed_campaign_details:
            activity_details = {
                'channel_id': channel.id,
                'channel_name': channel.channel_name,
                'action': 'campaign_update',
            }
            if added_campaign_details:
                activity_details['campaigns_added'] = added_campaign_details
            if removed_campaign_details:
                activity_details['campaigns_removed'] = removed_campaign_details

            ActivityLog.create_activity(
                user_id=request.user.id,
                activity_type=ActivityLog.TYPE_OTHER, # Consider a more specific type if needed
                title=f"Updated campaigns for channel: {channel.channel_name}",
                details=activity_details
            ).mark_success() # Mark as success as the main operation succeeded

        # --- End Activity Logging ---

        return JsonResponse({'status': 'success', 'message': 'Channel details updated successfully'})

    except Exception as e:
        logger.exception(f"Error updating channel {channel_id}: {str(e)}") # Use logger.exception for stack trace
        return JsonResponse({'status': 'error', 'message': f'An internal error occurred.'}, status=500)