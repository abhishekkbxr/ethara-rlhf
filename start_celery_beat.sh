#!/bin/bash
source /home/abhishekkumar/youtube_channel_finder/venv/bin/activate
source /home/abhishekkumar/youtube_channel_finder/.env
exec celery -A youtube_channel_finder beat -l info
