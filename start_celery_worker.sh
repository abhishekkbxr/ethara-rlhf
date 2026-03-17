#!/bin/bash
source /home/abhishekkumar/youtube_channel_finder/venv/bin/activate
source /home/abhishekkumar/youtube_channel_finder/.env


concurrency=$1

# Start Celery worker without '&' to keep it in the foreground
PATH="/home/prakash/.nvm/versions/node/v18.19.0/bin:$PATH" \
exec celery -A youtube_channel_finder.celery worker \
    -l info \
    -E \
    -c $concurrency \
    -P threads \
