from django.db import transaction

from .models import Ticket
from .tasks import send_ticket_email


def issue_tickets(order):
    # Create one ticket per seat on a paid order. Safe to call twice.
    if Ticket.objects.filter(order_item__order=order).exists():
        return []  # already issued: do nothing (and no second email)

    new_tickets = [
        Ticket(order_item=item)
        for item in order.items.all()
        for _ in range(item.quantity)  # 3 x VIP -> 3 tickets
    ]
    created = Ticket.objects.bulk_create(new_tickets)  # all saved in one database command

    # Email the tickets in the background, but only once the payment is saved for good
    transaction.on_commit(lambda: send_ticket_email.delay(order.id))
    return created