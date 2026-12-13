# Kasho · كاشو

**A point of sale for restaurants in Syria, rented monthly: a cashier app, an owner dashboard, and ordering from the customer's phone.**

🔗 **Live demo:** Owner dashboard [kasho.kasemalkhalaf.org/dashboard](https://kasho.kasemalkhalaf.org/dashboard/login) · Cashier app [kasho.kasemalkhalaf.org/pos](https://kasho.kasemalkhalaf.org/pos/) · Customer menu [kasho.kasemalkhalaf.org/m/yasmine](https://kasho.kasemalkhalaf.org/m/yasmine)
The demo account is shown on the sign-in page.

![Kasho cashier app: the dining room](docs/cashier.jpg)

![Kasho owner dashboard](docs/dashboard.jpg)

| Customer menu | Paying with Teryaq Bank |
|---|---|
| ![](docs/menu.png) | ![](docs/teryaq-pay.png) |

- **Cashier app:** take orders for a table, takeaway or delivery, print the kitchen ticket, take payment in Syrian pounds, dollars or by card, and open and close shifts with a cash count. Orders reach the server once, even on a weak connection.
- **Dining room:** a floor plan of each hall that shows which tables are busy, how long they have sat and their bill so far; a bill can be moved to another table.
- **Customers order from their phones:** from a link, or by scanning the QR code on their table. They can pay with **Teryaq Bank**, and the money goes straight to the restaurant.
- **Stock:** recipes for each dish, so materials are deducted with every sale, and purchases from suppliers.
- **Staff and payroll:** roles and PINs, attendance on the device, and monthly, daily or hourly pay.
- **Owner dashboard:** sales by day, hour, dish and employee, the menu with photos, and a subscription per restaurant.

Built with Python, Django REST Framework and Flutter, and runs in Docker.

Pays through [Teryaq Bank](https://github.com/KasemMAlkhalaf/teryaq-bank).
