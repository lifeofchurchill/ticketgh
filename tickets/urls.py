from django.urls import path

from . import views

urlpatterns = [
    # GET: your tickets
    path("tickets/", views.MyTicketListView.as_view(), name="my-tickets"),
]