from rest_framework import generics, permissions

from .models import Ticket
from .serializers import TicketSerializer


# GET /api/v1/tickets/ : the logged-in user's tickets
class MyTicketListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = TicketSerializer

    def get_queryset(self):
        # Only tickets from your own orders, with their event details fetched in the same query
        return (
            Ticket.objects.filter(order_item__order__buyer=self.request.user)
            .select_related("order_item__ticket_type__event", "order_item__order")
            .order_by("order_item__ticket_type__event__starts_at")  # soonest event first
        )