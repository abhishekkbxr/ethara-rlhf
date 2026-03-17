import os

# Set environment variable for macOS fork safety
os.environ['OBJC_DISABLE_INITIALIZE_FORK_SAFETY'] = 'YES'

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'youtube_channel_finder.settings')

app = Celery('youtube_channel_finder')
app.config_from_object('django.conf:settings', namespace='CELERY')


# Configure periodic tasks
app.conf.beat_schedule = {
    # Updated task to run the management command wrapper
    'auto-execute-keywords-every-5-minutes': {
        'task': 'core.tasks.schedule_keyword_search', # Use the new wrapper task
        'schedule': crontab(hour=1, minute=20),  # Run every 300 seconds (5 minutes)
        # Optionally add args or kwargs if the command needs them, e.g.:
        # 'args': ('--max-keywords', 10),
    },
    # Add other periodic tasks here if needed, e.g., API key validation
    'validate-api-keys-daily': {
       'task': 'core.tasks.validate_all_api_keys',
       'schedule': crontab(hour=0, minute=5), # Run daily at 00:05
    },
}

app.autodiscover_tasks()

@app.task(bind=True)
def debug_task(self):
    print(f'Request: {self.request!r}')
