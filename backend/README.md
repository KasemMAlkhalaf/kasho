# Kasho backend

Django + DRF API for Kasho, a restaurant POS sold as a monthly subscription.

## Run locally

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
set DJANGO_DEBUG=1            # SQLite, dev secret key
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py seed_demo --sales 14   # fictional "مطعم الياسمين" + 2 weeks of invented sales
.venv/Scripts/python manage.py seed_platform          # Kasho-team login + fictional customers in every subscription state
.venv/Scripts/python manage.py runserver
.venv/Scripts/python manage.py test apps
```

Set `DJANGO_CORS_ORIGINS` for the web app's origin in production. Item photos live in `media/` (`KASHO_MEDIA_ROOT`); Django serves them with DEBUG or `KASHO_SERVE_MEDIA=1`, otherwise the web server must. Production also needs `DJANGO_SECRET_KEY`, `DATABASE_URL` (PostgreSQL), `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`.

## Sign-in

| Who | How | Token |
|---|---|---|
| Owner / manager | `POST /api/auth/login` `{phone, password}` | 30 days, all their restaurants |
| Cashier / waiter / kitchen | `POST /api/auth/pin` `{pin}` + header `X-Device-Key: kd_…` | 12 hours, one person on one device |

Send `Authorization: Bearer <token>`. `POST /api/auth/logout`, `GET /api/me`.

## API (`/api/restaurants/<id>/…`)

| Path | Methods | Notes |
|---|---|---|
| `/api/restaurants` | GET, POST | my restaurants / open a new one (phone sign-in only) |
| `` (the restaurant) | GET, PATCH | name, phone, address, `usd_rate` |
| `/branches` | GET, POST, PATCH | never deleted |
| `/staff` | GET, POST, PATCH | roles owner, manager, cashier, waiter, kitchen; PIN write-only |
| `/devices` | GET, POST, `/<id>/deactivate` | `device_key` shown once on POST |
| `/categories`, `/items`, `/modifier-groups` | CRUD | items carry `sizes`; groups carry `modifiers` |
| `/items/<id>/image` | POST, DELETE | multipart `image`: shrunk to one JPEG ≤ 800 px (new file name each time); the item's `image` is its URL |
| `/menu` | GET | whole active menu + `version`, for offline caching |
| `/orders` | GET, POST | `?status=&date=&branch=`; POST `{client_uuid, type, table, lines[{item,size,modifiers,qty,note}], payments?}` — prices come from the menu, a repeated `client_uuid` returns the same order; `table_id` sends it to a table on the plan |
| `/orders/<id>/pay`, `/orders/<id>/cancel` | POST | pay the whole remainder (SYP/USD cash, card); cancelling a paid order needs owner/manager + reason |
| `/shifts`, `/shifts/current`, `/shifts/open`, `/shifts/<id>/close` | GET, POST | one open drawer per branch; close returns expected vs counted cash |
| `/floors` | GET, POST | the branch's plan: floors with tables, walls, counter, doors, plants (1200×800 plan units) |
| `/floors/<id>`, `/floors/<id>/layout` | PATCH, DELETE, PUT | rename or remove a floor; PUT replaces the floor's whole layout (managers; a busy table can't be removed) |
| `/tables/status` | GET | busy tables now: open orders, total, since, waiter, least advanced kitchen state |
| `/tables/<id>`, `/tables/<id>/pay`, `/tables/<id>/move` | GET, POST | the table's open orders; pay them all at once; move them to another table |
| `/customer-orders`, `/customer-orders/<id>/accept\|reject` | GET, POST | customers' orders waiting for staff (`{reason}` on reject) |
| `/orders/<id>/teryaq`, `/tables/<id>/teryaq`, `/teryaq/<intent>`, `/teryaq/<intent>/cancel` | POST, GET | a Teryaq Bank payment request for an order or a table's bill; its state (asks the bank if needed) |
| `/api/device/attendance` | POST | `X-Device-Key` + `{pin}`: checks the person in, or out if they're in → `{name, action: in\|out, at, hours}` (no sign-in) |

Any member can read; writes need owner or manager. Only an owner manages owners
and managers, and the last owner can't be removed. A restaurant you don't
belong to answers 404. Changing a PIN, deactivating a person or a device
signs them out everywhere.

## Owner dashboard

`/dashboard/` — server-rendered pages for owners and managers (phone + password, session login):
sales overview with charts, orders, shifts and drawer differences, menu editing, staff, devices, settings
(today's USD rate, branches). Forms go through the same serializers as the API.

### Warehouse (`/dashboard/r/<id>/stock…`, apps/inventory)

- **Materials** with a unit (kg, g, l, ml, piece, pack), a minimum, and an average cost.
- **Recipes**: what one item uses (per size if needed) and what an add-on uses. The recipes page
  shows each item's material cost, profit and cost %.
- **Stock is a ledger** of moves per branch: purchase, sale, cancelled-order return, waste, count
  correction, transfer between branches. Every sale takes its recipe at the material's current cost.
  An order cancelled before the kitchen starts gives the materials back; after that they count as a loss.
- **Purchases**: an invoice adds stock and updates the average cost; what wasn't paid is owed to the
  supplier and can be paid later.
- **Counts**: type what's on the shelf; the stock is set to it and the gap is valued.
- The stock page shows material cost, gross profit and losses (waste, count gaps, cancelled orders)
  for the last 30 days.

### Attendance and wages (`/dashboard/r/<id>/payroll`, `/attendance`, apps/payroll)

- Each employee is paid **monthly**, **daily** (days with attendance × rate) or **hourly** (hours × rate),
  set on their staff page (owner only).
- Staff check in and out on the cashier device with their PIN («حضور / انصراف» on the PIN screen,
  online only). A check-in left open over 18 h counts as a forgotten check-out and isn't paid until
  fixed. Owners and managers can fix or add records by hand.
- Advances, bonuses and deductions per month. «صرف» freezes that month's numbers for the employee;
  undo it to recount. The pay sheet is owner-only.
- `seed_demo` adds demo materials, recipes, a purchase and wages (`--empty-stock` skips them).

## Subscriptions and Kasho's own page

`/platform/` is for the Kasho team (users with `is_staff`); everyone else gets a 404. Sign in at the
same `/dashboard/login`. Locally `seed_platform` makes `0944000000` / `kasho-team-2026`; in production
create the account with `manage.py createsuperuser`.

- **Plans** (`/platform/plans`): monthly price in USD, max active branches and devices (0 = no limit).
  The three starting plans are placeholders. Limits don't apply during the free trial.
- **Every new restaurant** gets a free trial (`KASHO_TRIAL_DAYS`, default 14) on the default plan.
  From `/platform/restaurants/new` you pick the plan and the trial length.
- **State** comes from the dates; no cron job: `trial` → `active` (paid) → `overdue` (cover ended, still
  works for `KASHO_GRACE_DAYS`, default 5, with a warning) → `expired`. `suspended` is set by hand.
- **Expired or suspended**: PIN sign-in answers 402 with the reason, staff tokens stop working, new
  orders and shifts are refused, and offline orders are only accepted if taken before the cut-off. The
  owner's dashboard stays open with a banner. The device keeps the last `blocks_at` it heard, so it
  also stops working offline after that.
- **Payments** are recorded by hand (USD or SYP, cash or transfer). Each one adds months after the
  current cover (or from today if it ran out). Only the latest payment can be undone.
- `/api/device/status`, `/api/auth/pin` and `/api/me` (PIN sign-in) include `subscription`:
  `{status, label, plan, access_until, days_left, blocked, blocks_at, warning}`.


## Customers order from their phones (apps/online)

A light web app (no install needed, can be added to the home screen), served by Django:

- `/m/<slug>`: the restaurant's link. Menu, pickup or delivery (with a fee and a minimum), name and phone.
- `/t/<qr>`: from the QR on a table. Order to that table, see the table's bill and pay it.
- `/o/<token>`: the customer follows their order (waiting, accepted, preparing, ready) or pays.

The owner turns each part on or off in the dashboard (**📲 طلبات الزبائن**):
- ordering from the link, pickup, delivery;
- ordering from the table QR;
- whether QR orders need a cashier's approval;
- whether the customer sees and pays the table's bill;
- paying at the restaurant, and paying with Teryaq Bank.

The same page prints every table's QR. Each table has a hard-to-guess token, so nobody can order to a table
from home, and the owner can give a table a new one at any time.

- A customer order waits (`CustomerOrder`) and only becomes a real order (numbered, in the kitchen, taking stock)
  when a staff member accepts it, or straight away when it's paid with Teryaq Bank (or approval is off for QR).
- Staff accept or reject from the cashier app (📱 button with a count; `device/status` gives `customer_orders`)
  or from the dashboard. A rejected order shows the reason to the customer.
- Public endpoints are under `/api/public/…` with their own throttles (`public`, `public_order`).

### Teryaq Bank payments

Each restaurant is its own **merchant** at Teryaq Bank, so the money goes straight to the restaurant's merchant
wallet, never through Kasho. The owner makes an API key in the Teryaq Bank app, sets the webhook to
`<this server>/api/online/teryaq/webhook/<restaurant id>` (shown in the dashboard), and pastes the key and the
webhook secret into the dashboard. The secret is never shown back.

- Payments are bank payment requests (`BankPayment`). The customer opens `teryaqpay://pay/<id>` on their phone or scans the QR.
- The customer can pay: their own order (customer page), the table's whole bill (table page), or an order at the
  till (the cashier picks «ترياق بنك» and the QR shows on the cashier's screen).
- A payment counts only when the bank says so: its signed webhook (`Teryaq-Signature`, HMAC-SHA256, 5 min), or
  Kasho asking the bank (`GET payments/<id>`, at most every 3 s while someone is waiting). This means it also
  works when the webhook can't reach a local server.
- Amounts: Kasho's SYP has 2 decimals, the bank wants minor units of the same (old) pound: 45,000 ل.س = 4,500,000.
- Cancelling a paid order refunds the Teryaq part through the bank. If the bank refuses, nothing is cancelled.
  Money that arrives for orders already paid or cancelled meanwhile is refunded automatically.
- Teryaq payments aren't cash: they're kept out of the drawer count, and shown as their own line in the day's sales.
- Settings: `TERYAQ_BANK_URL` (default `http://localhost:8200`), `TERYAQ_PAYMENT_TTL_MINUTES` (15),
  `KASHO_PUBLIC_URL` (the address printed in QR codes and the webhook; default: the address the page was opened on).
- Local try: run the bank (`teryaq-platform/teryaq-bank`, `docker compose up`), make a merchant key as
  `0999000032` (PIN `135792`) with webhook `http://host.docker.internal:8001/api/online/teryaq/webhook/1`, and paste it in.

## Running it on a server

`Dockerfile` builds one container (gunicorn + whitenoise, SQLite in the `/data` volume).
`deploy/compose.yaml` is the public demo at https://kasho.kasemalkhalaf.org: it joins the
Teryaq demo's Docker network, so Caddy proxies to it and Kasho talks to Teryaq Bank inside
the network. Settings come from `deploy/.env` (see `deploy/env.example`). If a `webroot/`
folder is present (the cashier app's web build in `webroot/pos`, built with
`--base-href /pos/`), it is served at `/pos/`.
