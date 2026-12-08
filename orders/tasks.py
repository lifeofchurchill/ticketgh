import logging

from celery import shared_task
from django.utils import timezone

from .models import Order

# Messages from this file appear in the worker's output
logger = logging.getLogger(__name__)


@shared_task
def expire_overdue_orders():
    # Tidy up: pending orders whose 10-minute hold has passed become Expired
    now = timezone.now()
    count = Order.objects.filter(
        status=Order.Status.PENDING,
        expires_at__lt=now,          # the deadline is in the past
    ).update(status=Order.Status.EXPIRED, updated_at=now)

    if count:
        logger.info("Expired %s overdue order(s).", count)
    return count  # how many orders changed, useful in tests and logs