from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone

from events.models import Event, TicketType
from orders.models import Order, OrderItem
from tickets.models import Ticket
from tickets.services import issue_tickets
from tickets.tasks import send_ticket_email

# Every test in this file may use the (temporary) test database
pytestmark = pytest.mark.django_db


@pytest.fixture
def paid_order_without_tickets(organizer, attendee):
    # Kofi paid GHS 700 for 2 VIP + 1 Regular; tickets not issued yet
    start = timezone.now() + timedelta(days=30)
    event = Event.objects.create(
        organizer=organizer, title="Accra Jazz Night", slug="accra-jazz-night",
        venue_name="Alliance Francaise", city="Accra", starts_at=start,
        ends_at=start + timedelta(hours=4), status=Event.Status.PUBLISHED,
    )
    vip = TicketType.objects.create(event=event, name="VIP", price="300.00", quantity=20)
    regular = TicketType.objects.create(event=event, name="Regular", price="100.00", quantity=50)
    attendee.first_name = "Kofi"
    attendee.save()
    order = Order.objects.create(buyer=attendee, status=Order.Status.PAID, total=Decimal("700.00"))
    OrderItem.objects.create(order=order, ticket_type=vip, quantity=2, unit_price=vip.price)
    OrderItem.objects.create(order=order, ticket_type=regular, quantity=1, unit_price=regular.price)
    return order


@pytest.fixture
def paid_order(paid_order_without_tickets):
    # The same order, with its 3 tickets issued
    issue_tickets(paid_order_without_tickets)
    return paid_order_without_tickets


def test_ticket_email_has_one_qr_code_per_seat(paid_order, mailoutbox):
    result = send_ticket_email(paid_order.id)  # called directly: runs here, no worker

    assert result == "sent"
    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == [paid_order.buyer.email]
    assert paid_order.reference in email.subject
    assert "Hi Kofi" in email.body
    assert "Accra Jazz Night" in email.body
    # Every ticket's code is listed in the email
    for ticket in Ticket.objects.filter(order_item__order=paid_order):
        assert str(ticket.code) in email.body
    # One PNG image per seat; each attachment is (filename, content, mimetype)
    assert len(email.attachments) == 3
    for attachment in email.attachments:
        assert attachment[2] == "image/png"
        assert attachment[1].startswith(b"\x89PNG")  # every PNG file starts with these bytes


def test_no_email_for_an_order_that_is_no_longer_paid(paid_order, mailoutbox):
    paid_order.status = Order.Status.REFUND_PENDING  # e.g. the event was cancelled
    paid_order.save()

    result = send_ticket_email(paid_order.id)

    assert result == "skipped"
    assert len(mailoutbox) == 0


def test_issuing_tickets_queues_exactly_one_email_after_commit(
    paid_order_without_tickets, django_capture_on_commit_callbacks
):
    order = paid_order_without_tickets

    # Replace .delay so no real job goes to Redis; just record that it was called
    with patch("tickets.services.send_ticket_email.delay") as fake_delay:
        with django_capture_on_commit_callbacks(execute=True):
            issue_tickets(order)
        with django_capture_on_commit_callbacks(execute=True):
            issue_tickets(order)  # Paystack resent the message: tickets already exist

    fake_delay.assert_called_once_with(order.id)  # one email, for this order, after commit