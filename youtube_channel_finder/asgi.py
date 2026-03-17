"""
ASGI config for youtube_channel_finder project.

It exposes the ASGI callable as a module-level variable named ``application``.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'youtube_channel_finder.settings')

application = get_asgi_application()
