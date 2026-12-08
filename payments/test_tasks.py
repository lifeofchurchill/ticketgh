from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone

from events.models import Event, TicketType
from orders.models import Order, OrderItem
from payments import paystack
from payments.models import Payment
from payments.tasks import check_pending_payments
from tickets.models import Ticket

# Every test in this file may use the (temporary) test database
pytestmark = pytest.mark.django_db

# The Paystack call our tests replace with a fake
VERIFY = "payments.paystack.verify_transaction"


@pytest.fixture
def vip(organizer):
    # A published event a month away, with 50 VIP tickets at GHS 500
    start = timezone.now() + timedelta(days=30)
    event = Event.objects.create(
        organizer=organizer, title="Summit", slug="summit", venue_name="AICC",
        city="Accra", starts_at=start, ends_at=start + timedelta(hours=8),
        status=Event.Status.PUBLISHED,
    )
    return TicketType.objects.create(event=event, name="VIP", price="500.00", quantity=50)


def make_payment(buyer, ticket_type, minutes_ago):
    # A pending order for 2 VIP (GHS 1,000), with a payment started `minutes_ago` minutes ago
    order = Order.objects.create(buyer=buyer, total=Decimal("1000.00"))
    OrderItem.objects.create(order=order, ticket_type=ticket_type, quantity=2, unit_price=ticket_type.price)
    payment = Payment.objects.create(order=order, reference=f"{order.reference}-1", amount=order.total)
    # created_at is set automatically to "now", so move it back with an update
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=minutes_ago))
    payment.refresh_from_db()
    return payment


def paystack_says_success(payment):
    # What Paystack's verify call returns for a successful payment
    return {
        "status": "success",
        "reference": payment.reference,
        "amount": paystack.to_pesewas(payment.amount),
        "currency": "GHS",
        "paid_at": timezone.now().isoformat(),
    }


def test_lost_webhook_is_recovered(attendee, vip):
    payment = make_payment(attendee, vip, minutes_ago=5)

    with patch(VERIFY, return_value=paystack_says_success(payment)):
        recovered = check_pending_payments()  # called directly: runs here, no worker

    assert recovered == 1
    payment.refresh_from_db()
    payment.order.refresh_from_db()
    assert payment.status == Payment.Status.SUCCESS
    assert payment.order.status == Order.Status.PAID
    assert Ticket.objects.filter(order_item__order=payment.order).count() == 2  # tickets issued


def test_recent_payments_are_left_for_the_webhook(attendee, vip):
    make_payment(attendee, vip, minutes_ago=1)  # inside the 2-minute grace period

    with patch(VERIFY) as fake_verify:
        check_pending_payments()

    fake_verify.assert_not_called()  # we didn't bother Paystack


def test_payment_still_in_progress_is_left_alone(attendee, vip):
    payment = make_payment(attendee, vip, minutes_ago=5)

    with patch(VERIFY, return_value={"status": "ongoing", "reference": payment.reference}):
        check_pending_payments()

    payment.refresh_from_db()
    assert payment.status == Payment.Status.INITIALIZED  # we'll ask again next run


def test_long_abandoned_payment_is_marked_failed(attendee, vip):
    payment = make_payment(attendee, vip, minutes_ago=90)  # over an hour ago

    with patch(VERIFY, return_value={"status": "abandoned", "reference": payment.reference}):
        check_pending_payments()

    payment.refresh_from_db()
    assert payment.status == Payment.Status.FAILED


def test_one_paystack_error_does_not_stop_the_others(attendee, vip):
    first = make_payment(attendee, vip, minutes_ago=6)   # checked first (oldest)
    second = make_payment(attendee, vip, minutes_ago=5)

    # Paystack times out on the first check, then answers the second normally
    responses = [paystack.PaystackError("timeout"), paystack_says_success(second)]
    with patch(VERIFY, side_effect=responses):
        recovered = check_pending_payments()

    assert recovered == 1
    first.refresh_from_db()
    second.order.refresh_from_db()
    assert first.status == Payment.Status.INITIALIZED  # will be tried again next run
    assert second.order.status == Order.Status.PAID    # wasn't held up by the first