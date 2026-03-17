#!/bin/bash
source /home/abhishekkumar/youtube_channel_finder/.env
exec /home/abhishekkumar/youtube_channel_finder/venv/bin/gunicorn --workers 2 --threads 2 --timeout 300 youtube_channel_finder.wsgi:application --bind 0.0.0.0:8000
