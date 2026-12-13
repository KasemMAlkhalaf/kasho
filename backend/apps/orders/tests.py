import uuid
from decimal import Decimal

from django.core.cache import cache
from django.core.management import call_command
from io import StringIO
from rest_framework.test import APITestCase

from apps.menu.models import Item, Modifier
from apps.restaurants.models import Restaurant

from .models import Order


class CashierBase(APITestCase):
    """Uses the seed_demo restaurant: cashier PIN 1111, waiter 2222, kitchen 3333."""

    def setUp(self):
        cache.clear()
        out = StringIO()
        call_command('seed_demo', stdout=out)
        self.key = next(w for w in out.getvalue().split() if w.startswith('kd_'))
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.base = f'/api/restaurants/{self.r.id}'
        self.as_pin('1111')

    def as_pin(self, pin):
        self.client.credentials()
        r = self.client.post('/api/auth/pin', {'pin': pin}, format='json', HTTP_X_DEVICE_KEY=self.key)
        self.assertEqual(r.status_code, 200, r.data)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {r.data["token"]}')

    def as_owner(self):
        self.client.credentials()
        r = self.client.post('/api/auth/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {r.data["token"]}')

    def item(self, name):
        return Item.objects.get(restaurant=self.r, name=name)

    def order(self, lines, **extra):
        body = {'client_uuid': str(uuid.uuid4()), 'lines': lines, **extra}
        return self.client.post(f'{self.base}/orders', body, format='json')

    def open_shift(self, syp='100000'):
        r = self.client.post(f'{self.base}/shifts/open', {'opening_syp': syp}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data['id']



class CashierFlow(CashierBase):
    def test_prices_come_from_server(self):
        shish = self.item('شيش طاووق')
        garlic = Modifier.objects.get(group__restaurant=self.r, name='ثوم زيادة')
        r = self.order([{'item': shish.id, 'qty': 2, 'modifiers': [garlic.id], 'unit_price': '1'}])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Decimal(r.data['total']), (shish.price + garlic.price) * 2)
        self.assertEqual(r.data['number'], 1)
        self.assertEqual(self.order([{'item': shish.id}]).data['number'], 2)

    def test_retry_does_not_duplicate(self):
        body = {'client_uuid': str(uuid.uuid4()), 'lines': [{'item': self.item('شاي').id,
                'modifiers': [Modifier.objects.get(name='وسط').id]}]}
        a = self.client.post(f'{self.base}/orders', body, format='json')
        b = self.client.post(f'{self.base}/orders', body, format='json')
        self.assertEqual((a.status_code, b.status_code), (201, 200))
        self.assertEqual(a.data['id'], b.data['id'])
        self.assertEqual(Order.objects.count(), 1)

    def test_menu_rules(self):
        juice = self.item('عصير برتقال')
        tea = self.item('شاي')
        self.assertIn('الحجم', str(self.order([{'item': juice.id}]).data))
        big = juice.sizes.get(name='كبير')
        self.assertEqual(Decimal(self.order([{'item': juice.id, 'size': big.id}]).data['total']), big.price)
        # Sugar is "exactly one".
        self.assertEqual(self.order([{'item': tea.id}]).status_code, 400)
        garlic = Modifier.objects.get(name='ثوم زيادة')
        sugar = Modifier.objects.get(name='حلو')
        self.assertEqual(self.order([{'item': tea.id, 'modifiers': [sugar.id, garlic.id]}]).status_code, 400)
        tea.is_available = False
        tea.save()
        self.assertEqual(self.order([{'item': tea.id, 'modifiers': [sugar.id]}]).status_code, 400)
        self.assertEqual(self.order([]).status_code, 400)

    def test_pay_needs_open_shift_and_full_amount(self):
        o = self.order([{'item': self.item('حمص').id, 'qty': 2}]).data  # 30,000
        pay = f'{self.base}/orders/{o["id"]}/pay'
        r = self.client.post(pay, {'payments': [{'amount': '30000'}]}, format='json')
        self.assertIn('الوردية', str(r.data))
        shift = self.open_shift()
        self.assertEqual(self.client.post(pay, {'payments': [{'amount': '20000'}]}, format='json').status_code, 400)
        # $2 at 13,000 = 26,000 + 10,000 SYP = 36,000 → 6,000 change.
        r = self.client.post(pay, {'payments': [{'currency': 'USD', 'amount': '2'}, {'amount': '10000'}]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['status'], 'paid')
        self.assertEqual(Decimal(r.data['change_due']), Decimal('6000'))
        self.assertEqual(self.client.post(pay, {'payments': [{'amount': '1'}]}, format='json').status_code, 400)

        t = self.client.get(f'{self.base}/shifts/current').data['totals']
        self.assertEqual(Decimal(t['sales_syp']), Decimal('30000'))
        self.assertEqual(Decimal(t['expected_syp']), Decimal('104000'))  # 100k + 10k − 6k change
        self.assertEqual(Decimal(t['expected_usd']), Decimal('2'))

        r = self.client.post(f'{self.base}/shifts/{shift}/close', {'counted_syp': '103000', 'counted_usd': '2'},
                             format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(Decimal(r.data['totals']['diff_syp']), Decimal('-1000'))
        self.assertIsNone(self.client.get(f'{self.base}/shifts/current').data)

    def test_pay_with_order(self):
        self.open_shift()
        r = self.order([{'item': self.item('فلافل').id}], payments=[{'method': 'card', 'amount': '8000'}])
        self.assertEqual(r.data['status'], 'paid')
        r = self.order([{'item': self.item('فلافل').id}], payments=[{'method': 'card', 'amount': '9000'}])
        self.assertEqual(r.status_code, 400)

    def test_one_open_shift_per_branch(self):
        self.open_shift()
        self.assertEqual(self.client.post(f'{self.base}/shifts/open', {}, format='json').status_code, 400)

    def test_roles(self):
        o = self.order([{'item': self.item('فلافل').id}]).data
        self.open_shift()
        self.as_pin('3333')  # kitchen: sees orders, can't take or pay them
        self.assertEqual(self.client.get(f'{self.base}/orders').status_code, 200)
        self.assertEqual(self.order([{'item': self.item('فلافل').id}]).status_code, 403)
        self.assertEqual(self.client.get(f'{self.base}/shifts/current').status_code, 403)
        self.as_pin('2222')  # waiter: takes orders, can't take money or cancel others' orders
        w = self.order([{'item': self.item('فلافل').id}]).data
        self.assertEqual(self.client.post(f'{self.base}/orders/{o["id"]}/pay',
                                          {'payments': [{'amount': '8000'}]}, format='json').status_code, 403)
        self.assertEqual(self.client.post(f'{self.base}/orders/{o["id"]}/cancel').status_code, 403)
        self.assertEqual(self.client.post(f'{self.base}/orders/{w["id"]}/cancel').status_code, 200)
        # Discounts are for managers.
        self.as_pin('1111')
        self.assertEqual(self.order([{'item': self.item('فلافل').id}], discount='1000').status_code, 403)

    def test_cancel_paid_order(self):
        self.open_shift()
        o = self.order([{'item': self.item('شاي').id, 'modifiers': [Modifier.objects.get(name='حلو').id]}],
                       payments=[{'amount': '4000'}]).data
        self.assertEqual(self.client.post(f'{self.base}/orders/{o["id"]}/cancel').status_code, 403)
        self.as_owner()
        url = f'{self.base}/orders/{o["id"]}/cancel'
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 400)  # reason needed
        self.assertEqual(self.client.post(url, {'reason': 'زبون رجّع الطلب'}, format='json').status_code, 200)
        t = self.client.get(f'{self.base}/shifts/current?branch={o["branch"]}').data['totals']
        self.assertEqual(Decimal(t['sales_syp']), Decimal('0'))

    def test_owner_needs_branch(self):
        self.as_owner()
        self.assertIn('branch', self.order([{'item': self.item('فلافل').id}]).data)
        branch = self.r.branches.first().id
        self.assertEqual(self.order([{'item': self.item('فلافل').id}], branch=branch).status_code, 201)
        self.assertEqual(self.client.get(f'{self.base}/orders?status=open').data[0]['branch'], branch)


class OfflineSync(CashierBase):
    """Orders taken on the device while the internet was down."""

    def sync(self, orders, key=None):
        self.client.credentials()
        return self.client.post('/api/device/sync/orders', {'orders': orders}, format='json',
                                HTTP_X_DEVICE_KEY=key or self.key)

    def offline_order(self, **extra):
        cashier = self.r.memberships.get(display_name='سامر')
        return {
            'client_uuid': str(uuid.uuid4()), 'membership': cashier.id, 'created_at': '2026-12-12T09:15:00+03:00',
            'device_ref': 'م-1', 'lines': [{'item': self.item('فلافل').id, 'qty': 2}], **extra,
        }

    def test_sync_paid_order_into_its_shift(self):
        shift = self.open_shift()
        o = self.offline_order(shift=shift, payments=[{'amount': '20000'}])
        r = self.sync([o, o])  # sent twice: one order
        self.assertEqual(r.status_code, 200, r.data)
        a, b = r.data['results']
        self.assertTrue(a['ok'], a)
        self.assertEqual(a['order']['id'], b['order']['id'])
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get()
        self.assertEqual(order.device_ref, 'م-1')
        self.assertIsNotNone(order.synced_at)
        self.assertEqual(order.change_due, Decimal('4000'))
        self.assertEqual(order.payments.get().shift_id, shift)

    def test_sale_stands_after_menu_changes(self):
        shift = self.open_shift()
        falafel = self.item('فلافل')
        falafel.is_available = False
        falafel.price = Decimal('9000')
        falafel.save()
        # Sold offline at 8,000 × 2 = 16,000; the price went up meanwhile.
        r = self.sync([self.offline_order(shift=shift, payments=[{'amount': '16000'}])])
        res = r.data['results'][0]
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['order']['status'], 'paid')
        self.assertEqual(Decimal(res['order']['change_due']), Decimal('0'))

    def test_late_payment_into_closed_shift(self):
        shift = self.open_shift()
        self.client.post(f'{self.base}/shifts/{shift}/close', {'counted_syp': '100000'}, format='json')
        r = self.sync([self.offline_order(shift=shift, payments=[{'amount': '16000'}])])
        self.assertTrue(r.data['results'][0]['ok'])
        from .models import Payment
        p = Payment.objects.get()
        self.assertTrue(p.late)
        self.assertEqual(p.shift_id, shift)

    def test_bad_orders_do_not_block_good_ones(self):
        good = self.offline_order()
        bad = self.offline_order(lines=[{'item': 999999}])
        stranger = self.offline_order(membership=999999)
        waiter = self.r.memberships.get(display_name='رامي')
        waiter_paid = self.offline_order(membership=waiter.id, payments=[{'amount': '16000'}])
        r = self.sync([bad, good, stranger, waiter_paid, {'junk': 1}])
        oks = [x['ok'] for x in r.data['results']]
        self.assertEqual(oks, [False, True, False, False, False])
        self.assertTrue(all(x['error'] for x in r.data['results'] if not x['ok']))

    def test_device_key_required(self):
        self.assertEqual(self.sync([self.offline_order()], key='kd_wrong').status_code, 403)
        self.client.credentials()
        self.assertEqual(self.client.get('/api/device/status').status_code, 403)

    def test_device_status(self):
        shift = self.open_shift()
        self.client.credentials()
        r = self.client.get('/api/device/status', HTTP_X_DEVICE_KEY=self.key)
        self.assertEqual(r.data['open_shift'], shift)
        cashier = self.r.memberships.get(display_name='سامر')
        self.assertIn(cashier.id, r.data['active_staff'])
        cashier.is_active = False
        cashier.save()
        r = self.client.get('/api/device/status', HTTP_X_DEVICE_KEY=self.key)
        self.assertNotIn(cashier.id, r.data['active_staff'])


class KitchenBoard(CashierBase):
    def test_board_flow(self):
        a = self.order([{'item': self.item('فلافل').id}]).data
        b = self.order([{'item': self.item('حمص').id, 'note': 'بدون ثوم'}]).data
        self.as_pin('3333')
        board = self.client.get(f'{self.base}/orders/kitchen').data
        self.assertEqual([o['id'] for o in board], [a['id'], b['id']])  # oldest first
        self.assertEqual(board[1]['lines'][0]['note'], 'بدون ثوم')
        url = f'{self.base}/orders/{a["id"]}/kitchen'
        self.assertEqual(self.client.post(url, {'status': 'ready'}, format='json').data['kitchen_status'], 'ready')
        self.assertEqual(self.client.post(url, {'status': 'nonsense'}, format='json').status_code, 400)
        self.as_pin('1111')
        self.client.post(url, {'status': 'done'}, format='json')
        board = self.client.get(f'{self.base}/orders/kitchen').data
        self.assertEqual([o['id'] for o in board], [b['id']])

    def test_cancelled_orders(self):
        seen = self.order([{'item': self.item('فلافل').id}]).data
        unseen = self.order([{'item': self.item('فلافل').id}]).data
        self.client.post(f'{self.base}/orders/{seen["id"]}/kitchen', {'status': 'preparing'}, format='json')
        for o in (seen, unseen):
            self.client.post(f'{self.base}/orders/{o["id"]}/cancel')
        board = self.client.get(f'{self.base}/orders/kitchen').data
        # The kitchen must see the one it started, to stop cooking it; the other just disappears.
        self.assertEqual([(o['id'], o['status']) for o in board], [(seen['id'], 'cancelled')])
