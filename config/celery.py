import os

from celery import Celery

# Tell Celery where Django's settings are, before anything else loads
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# The Celery app for TicketGH
app = Celery("ticketgh")

# Read every setting whose name starts with CELERY_ from Django's settings
app.config_from_object("django.conf:settings", namespace="CELERY")

# Look for a tasks.py file in every installed app, and register its tasks
app.autodiscover_tasks()