from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from events.models import Event, TicketType
from events.services import cancel_event
from orders.models import Order, OrderItem
from payments import paystack
from payments.models import Payment
from payments.services import confirm_payment
from tickets.models import Ticket

# Every test in this file may use the (temporary) test database
pytestmark = pytest.mark.django_db


@pytest.fixture
def event(organizer):
    # A published event a month away
    start = timezone.now() + timedelta(days=30)
    return Event.objects.create(
        organizer=organizer, title="Summit", slug="summit", venue_name="AICC",
        city="Accra", starts_at=start, ends_at=start + timedelta(hours=8),
        status=Event.Status.PUBLISHED,
    )


@pytest.fixture
def payment(event, attendee):
    # An order for 2 VIP + 1 Regular (GHS 1,150), with a payment attempt
    vip = TicketType.objects.create(event=event, name="VIP", price="500.00", quantity=50)
    regular = TicketType.objects.create(event=event, name="Regular", price="150.00", quantity=100)
    order = Order.objects.create(buyer=attendee, total=Decimal("1150.00"))
    OrderItem.objects.create(order=order, ticket_type=vip, quantity=2, unit_price=vip.price)
    OrderItem.objects.create(order=order, ticket_type=regular, quantity=1, unit_price=regular.price)
    return Payment.objects.create(order=order, reference=f"{order.reference}-1", amount=order.total)


def paystack_data(payment, paid_at=None):
    # The "data" part of a charge.success webhook for this payment
    return {
        "reference": payment.reference,
        "amount": paystack.to_pesewas(payment.amount),
        "currency": "GHS",
        "paid_at": (paid_at or timezone.now()).isoformat(),
    }


def test_paying_issues_one_ticket_per_seat(payment):
    confirm_payment(paystack_data(payment))

    tickets = Ticket.objects.filter(order_item__order=payment.order)
    assert tickets.count() == 3                                # 2 VIP + 1 Regular
    assert all(t.status == Ticket.Status.VALID for t in tickets)
    assert len({t.code for t in tickets}) == 3                 # every code is different


def test_confirming_twice_does_not_issue_extra_tickets(payment):
    confirm_payment(paystack_data(payment))
    confirm_payment(paystack_data(payment))  # Paystack resends the message

    assert Ticket.objects.count() == 3


def test_late_payment_gets_no_tickets(payment):
    too_late = payment.order.expires_at + timedelta(minutes=5)

    confirm_payment(paystack_data(payment, paid_at=too_late))

    assert Ticket.objects.count() == 0


def test_cancelling_the_event_cancels_its_tickets(payment, event):
    confirm_payment(paystack_data(payment))

    cancel_event(event)

    assert Ticket.objects.filter(status=Ticket.Status.VALID).count() == 0
    assert Ticket.objects.filter(status=Ticket.Status.CANCELLED).count() == 3


def test_buyers_see_only_their_own_tickets(api_client, payment, organizer):
    confirm_payment(paystack_data(payment))

    # The buyer sees all 3
    api_client.force_authenticate(user=payment.order.buyer)
    mine = api_client.get(reverse("my-tickets"))
    # Someone else sees none
    api_client.force_authenticate(user=organizer)
    theirs = api_client.get(reverse("my-tickets"))

    assert mine.status_code == 200
    assert mine.data["count"] == 3
    assert mine.data["results"][0]["event_title"] == "Summit"
    assert theirs.data["count"] == 0


def test_tickets_require_login(api_client):
    response = api_client.get(reverse("my-tickets"))

    assert response.status_code == 401