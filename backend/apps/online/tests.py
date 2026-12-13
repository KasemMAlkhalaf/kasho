import json
import uuid
from datetime import timedelta
from decimal import Decimal as D
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.floors.models import Table
from apps.menu.models import Item
from apps.orders.models import Order, Payment, Shift
from apps.restaurants.models import Restaurant

from . import bank, services
from .models import BankPayment, CustomerOrder, settings_for


class FakeBank:
    """The parts of the Teryaq Bank merchant API Kasho uses."""

    def __init__(self):
        self.intents, self.refunds, self.calls, self.down = {}, [], [], False

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if self.down:
            raise OSError('down')
        if headers['Authorization'] != 'Bearer key_1.secret':
            return 401, {'error': {'code': 'unauthenticated', 'message': 'Unauthenticated.'}}
        path = url.split('/merchant-api/')[1]
        if method == 'POST' and path == 'payments':
            if any(not isinstance(v, str) for v in body.get('metadata', {}).values()):
                return 422, {'error': {'code': 'validation_failed', 'message': 'metadata must be strings'}}
            pid = f'pi_{len(self.intents) + 1}'
            self.intents[pid] = {'id': pid, 'status': 'requires_payment', 'amount_minor': body['amount_minor'],
                                 'reference': body['reference'], 'qr_payload': f'teryaqpay://pay/{pid}',
                                 'expires_at': (timezone.now() + timedelta(minutes=15)).isoformat()}
            return 201, {'data': self.intents[pid]}
        if method == 'GET' and path.startswith('payments?'):
            return 200, {'data': []}
        pid = path.split('/')[1]
        if pid not in self.intents:
            return 404, {'error': {'message': 'not found'}}
        if path.endswith('/refunds'):
            self.refunds.append((pid, body['amount_minor']))
            return 201, {'data': {'id': f're_{len(self.refunds)}'}}
        if path.endswith('/cancel'):
            self.intents[pid]['status'] = 'cancelled'
        return 200, {'data': self.intents[pid]}

    def pay(self, pid):
        self.intents[pid]['status'] = 'succeeded'
        return self.intents[pid]


class OnlineTests(TestCase):
    def setUp(self):
        cache.clear()
        out = StringIO()
        call_command('seed_demo', empty_stock=True, stdout=out)
        self.key = next(line.split()[-1] for line in out.getvalue().splitlines() if 'kd_' in line)
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.branch = self.r.branches.get(name='الفرع الرئيسي')
        self.cashier = self.r.memberships.get(display_name='سامر')
        self.s = settings_for(self.r)
        self.s.app_enabled = self.s.qr_enabled = self.s.delivery_enabled = True
        self.s.delivery_fee = D('10000')
        self.s.teryaq_enabled, self.s.teryaq_api_key, self.s.teryaq_webhook_secret = True, 'key_1.secret', 'whsec_x'
        self.s.save()
        self.bank = FakeBank()
        self._old, bank.transport = bank.transport, self.bank
        self._every, services.ASK_BANK_EVERY = services.ASK_BANK_EVERY, timedelta(0)
        self.item = Item.objects.get(restaurant=self.r, name='شيش طاووق')  # 45,000
        self.table = Table.objects.filter(floor__branch=self.branch, kind='table').first()
        self.c = APIClient()

    def tearDown(self):
        bank.transport, services.ASK_BANK_EVERY = self._old, self._every

    def place(self, path=None, **kw):
        body = {'lines': [{'item': self.item.id, 'qty': 2}], 'pay': 'restaurant', 'name': 'سارة',
                'phone': '0944123456', **kw}
        return self.c.post(path or f'/api/public/r/{self.s.slug}/orders', body, format='json')

    def staff(self):
        c = APIClient()
        c.credentials(HTTP_X_DEVICE_KEY=self.key)
        token = c.post('/api/auth/pin', {'pin': '1111'}, format='json').data['token']
        c.credentials(HTTP_X_DEVICE_KEY=self.key, HTTP_AUTHORIZATION=f'Bearer {token}')
        return c

    def webhook(self, event, secret='whsec_x'):
        body = json.dumps(event).encode()
        return self.c.post(f'/api/online/teryaq/webhook/{self.r.id}', body, content_type='application/json',
                           HTTP_TERYAQ_SIGNATURE=bank.sign(body, secret))

    # ---------- the customer's page ----------

    def test_pages_show_menu_and_what_is_on(self):
        d = self.c.get(f'/api/public/r/{self.s.slug}').data
        self.assertEqual(d['restaurant']['ways'], ['pickup', 'delivery'])
        self.assertEqual(d['restaurant']['pay'], ['teryaq', 'restaurant'])
        self.assertTrue(any(i['name'] == 'شيش طاووق' for c in d['menu']['categories'] for i in c['items']))
        t = self.c.get(f'/api/public/t/{self.table.qr_token}').data
        self.assertEqual((t['table']['name'], t['restaurant']['ways']), (self.table.name, ['table']))
        self.assertEqual(self.c.get('/api/public/t/guess').status_code, 404)
        self.assertEqual(self.c.get(f'/t/{self.table.qr_token}').status_code, 200)
        self.assertContains(self.c.get(f'/m/{self.s.slug}'), 'customer.js')

    def test_owner_can_switch_ordering_off(self):
        self.s.qr_enabled = False
        self.s.save()
        r = self.place(f'/api/public/t/{self.table.qr_token}/orders')
        self.assertEqual(r.status_code, 400)
        self.assertIn('متوقف', str(r.data))
        self.assertFalse(self.c.get(f'/api/public/t/{self.table.qr_token}').data['restaurant']['ordering'])
        self.s.app_enabled = False
        self.s.save()
        self.assertEqual(self.place(kind='pickup').status_code, 400)
        self.assertEqual(CustomerOrder.objects.count(), 0)

    def test_pickup_waits_for_the_cashier_then_goes_to_the_kitchen(self):
        r = self.place(kind='pickup')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['status'], r.data['total']), ('pending', '90000.00'))
        token = r.data['token']
        staff = self.staff()
        base = f'/api/restaurants/{self.r.id}'
        pending = staff.get(f'{base}/customer-orders').data
        self.assertEqual([p['name'] for p in pending], ['سارة'])
        st = staff.get('/api/device/status').data
        self.assertEqual((st['customer_orders'], st['teryaq']), (1, True))
        out = staff.post(f'{base}/customer-orders/{pending[0]["id"]}/accept').data
        o = Order.objects.get(pk=out['order'])
        self.assertEqual((o.source, o.customer_name, o.total, o.status, o.created_by), ('app', 'سارة', D('90000'), 'open', self.cashier))
        t = self.c.get(f'/api/public/orders/{token}').data
        self.assertEqual((t['stage'], t['number']), ('new', o.number))
        Order.objects.filter(pk=o.pk).update(kitchen_status='ready')
        self.assertEqual(self.c.get(f'/api/public/orders/{token}').data['stage'], 'ready')

    def test_reject_tells_the_customer_why(self):
        token = self.place(kind='pickup').data['token']
        co = CustomerOrder.objects.get()
        self.staff().post(f'/api/restaurants/{self.r.id}/customer-orders/{co.id}/reject', {'reason': 'خلص الدجاج'},
                          format='json')
        t = self.c.get(f'/api/public/orders/{token}').data
        self.assertEqual((t['stage'], t['reject_reason']), ('rejected', 'خلص الدجاج'))
        self.assertFalse(Order.objects.exists())

    def test_delivery_needs_address_and_adds_the_fee(self):
        self.assertEqual(self.place(kind='delivery').status_code, 400)
        r = self.place(kind='delivery', address='المزة، شارع الجلاء، بناية 4')
        self.assertEqual(r.data['total'], '100000.00')
        co = CustomerOrder.objects.get()
        o = services.accept(co, self.cashier).order
        self.assertEqual((o.type, o.delivery_fee, o.total, o.address), ('delivery', D('10000'), D('100000'), 'المزة، شارع الجلاء، بناية 4'))

    def test_table_order_without_approval_goes_straight_in(self):
        self.s.qr_approval = False
        self.s.save()
        r = self.place(f'/api/public/t/{self.table.qr_token}/orders', name='')
        self.assertEqual(r.data['status'], 'accepted')
        o = Order.objects.get()
        self.assertEqual((o.table_ref, o.source, o.created_by), (self.table, 'qr', None))
        self.assertEqual(o.taken_by, 'QR الطاولة')
        status = self.staff().get(f'/api/restaurants/{self.r.id}/tables/status').data
        self.assertEqual(status[0]['waiter'], 'QR الطاولة')

    # ---------- Teryaq Bank ----------

    def test_pay_with_teryaq_by_webhook(self):
        r = self.place(f'/api/public/t/{self.table.qr_token}/orders', pay='teryaq')
        self.assertEqual(r.data['status'], 'awaiting_payment')
        pid = r.data['payment']['id']
        self.assertEqual(r.data['payment']['qr_payload'], f'teryaqpay://pay/{pid}')
        self.assertEqual(self.bank.intents[pid]['amount_minor'], 9_000_000)
        self.assertFalse(Order.objects.exists())
        self.assertEqual(self.webhook({'type': 'payment.succeeded', 'data': {'id': pid}}, secret='wrong').status_code, 400)
        self.assertFalse(Order.objects.exists())
        paid = self.bank.pay(pid)
        self.assertEqual(self.webhook({'type': 'payment.succeeded', 'data': paid}).status_code, 200)
        self.webhook({'type': 'payment.succeeded', 'data': paid})  # retried: nothing twice
        o = Order.objects.get()
        self.assertEqual((o.status, o.created_by, o.table_ref), ('paid', None, self.table))
        p = o.payments.get()
        self.assertEqual((p.method, p.amount, p.reference), ('teryaq', D('90000'), pid))
        self.assertEqual(self.c.get(f'/api/public/orders/{r.data["token"]}').data['paid'], True)

    def test_teryaq_without_webhook_asks_the_bank(self):
        r = self.place(kind='pickup', pay='teryaq')
        self.bank.pay(r.data['payment']['id'])
        t = self.c.get(f'/api/public/orders/{r.data["token"]}').data
        self.assertEqual((t['status'], t['paid']), ('accepted', True))

    def test_bank_down_or_bad_key_places_nothing(self):
        self.bank.down = True
        r = self.place(kind='pickup', pay='teryaq')
        self.assertEqual(r.status_code, 400)
        self.assertIn('ترياق', str(r.data))
        self.bank.down = False
        self.s.teryaq_api_key = 'key_1.wrong'
        self.s.save()
        self.assertIn('مفتاح', str(self.place(kind='pickup', pay='teryaq').data))
        self.assertEqual(CustomerOrder.objects.count(), 0)

    def test_expired_payment_can_be_tried_again(self):
        r = self.place(kind='pickup', pay='teryaq')
        pid = r.data['payment']['id']
        self.webhook({'type': 'payment.expired', 'data': {'id': pid}})
        t = self.c.get(f'/api/public/orders/{r.data["token"]}').data
        self.assertEqual(t['stage'], 'expired')
        t = self.c.post(f'/api/public/orders/{r.data["token"]}/pay').data
        self.assertEqual(t['status'], 'awaiting_payment')
        self.assertNotEqual(t['payment']['id'], pid)
        self.bank.pay(t['payment']['id'])
        self.assertTrue(self.c.get(f'/api/public/orders/{r.data["token"]}').data['paid'])

    def test_cashier_takes_teryaq_at_the_till_and_cancel_refunds(self):
        staff = self.staff()
        base = f'/api/restaurants/{self.r.id}'
        staff.post(f'{base}/shifts/open', {'opening_syp': '0'}, format='json')
        o = staff.post(f'{base}/orders', {'client_uuid': str(uuid.uuid4()), 'lines': [{'item': self.item.id}]},
                       format='json').data
        bp = staff.post(f'{base}/orders/{o["id"]}/teryaq').data
        self.assertEqual(bp['amount'], '45000.00')
        self.assertEqual(staff.get(f'{base}/teryaq/{bp["id"]}').data['status'], 'pending')
        self.bank.pay(bp['id'])
        st = staff.get(f'{base}/teryaq/{bp["id"]}').data
        self.assertEqual((st['status'], st['orders'][0]['status']), ('succeeded', 'paid'))
        shift = Shift.objects.get()
        self.assertEqual(shift.totals()['cash_syp'], D('0'))  # nothing in the drawer
        owner = APIClient()
        owner.credentials(HTTP_X_DEVICE_KEY=self.key)
        m = self.r.memberships.get(role='owner')
        m.set_pin('9999')
        m.save()
        tok = owner.post('/api/auth/pin', {'pin': '9999'}, format='json').data['token']
        owner.credentials(HTTP_X_DEVICE_KEY=self.key, HTTP_AUTHORIZATION=f'Bearer {tok}')
        r = owner.post(f'{base}/orders/{o["id"]}/cancel', {'reason': 'غلط'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.bank.refunds, [(bp['id'], 4_500_000)])

    def test_cancel_stops_if_the_bank_cannot_refund(self):
        co = CustomerOrder.objects.get(token=self.place(kind='pickup', pay='teryaq').data['token'])
        pid = co.bank_payments.get().intent_id
        self.bank.pay(pid)
        services.apply(pid, 'succeeded')
        order = Order.objects.get()
        self.bank.down = True
        owner = self.r.memberships.get(role='owner')
        from apps.orders.services import cancel_order
        from rest_framework.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            cancel_order(order, owner, 'غلط')
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_table_bill_paid_from_the_phone(self):
        staff = self.staff()
        base = f'/api/restaurants/{self.r.id}'
        for _ in range(2):
            staff.post(f'{base}/orders', {'client_uuid': str(uuid.uuid4()), 'table_id': self.table.id,
                                          'lines': [{'item': self.item.id}]}, format='json')
        bill = self.c.get(f'/api/public/t/{self.table.qr_token}').data['bill']
        self.assertEqual((bill['orders'], bill['due']), (2, '90000.00'))
        bp = self.c.post(f'/api/public/t/{self.table.qr_token}/bill/pay').data
        self.assertEqual(bp['amount'], '90000.00')
        self.bank.pay(bp['id'])
        st = self.c.get(f'/api/public/t/{self.table.qr_token}/bill/pay/{bp["id"]}').data
        self.assertEqual((st['status'], st['bill']['orders']), ('succeeded', 0))
        self.assertEqual(Order.objects.filter(status='paid').count(), 2)
        self.assertEqual(Payment.objects.filter(method='teryaq').count(), 2)

    def test_money_left_over_goes_back(self):
        staff = self.staff()
        base = f'/api/restaurants/{self.r.id}'
        staff.post(f'{base}/shifts/open', {'opening_syp': '0'}, format='json')
        o = staff.post(f'{base}/orders', {'client_uuid': str(uuid.uuid4()), 'table_id': self.table.id,
                                          'lines': [{'item': self.item.id}]}, format='json').data
        bp = self.c.post(f'/api/public/t/{self.table.qr_token}/bill/pay').data
        staff.post(f'{base}/orders/{o["id"]}/pay', {'payments': [{'amount': '45000'}]}, format='json')  # paid cash meanwhile
        services.apply(bp['id'], 'succeeded', self.bank.pay(bp['id'])['amount_minor'])
        self.assertEqual(self.bank.refunds, [(bp['id'], 4_500_000)])
        self.assertEqual(BankPayment.objects.get().refunded, D('45000'))

    def test_teryaq_cannot_be_typed_in_as_a_payment(self):
        staff = self.staff()
        base = f'/api/restaurants/{self.r.id}'
        staff.post(f'{base}/shifts/open', {'opening_syp': '0'}, format='json')
        r = staff.post(f'{base}/orders', {'client_uuid': str(uuid.uuid4()), 'lines': [{'item': self.item.id}],
                                          'payments': [{'method': 'teryaq', 'amount': '45000'}]}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_qr_picture_only_for_pay_links_and_this_site(self):
        self.assertEqual(self.c.get('/api/public/qr.svg', {'d': 'teryaqpay://pay/pi_1'})['Content-Type'], 'image/svg+xml')
        self.assertEqual(self.c.get('/api/public/qr.svg', {'d': 'teryaqpay://pay/pi_1', 'fmt': 'png'})['Content-Type'], 'image/png')
        self.assertEqual(self.c.get('/api/public/qr.svg', {'d': 'https://evil.example/x'}).status_code, 404)

    # ---------- dashboard ----------

    def test_dashboard_pages(self):
        self.client.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})
        base = f'/dashboard/r/{self.r.id}/online'
        r = self.client.get(base)
        self.assertContains(r, self.s.slug)
        self.assertContains(r, f'/api/online/teryaq/webhook/{self.r.id}')
        self.assertNotContains(r, 'key_1.secret')  # the key is never shown back
        self.client.post(base, {'slug': 'yasmine', 'delivery_fee': '5,000', 'min_order': '0', 'qr_enabled': 'on', 'qr_approval': 'on',
                                'pay_at_restaurant': 'on', 'teryaq_enabled': 'on', 'teryaq_api_key': 'key_1••••••'})
        self.s.refresh_from_db()
        self.assertEqual((self.s.slug, self.s.delivery_fee, self.s.qr_enabled, self.s.app_enabled), ('yasmine', D('5000'), True, False))
        self.assertEqual(self.s.teryaq_api_key, 'key_1.secret')  # the masked placeholder didn't overwrite it
        r = self.client.get(base + '/qr')
        self.assertContains(r, f'/t/{self.table.qr_token}')
        self.place(f'/api/public/t/{self.table.qr_token}/orders')
        co = CustomerOrder.objects.get()
        self.assertContains(self.client.get(base + '/orders'), 'قبول')
        self.client.post(base + '/orders', {'id': co.id, 'do': 'accept'})
        co.refresh_from_db()
        self.assertEqual(co.status, 'accepted')
        self.assertContains(self.client.get(f'/dashboard/r/{self.r.id}/orders'), 'QR')
