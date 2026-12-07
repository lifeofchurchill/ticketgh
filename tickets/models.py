import uuid

from django.db import models


# One seat: what a person shows at the gate
class Ticket(models.Model):
    class Status(models.TextChoices):
        VALID = "valid", "Valid"              # ready to be scanned
        USED = "used", "Used"                 # already scanned at the gate (Phase 4)
        CANCELLED = "cancelled", "Cancelled"  # the event was cancelled

    order_item = models.ForeignKey(
        "orders.OrderItem",
        on_delete=models.PROTECT,  # tickets are proof of purchase: never delete their line
        related_name="tickets",
    )
    code = models.UUIDField(
        default=uuid.uuid4,  # a new random code for each ticket (no brackets!)
        unique=True,
        editable=False,
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.VALID
    )
    checked_in_at = models.DateTimeField(null=True, blank=True)  # set when scanned (Phase 4)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.code} ({self.status})"