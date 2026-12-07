from rest_framework import serializers

from .models import Ticket


# One ticket, with everything a buyer needs on the day
class TicketSerializer(serializers.ModelSerializer):
    event_title = serializers.CharField(source="order_item.ticket_type.event.title", read_only=True)
    venue_name = serializers.CharField(source="order_item.ticket_type.event.venue_name", read_only=True)
    starts_at = serializers.DateTimeField(source="order_item.ticket_type.event.starts_at", read_only=True)
    ticket_type = serializers.CharField(source="order_item.ticket_type.name", read_only=True)
    order_reference = serializers.CharField(source="order_item.order.reference", read_only=True)

    class Meta:
        model = Ticket
        fields = [
            "code", "status", "ticket_type",
            "event_title", "venue_name", "starts_at", "order_reference",
        ]