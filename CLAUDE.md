# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

TicketGH: a Django REST Framework API for selling event tickets in Ghana. Organizers publish events with ticket types, and attendees reserve seats and pay through Paystack in GHS. One ticket is issued per seat once an order is paid. All routes live under `/api/v1/` (see `config/urls.py`).

## Commands

The project runs on Windows with a local `venv/`. Settings come from `.env` (copy `.env.example`): `SECRET_KEY`, `DEBUG`, `DATABASE_URL` (PostgreSQL), `PAYSTACK_SECRET_KEY`, and optionally `ALLOWED_HOSTS` (needed when testing webhooks through a tunnel).

```
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver

pytest                                   # all tests (pytest-django; config in pytest.ini)
pytest payments/tests.py                 # one file
pytest payments/tests.py::test_name      # one test
pytest -k webhook                        # by name
pytest --cov                             # with coverage
```

Tests are found in `tests.py` and `test_*.py`. Shared fixtures are in the root `conftest.py`: `api_client`, `organizer`, `other_organizer` and `attendee`. Tests need a reachable PostgreSQL database, because the locking logic depends on `select_for_update`. `orders/test_concurrency.py` uses `django_db(transaction=True)` with real threads to prove the API cannot oversell. Tests never call Paystack: they patch `payments.paystack.initialize_transaction` with `unittest.mock.patch`.

## Architecture

**Apps:** `users` (custom `User`: email login, no username, `role` is attendee or organizer), `events` (Event, TicketType), `orders` (Order, OrderItem), `payments` (Payment, Paystack client, webhook), `tickets` (Ticket, one per seat), `core` (health check).

**Business logic lives in each app's `services.py`, not in views or serializers.** Views stay thin: they check permissions and scope querysets to the current user, then call a service. Services raise DRF exceptions (`ValidationError`, or custom `APIException` subclasses such as `SoldOut` (409) and `PaymentUnavailable` (502)).

**Seat availability is computed, never stored.** `TicketType.available` = `quantity` minus seats on PAID orders and on PENDING orders whose `expires_at` hasn't passed. When a hold expires, its seats go back on sale automatically, even before any cleanup job runs.

**Order lifecycle:** `reserve_tickets` creates a PENDING order that holds the seats for 10 minutes (`RESERVATION_MINUTES`). The rules: at most 10 tickets per order, one event per order, and each ticket type appears once. Paying goes through these steps:
1. `start_payment` creates a `Payment` attempt with reference `<order.reference>-<n>` and gets a Paystack `authorization_url`. If the buyer presses Pay again, they get back the attempt that is already INITIALIZED.
2. Paystack POSTs `charge.success` to `/api/v1/payments/paystack/webhook/`. The view checks the HMAC-SHA512 signature against the raw body, then calls `confirm_payment`.
3. `confirm_payment` is idempotent. It checks that the currency is GHS and that the amount matches in pesewas (`paystack.to_pesewas`). It then marks the order PAID and calls `tickets.services.issue_tickets`, or marks it REFUND_PENDING if: the event was cancelled, the buyer paid after the deadline, another attempt already paid, or the seats were resold after the hold lapsed.

`events.services.cancel_event` cancels the event and moves paid orders to REFUND_PENDING. It also moves pending orders to EXPIRED and voids VALID tickets.

**Locking convention (prevents overselling and deadlocks):** any code that changes seat counts or order state runs inside `@transaction.atomic`. It locks rows with `select_for_update`, always in this order: **TicketType rows first (ordered by id, `of=("self",)`), then the Order**. Keep this order in any new code that touches these tables.

**Money:** amounts are `Decimal` with 2 places in GHS. Convert to integer pesewas only at the Paystack boundary. `Payment.provider_response` stores Paystack's raw payload for audits. Money-related foreign keys use `on_delete=PROTECT`.

**Auth:** JWT (simplejwt, 15-minute access and 7-day refresh tokens) plus session auth for the admin. `IsAuthenticated` is the default for every endpoint. Organizer-only actions use `events.permissions.IsOrganizer` / `IsEventOwner`. Querysets for orders and payments are filtered to `request.user`, so another user's reference returns 404 rather than 403.

**Background jobs (in progress):** `settings.CELERY_BEAT_SCHEDULE` runs `orders.tasks.expire_overdue_orders` every 60 seconds to mark lapsed PENDING orders as EXPIRED. Celery is not yet in `requirements.txt`, and there is no `config/celery.py` yet.

## Conventions

- Code comments are in plain English and explain the *why*, often citing "spec rule N" or "spec section N". Keep that style.
- Pass `update_fields` to `save()`, and include `"updated_at"`.
- Short codes such as order references (`TGH-XXXXXXXX`) use an alphabet without look-alike characters (`REFERENCE_ALPHABET`). Ticket codes are UUID4.
