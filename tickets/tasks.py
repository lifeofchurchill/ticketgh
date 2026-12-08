import logging

from celery import shared_task

from orders.models import Order

from .emails import build_ticket_email

# Messages from this file appear in the worker's output
logger = logging.getLogger(__name__)


# Retry on network trouble: wait 1s, 2s, 4s... between tries, up to 5 times
@shared_task(autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def send_ticket_email(order_id):
    # Email a paid order's tickets to the buyer
    order = Order.objects.select_related("buyer").get(pk=order_id)
    if order.status != Order.Status.PAID:
        return "skipped"  # refunded or cancelled since payment: don't send tickets

    build_ticket_email(order).send()
    logger.info("Sent tickets for %s to %s.", order.reference, order.buyer.email)
    return "sent"