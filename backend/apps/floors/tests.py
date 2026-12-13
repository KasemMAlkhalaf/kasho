import uuid
from decimal import Decimal
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from apps.menu.models import Item
from apps.orders.models import Order, Shift
from apps.restaurants.models import Restaurant

from .models import Table


class FloorTests(TestCase):
    def setUp(self):
        cache.clear()
        out = StringIO()
        call_command('seed_demo', stdout=out)
        key = next(line.split()[-1] for line in out.getvalue().splitlines() if 'kd_' in line)
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.branch = self.r.branches.get(name='الفرع الرئيسي')
        self.base = f'/api/restaurants/{self.r.id}'
        self.c = APIClient()
        self.c.credentials(HTTP_X_DEVICE_KEY=key)
        self.key = key
        self.as_pin('1111')
        self.item = Item.objects.get(restaurant=self.r, name='شيش طاووق')  # a plain item, no options needed
        self.t1 = Table.objects.get(floor__branch=self.branch, name='1')
        self.t2 = Table.objects.get(floor__branch=self.branch, name='2')

    def as_pin(self, pin):
        self.c.credentials(HTTP_X_DEVICE_KEY=self.key)
        token = self.c.post('/api/auth/pin', {'pin': pin}, format='json').data['token']
        self.c.credentials(HTTP_X_DEVICE_KEY=self.key, HTTP_AUTHORIZATION=f'Bearer {token}')

    def send(self, table, qty=1):
        r = self.c.post(f'{self.base}/orders', {'client_uuid': str(uuid.uuid4()), 'table_id': table.id,
                                                'lines': [{'item': self.item.id, 'qty': qty}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def open_shift(self):
        return self.c.post(f'{self.base}/shifts/open', {'opening_syp': '0'}, format='json')

    def test_plan_has_two_floors(self):
        data = self.c.get(f'{self.base}/floors').data
        self.assertEqual([f['name'] for f in data['floors']], ['الصالة الأرضية', 'التراس (الطابق الأول)'])
        self.assertEqual(data['width'], 1200)
        kinds = {t['kind'] for t in data['floors'][0]['tables']}
        self.assertEqual(kinds, {'table', 'wall', 'door', 'counter', 'plant'})

    def test_rounds_make_the_table_busy_until_paid(self):
        o = self.send(self.t1)
        self.assertEqual((o['type'], o['table'], o['table_ref']), ('dine_in', '1', self.t1.id))
        self.send(self.t1, 2)
        st = {s['table']: s for s in self.c.get(f'{self.base}/tables/status').data}
        self.assertEqual(st[self.t1.id]['orders'], 2)
        self.assertEqual(Decimal(st[self.t1.id]['total']), self.item.price * 3)
        self.assertEqual(st[self.t1.id]['kitchen'], 'new')
        self.assertNotIn(self.t2.id, st)
        detail = self.c.get(f'{self.base}/tables/{self.t1.id}').data
        self.assertEqual(len(detail['orders']), 2)

        self.open_shift()
        rate = self.r.usd_rate
        total = self.item.price * 3
        usd = Decimal('3')  # 39,000 SYP at 13,000
        r = self.c.post(f'{self.base}/tables/{self.t1.id}/pay', {'payments': [
            {'method': 'card', 'currency': 'SYP', 'amount': str(self.item.price)},
            {'method': 'cash', 'currency': 'USD', 'amount': str(usd)},
            {'method': 'cash', 'currency': 'SYP', 'amount': '60000'},
        ]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([o['status'] for o in r.data], ['paid', 'paid'])
        self.assertEqual(self.c.get(f'{self.base}/tables/status').data, [])
        # every order is paid exactly; the drawer adds up as if it were one payment
        orders = Order.objects.filter(table_ref=self.t1)
        for o in orders:
            self.assertEqual(o.paid_syp - o.change_due, o.total)
        shift = Shift.objects.get(branch=self.branch, closed_at__isnull=True)
        t = shift.totals()
        self.assertEqual(t['cash_usd'], usd)
        self.assertEqual(t['cash_syp'], Decimal('60000'))
        self.assertEqual(t['card_syp'], self.item.price)
        self.assertEqual(t['change_given_syp'], self.item.price + usd * rate + 60000 - total)
        self.assertEqual(t['sales_syp'], total)

    def test_short_payment_is_refused(self):
        self.send(self.t1)
        self.send(self.t1)
        self.open_shift()
        r = self.c.post(f'{self.base}/tables/{self.t1.id}/pay',
                        {'payments': [{'method': 'cash', 'currency': 'SYP', 'amount': '1000'}]}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order.objects.filter(table_ref=self.t1, status='open').count(), 2)

    def test_move_to_another_table(self):
        self.send(self.t1)
        r = self.c.post(f'{self.base}/tables/{self.t1.id}/move', {'to': self.t2.id}, format='json')
        self.assertEqual(r.data['moved'], 1)
        st = {s['table'] for s in self.c.get(f'{self.base}/tables/status').data}
        self.assertEqual(st, {self.t2.id})
        self.assertEqual(Order.objects.get(table_ref=self.t2).table, '2')

    def test_layout_is_saved_by_managers_only(self):
        floor = self.t1.floor
        url = f'{self.base}/floors/{floor.id}/layout'
        tables = self.c.get(f'{self.base}/floors').data['floors'][0]['tables']
        self.assertEqual(self.c.put(url, {'tables': tables}, format='json').status_code, 403)  # cashier
        self.as_pin('1111')
        owner = self.r.memberships.get(role='owner')
        owner.set_pin('9999')
        owner.save()
        self.as_pin('9999')
        self.send(self.t1)  # table 1 is busy
        kept = [t for t in tables if t['name'] != '2']  # remove table 2
        kept[0 if kept[0]['kind'] == 'table' else -1]['x'] = 500
        kept.append({'kind': 'table', 'name': 'VIP', 'seats': 6, 'shape': 'round', 'x': 900, 'y': 600, 'w': 120, 'h': 120})
        r = self.c.put(url, {'tables': kept}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        names = {t['name'] for t in r.data['tables'] if t['kind'] == 'table'}
        self.assertIn('VIP', names)
        self.assertNotIn('2', names)
        # a busy table can't be removed; duplicate names are refused
        no1 = [t for t in r.data['tables'] if t['name'] != '1']
        self.assertEqual(self.c.put(url, {'tables': no1}, format='json').status_code, 400)
        dup = r.data['tables'] + [{'kind': 'table', 'name': '21', 'x': 0, 'y': 0, 'w': 50, 'h': 50}]  # 21 is upstairs
        self.assertIn('مكرر', str(self.c.put(url, {'tables': dup}, format='json').data))

    def test_offline_order_keeps_its_table(self):
        cashier = self.r.memberships.get(display_name='سامر')
        api = APIClient()
        api.credentials(HTTP_X_DEVICE_KEY=self.key)
        r = api.post('/api/device/sync/orders', {'orders': [{
            'client_uuid': str(uuid.uuid4()), 'membership': cashier.id, 'created_at': '2026-12-13T10:00:00Z',
            'table_id': self.t2.id, 'lines': [{'item': self.item.id, 'qty': 1}]}]}, format='json')
        self.assertTrue(r.data['results'][0]['ok'], r.data)
        self.assertEqual(Order.objects.get(table_ref=self.t2).type, 'dine_in')
