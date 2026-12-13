# Kasho POS (Flutter)

Cashier app for Android tablets/phones, Windows and web. Arabic, RTL, Kasho brand.

- First run: the owner or a manager signs in once and registers the device to a branch.
- Staff sign in with their PIN; the token lives in memory only.
- 📱 in the top bar: customers' orders from the table QR or the restaurant's link (count on the badge, a sound when one arrives); accept sends it to the kitchen and prints the ticket.
- Paying: «ترياق بنك» (when the restaurant set it up and the device is online) shows a QR the customer scans with the Teryaq Bank app; the dialog closes by itself when the bank confirms. Works for a new order, an order from «طلبات اليوم» and a table's bill.
- «حضور / انصراف» on the PIN screen checks the typed PIN in or out (`/api/device/attendance`) without signing in; needs the internet.
- Menu → cart (sizes, add-ons, notes) → pay in SYP / USD / card → receipt. Orders can also be sent unpaid and paid later from "طلبات اليوم".
- Hall (الصالة): the branch's floors drawn as a plan. Free tables are white; busy ones are coloured by the kitchen (cooking, food ready, eating) and show the bill so far and how long they've sat. Tap a free table to order for it; tap a busy one to add a round, print or pay the whole bill, or move it to another table. Managers draw the plan (drag, resize from the corner, walls, counter, doors, plants, several floors) from the pencil button.
- Shift: open with the drawer cash, close with the counted cash; shows the difference.

```bash
flutter test                                                   # unit + widget tests (fake server)
KASHO_LIVE=http://127.0.0.1:8000 flutter test test/live_server_test.dart   # against a real seed_demo server
flutter run -d chrome
```
