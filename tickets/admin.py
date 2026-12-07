from django.contrib import admin

from .models import Ticket


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ["code", "status", "order_item", "checked_in_at", "created_at"]
    list_filter = ["status"]
    search_fields = ["code", "order_item__order__reference", "order_item__order__buyer__email"]
    readonly_fields = ["order_item", "code", "checked_in_at", "created_at"]