from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    verbose_name = 'YouTube Channel Finder'
    
    def ready(self):
        """
        Initialize app when Django starts.
        This is a good place to perform any initialization tasks.
        """
        import core.signals  # noqa: F401
