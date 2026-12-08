import io

import segno
from django.core.mail import EmailMessage
from django.utils.text import slugify

from .models import Ticket


def qr_png(text):
    # Draw a QR code for this text and return it as PNG image bytes
    buffer = io.BytesIO()  # an in-memory "file" to save the image into
    segno.make(text, error="m").save(buffer, kind="png", scale=8, border=4)
    return buffer.getvalue()


def build_ticket_email(order):
    # The email a buyer receives: event details, a list of tickets, one QR code per seat
    tickets = list(
        Ticket.objects.filter(order_item__order=order)
        .select_related("order_item__ticket_type__event")
        .order_by("order_item__id", "id")
    )
    event = tickets[0].order_item.ticket_type.event
    name = order.buyer.first_name or "there"  # "Hi there" if we don't know their name

    # One line per ticket: "1. VIP - 3f2b8c1e-..."
    lines = [
        f"{number}. {ticket.order_item.ticket_type.name} - {ticket.code}"
        for number, ticket in enumerate(tickets, start=1)
    ]
    body = (
        f"Hi {name},\n\n"
        f"Thank you for your order {order.reference}. Your tickets are attached,\n"
        f"one QR code per seat.\n\n"
        f"{event.title}\n"
        f"{event.venue_name}, {event.city}\n"
        f"{event.starts_at:%A %d %B %Y, %H:%M} GMT\n\n"
        "Your tickets:\n" + "\n".join(lines) + "\n\n"
        "Show each QR code at the gate. Each code can be used once.\n\n"
        "TicketGH"
    )

    message = EmailMessage(
        subject=f"Your tickets for {event.title} ({order.reference})",
        body=body,
        to=[order.buyer.email],
    )
    # Attach each ticket's QR code as its own image, e.g. ticket-1-vip.png
    for number, ticket in enumerate(tickets, start=1):
        filename = f"ticket-{number}-{slugify(ticket.order_item.ticket_type.name)}.png"
        message.attach(filename, qr_png(str(ticket.code)), "image/png")
    return message