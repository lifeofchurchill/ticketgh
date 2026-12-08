# Load the Celery app whenever Django starts, so tasks know which app they belong to
from .celery import app as celery_app

__all__ = ("celery_app",)