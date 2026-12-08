from datetime import timedelta

import pytest
from django.utils import timezone

from orders.models import Order
from orders.tasks import expire_overdue_orders

# Every test in this file may use the (temporary) test database
pytestmark = pytest.mark.django_db


def test_only_overdue_pending_orders_are_expired(attendee):
    past = timezone.now() - timedelta(minutes=1)
    overdue = Order.objects.create(buyer=attendee, expires_at=past)             # should expire
    fresh = Order.objects.create(buyer=attendee)                                # still has time
    paid = Order.objects.create(buyer=attendee, status=Order.Status.PAID, expires_at=past)  # never touched

    changed = expire_overdue_orders()  # called directly: runs right here, no worker needed

    assert changed == 1
    for order in (overdue, fresh, paid):
        order.refresh_from_db()
    assert overdue.status == Order.Status.EXPIRED
    assert fresh.status == Order.Status.PENDING
    assert paid.status == Order.Status.PAID


def test_running_the_job_again_changes_nothing(attendee):
    Order.objects.create(buyer=attendee, expires_at=timezone.now() - timedelta(minutes=1))

    expire_overdue_orders()

    assert expire_overdue_orders() == 0  # nothing left to tidy