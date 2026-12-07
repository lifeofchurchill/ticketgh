from .models import Ticket


def issue_tickets(order):
    # Create one ticket per seat on a paid order. Safe to call twice.
    if Ticket.objects.filter(order_item__order=order).exists():
        return []  # already issued: do nothing

    new_tickets = [
        Ticket(order_item=item)
        for item in order.items.all()
        for _ in range(item.quantity)  # 3 x VIP -> 3 tickets
    ]
    return Ticket.objects.bulk_create(new_tickets)  # all saved in one database command