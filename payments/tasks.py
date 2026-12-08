import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from . import paystack
from .models import Payment
from .services import confirm_payment

# Messages from this file appear in the worker's output
logger = logging.getLogger(__name__)

WEBHOOK_GRACE = timedelta(minutes=2)   # give the webhook a fair chance to arrive first
ABANDON_AFTER = timedelta(hours=1)     # unfinished for this long: treat the attempt as failed
GIVE_UP_AFTER = timedelta(hours=24)    # older than this: stop asking about it
CHECKS_PER_RUN = 100                   # never check an unlimited number in one go


@shared_task
def check_pending_payments():
    # Safety net: ask Paystack about payments whose webhook never arrived
    now = timezone.now()
    waiting = Payment.objects.filter(
        status=Payment.Status.INITIALIZED,
        created_at__lte=now - WEBHOOK_GRACE,  # started at least 2 minutes ago
        created_at__gte=now - GIVE_UP_AFTER,  # but within the last 24 hours
    ).order_by("created_at")[:CHECKS_PER_RUN]

    recovered = 0
    for payment in waiting:
        try:
            data = paystack.verify_transaction(payment.reference)
        except paystack.PaystackError as error:
            logger.warning("Could not check %s: %s", payment.reference, error)
            continue  # skip this one for now; carry on with the others

        status = data.get("status")
        if status == "success":
            # Paystack has the money: run the same checks the webhook would have run
            result = confirm_payment(data)
            logger.info("Recovered %s: %s", payment.reference, result)
            recovered += 1
        elif status in ("failed", "abandoned") and payment.created_at < now - ABANDON_AFTER:
            # Never finished, and it's been an hour: close this attempt
            Payment.objects.filter(pk=payment.pk, status=Payment.Status.INITIALIZED).update(
                status=Payment.Status.FAILED, provider_response=data, updated_at=now
            )
        # Anything else ("ongoing", or not old enough yet): leave it, and ask again next run

    return recovered