import uuid
from decimal import Decimal
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import User
from apps.menu.models import Item
from apps.orders import services
from apps.orders.models import Shift
from apps.restaurants.models import Membership, Restaurant


class DashboardTests(TestCase):
    def setUp(self):
        cache.clear()
        call_command('seed_demo', stdout=StringIO())
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.owner = self.r.memberships.get(role='owner')
        self.cashier = self.r.memberships.get(display_name='سامر')
        self.branch = self.r.branches.get(name='الفرع الرئيسي')
        self.base = f'/dashboard/r/{self.r.id}/'

    def login(self, phone='0933000000', password='kasho-demo-2026'):
        return self.client.post('/dashboard/login', {'phone': phone, 'password': password})

    def sell(self, name, qty=1, pay=True):
        item = Item.objects.get(restaurant=self.r, name=name)
        shift = Shift.objects.filter(branch=self.branch, closed_at__isnull=True).first() or Shift.objects.create(
            restaurant=self.r, branch=self.branch, opened_by=self.cashier)
        order, _ = services.create_order(
            restaurant=self.r, branch=self.branch, membership=self.cashier, device=None,
            data={'client_uuid': uuid.uuid4(), 'lines': [{'item': item.id, 'qty': qty}],
                  'payments': [{'method': 'cash', 'currency': 'SYP', 'amount': item.price * qty}] if pay else None})
        return order, shift

    def test_login_and_redirect_to_only_restaurant(self):
        self.assertRedirects(self.client.get('/dashboard/'), '/dashboard/login?next=/dashboard/', fetch_redirect_response=False)
        r = self.login(password='wrong')
        self.assertContains(r, 'غير صحيحة')
        self.assertRedirects(self.login(), '/dashboard/', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/dashboard/'), self.base)

    def test_login_is_rate_limited(self):
        for _ in range(10):
            self.login(password='wrong')
        self.assertContains(self.login(), 'محاولات كثيرة')

    def test_every_page_renders(self):
        self.sell('شيش طاووق', 2)
        self.sell('فلافل', pay=False)
        self.login()
        item = Item.objects.filter(restaurant=self.r).first()
        group = self.r.modifier_groups.first()
        for url in ['', 'orders', 'shifts', 'menu', 'menu/items/new', f'menu/items/{item.id}', 'menu/groups/new',
                    f'menu/groups/{group.id}', 'staff', 'staff/new', f'staff/{self.cashier.id}', 'devices', 'settings']:
            r = self.client.get(self.base + url)
            self.assertEqual(r.status_code, 200, url)

    def test_overview_numbers(self):
        self.sell('شيش طاووق', 2)  # 90,000
        self.sell('فلافل', 3)  # 24,000
        self.sell('حمص', pay=False)  # open, not counted
        self.login()
        r = self.client.get(self.base)
        k = r.context['kpis']
        self.assertEqual(k['sales'], Decimal('114000'))
        self.assertEqual(k['orders'], 2)
        self.assertEqual(k['open'], 1)
        self.assertEqual(r.context['top'][0]['name'], 'فلافل')  # by quantity
        self.assertEqual(r.context['daily'][-1]['sales'], 114000.0)
        self.assertEqual(len(r.context['daily']), 14)
        self.assertContains(r, '114,000')
        self.assertContains(r, 'id="daily-data"')

    def test_only_owners_and_managers_and_only_their_restaurant(self):
        User.objects.create_user('0944111111', 'Other-pass-2026', name='غريب')
        other = Restaurant.objects.create(name='مطعم آخر')
        Membership.objects.create(restaurant=other, user=User.objects.get(phone='+963944111111'),
                                  display_name='غريب', role='owner')
        self.login('0944111111', 'Other-pass-2026')
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(self.base + 'menu').status_code, 404)
        # A cashier with a phone account still can't open the dashboard.
        u = User.objects.create_user('0955222222', 'Cashier-pass-26', name='كاشير')
        self.cashier.user = u
        self.cashier.save()
        self.client.logout()
        self.login('0955222222', 'Cashier-pass-26')
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_menu_editing(self):
        self.login()
        cat = self.r.categories.get(name='مشروبات')
        r = self.client.post(self.base + 'menu/items/new', {
            'name': 'موهيتو', 'category': cat.id, 'price': '0', 'is_active': 'on', 'is_available': 'on',
            'size_name': ['وسط', 'كبير', ''], 'size_price': ['15,000', '20000', ''],
        })
        self.assertRedirects(r, self.base + 'menu', fetch_redirect_response=False)
        item = Item.objects.get(name='موهيتو')
        self.assertEqual([(s.name, s.price) for s in item.sizes.all()], [('وسط', 15000), ('كبير', 20000)])

        self.client.post(self.base + f'menu/items/{item.id}/toggle')
        item.refresh_from_db()
        self.assertFalse(item.is_available)

        # Validation errors from the API serializer come back on the page.
        r = self.client.post(self.base + 'menu/items/new', {'name': 'x', 'category': cat.id, 'price': '-5'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'msg error')

        # Hiding a category (unchecked box) really hides it.
        self.client.post(self.base + f'menu/categories/{cat.id}', {'name': 'مشروبات', 'sort_order': '3'})
        cat.refresh_from_db()
        self.assertFalse(cat.is_active)

    def test_modifier_group_keeps_option_ids(self):
        self.login()
        g = self.r.modifier_groups.get(name='إضافات')
        garlic = g.modifiers.get(name='ثوم زيادة')
        r = self.client.post(self.base + f'menu/groups/{g.id}', {
            'name': 'إضافات', 'min_select': '0', 'max_select': '3', 'modifiers': 'ثوم زيادة = 2,500\nجبنة = 4000\n'})
        self.assertEqual(r.status_code, 302)
        names = {m.name: m for m in g.modifiers.all()}
        self.assertEqual(set(names), {'ثوم زيادة', 'جبنة'})
        self.assertEqual(names['ثوم زيادة'].id, garlic.id)
        self.assertEqual(names['ثوم زيادة'].price, Decimal('2500'))

    def test_staff_rules_shown(self):
        self.login()
        r = self.client.post(self.base + 'staff/new', {'display_name': 'جديد', 'role': 'cashier', 'pin': '1111',
                                                     'is_active': 'on'})
        self.assertContains(r, 'مستخدم لموظف آخر')
        r = self.client.post(self.base + 'staff/new', {'display_name': 'جديد', 'role': 'waiter', 'pin': '4444',
                                                     'is_active': 'on'})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(self.base + f'staff/{self.owner.id}', {'display_name': self.owner.display_name,
                                                                    'role': 'owner'})  # box unticked = deactivate
        self.assertContains(r, 'آخر مالك')

    def test_devices_and_settings(self):
        self.login()
        r = self.client.post(self.base + 'devices', {'name': 'كاشير 2', 'branch': self.branch.id}, follow=True)
        self.assertContains(r, 'kd_')
        self.assertNotContains(self.client.get(self.base + 'devices'), 'class="key"')  # shown once
        d = self.r.devices.get(name='كاشير 2')
        self.client.post(self.base + f'devices/{d.id}/deactivate')
        d.refresh_from_db()
        self.assertFalse(d.is_active)

        self.client.post(self.base + 'settings', {'form': 'restaurant', 'name': 'مطعم الياسمين', 'usd_rate': '14,500'})
        self.r.refresh_from_db()
        self.assertEqual(self.r.usd_rate, Decimal('14500'))
        self.client.post(self.base + 'settings', {'form': 'branch', 'name': 'فرع باب توما'})
        self.assertTrue(self.r.branches.filter(name='فرع باب توما').exists())

    def test_post_needs_csrf(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        r = c.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})
        self.assertEqual(r.status_code, 403)
