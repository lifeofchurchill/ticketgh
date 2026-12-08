from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import APIException, ValidationError

from events.models import Event, TicketType
from orders.models import Order
from tickets.services import issue_tickets

from . import paystack
from .models import Payment


# Raised when Paystack can't help right now (502 Bad Gateway)
class PaymentUnavailable(APIException):
    status_code = 502
    default_detail = "Payments are temporarily unavailable. Please try again."
    default_code = "payment_unavailable"


@transaction.atomic
def start_payment(order):
    # Lock this order: if Pay is tapped twice at once, the second tap waits for the first
    order = Order.objects.select_for_update().get(pk=order.pk)

    # Rules: only pending orders whose hold hasn't run out can be paid
    if order.status != Order.Status.PENDING:
        raise ValidationError("This order can no longer be paid.")
    if order.expires_at <= timezone.now():
        raise ValidationError("This reservation has expired. Please reserve again.")

    # Pressed Pay twice? Hand back the payment page we already have
    existing = order.payments.filter(status=Payment.Status.INITIALIZED).first()
    if existing:
        return existing

    # A new attempt: TGH-7KQ2M9XA-1, then -2 if that one failed, and so on
    attempt = order.payments.count() + 1
    reference = f"{order.reference}-{attempt}"

    try:
        data = paystack.initialize_transaction(
            email=order.buyer.email,
            amount=order.total,
            reference=reference,
        )
    except paystack.PaystackError as error:
        raise PaymentUnavailable() from error

    return Payment.objects.create(
        order=order,
        reference=reference,
        amount=order.total,
        authorization_url=data["authorization_url"],
        provider_response=data,
    )


def _seats_still_free(order, ticket_types):
    # After a hold ends, its seats go back on sale. Are they all still unsold?
    for item in order.items.all():
        if item.quantity > ticket_types[item.ticket_type_id].available:
            return False  # at least one seat now belongs to someone else
    return True


@transaction.atomic
def confirm_payment(data):
    # data is the "data" part of Paystack's charge.success webhook

    # Find our payment attempt, and lock it so two copies of the message can't both run
    payment = Payment.objects.select_for_update().filter(reference=data.get("reference")).first()
    if payment is None:
        return "unknown_reference"   # not one of ours: nothing to do
    if payment.status == Payment.Status.SUCCESS:
        return "already_processed"   # Paystack sent it again: nothing to do

    payment.provider_response = data  # keep Paystack's exact words, for audits

    # Rule: the money must match, to the pesewa, in cedis
    if data.get("currency") != "GHS" or data.get("amount") != paystack.to_pesewas(payment.amount):
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "provider_response", "updated_at"])
        return "amount_mismatch"

    payment.status = Payment.Status.SUCCESS
    payment.save(update_fields=["status", "provider_response", "updated_at"])

    # Lock in the same order as everywhere else: ticket types first, then the order
    ticket_type_ids = payment.order.items.values_list("ticket_type_id", flat=True)
    ticket_types = {
        tt.id: tt
        for tt in TicketType.objects.select_for_update(of=("self",))
        .select_related("event")
        .filter(id__in=ticket_type_ids)
        .order_by("id")
    }
    order = Order.objects.select_for_update().get(pk=payment.order_id)

    if order.status == Order.Status.PAID:
        return "duplicate_payment"   # already paid by another attempt: staff refund this one

    # When did the buyer actually pay? Paystack tells us; fall back to "now"
    paid_at = parse_datetime(data.get("paid_at") or "") or timezone.now()
    event_cancelled = any(tt.event.status == Event.Status.CANCELLED for tt in ticket_types.values())

    if (
        event_cancelled                                   # 1. the event isn't happening
        or paid_at > order.expires_at                     # 2. paid after the deadline
        or order.status not in (Order.Status.PENDING, Order.Status.EXPIRED)
    ):
        result = "refund_pending"
    elif timezone.now() <= order.expires_at:
        result = "paid"            # 3. the hold is still running: the seats are theirs
    elif _seats_still_free(order, ticket_types):
        result = "paid"            # 4. the hold ended, but nobody took the seats meanwhile
    else:
        result = "refund_pending"  # 4. the seats went to someone else: refund

    if result == "paid":
        order.status = Order.Status.PAID
        order.save(update_fields=["status", "updated_at"])
        issue_tickets(order)       # one ticket per seat, right away
    else:
        order.status = Order.Status.REFUND_PENDING
        order.save(update_fields=["status", "updated_at"])
    return result