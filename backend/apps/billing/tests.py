import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.menu.models import Item
from apps.restaurants.models import Device, Restaurant

from .models import Payment, Plan, Status, Subscription, add_months, subscription_of, today


class Base(TestCase):
    def setUp(self):
        cache.clear()
        out = StringIO()
        call_command('seed_demo', stdout=out)
        self.key = next(line.split()[-1] for line in out.getvalue().splitlines() if 'kd_' in line)
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.sub = subscription_of(self.r)
        self.api = APIClient()
        self.api.credentials(HTTP_X_DEVICE_KEY=self.key)

    def set_cover(self, *, trial_ends, paid_until=None, suspended=False):
        Subscription.objects.filter(pk=self.sub.pk).update(trial_ends=trial_ends, paid_until=paid_until,
                                                           suspended=suspended)
        self.sub.refresh_from_db()

    def pin(self, pin='1111'):
        return self.api.post('/api/auth/pin', {'pin': pin}, format='json')


class StateTests(Base):
    def test_new_restaurant_starts_a_trial(self):
        self.assertEqual(self.sub.status, Status.TRIAL)
        self.assertEqual(self.sub.days_left, 14)
        self.assertEqual(self.sub.plan, Plan.default())
        self.assertEqual(self.r.billing_events.count(), 1)

    def test_states_follow_the_dates(self):
        t = today()
        self.set_cover(trial_ends=t - timedelta(days=1), paid_until=t + timedelta(days=10))
        self.assertEqual(self.sub.status, Status.ACTIVE)
        self.assertEqual(self.sub.warning(), '')
        self.set_cover(trial_ends=t - timedelta(days=30), paid_until=t + timedelta(days=2))
        self.assertIn('بعد 3 يوم', self.sub.warning())
        self.set_cover(trial_ends=t - timedelta(days=3))
        self.assertEqual(self.sub.status, Status.OVERDUE)
        self.assertFalse(self.sub.is_blocked)
        self.set_cover(trial_ends=t - timedelta(days=6))
        self.assertEqual(self.sub.status, Status.EXPIRED)
        self.assertTrue(self.sub.is_blocked)
        self.set_cover(trial_ends=t + timedelta(days=5), suspended=True)
        self.assertEqual(self.sub.status, Status.SUSPENDED)

    def test_add_months(self):
        from datetime import date
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 15), 3), date(2027, 2, 15))


class PaymentTests(Base):
    def test_payment_starts_after_the_trial(self):
        p = self.sub.record_payment(months=1, amount=Decimal('15'), currency='USD')
        self.assertEqual(p.period_start, self.sub.trial_ends + timedelta(days=1))
        self.assertEqual(self.sub.paid_until, add_months(p.period_start, 1) - timedelta(days=1))

    def test_payment_after_it_ran_out_starts_today(self):
        self.set_cover(trial_ends=today() - timedelta(days=40))
        p = self.sub.record_payment(months=2, amount=Decimal('30'), currency='USD')
        self.assertEqual(p.period_start, today())
        self.assertEqual(self.sub.status, Status.ACTIVE)

    def test_only_the_latest_payment_can_be_voided(self):
        first = self.sub.record_payment(months=1, amount=Decimal('15'), currency='USD')
        second = self.sub.record_payment(months=1, amount=Decimal('15'), currency='USD')
        with self.assertRaises(ValueError):
            self.sub.void_payment(first)
        self.sub.void_payment(second)
        self.assertEqual(self.sub.paid_until, first.period_end)


class BlockingTests(Base):
    def test_expired_restaurant_cannot_sign_in_or_sell(self):
        token = self.pin().data['token']
        self.set_cover(trial_ends=today() - timedelta(days=10))
        self.api.credentials(HTTP_X_DEVICE_KEY=self.key, HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(self.api.get('/api/me').status_code, 401)
        self.api.credentials(HTTP_X_DEVICE_KEY=self.key)
        r = self.pin()
        self.assertEqual(r.status_code, 402)
        self.assertIn('انتهى اشتراك', r.data['detail'])
        st = self.api.get('/api/device/status').data
        self.assertTrue(st['subscription']['blocked'])

    def test_overdue_still_works_and_warns(self):
        self.set_cover(trial_ends=today() - timedelta(days=2))
        r = self.pin()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['subscription']['status'], 'overdue')
        self.assertIn('رح يوقف', r.data['subscription']['warning'])

    def test_suspending_signs_staff_out_and_resume_lets_them_back(self):
        token = self.pin().data['token']
        self.sub.suspend('test')
        self.api.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(self.api.get('/api/me').status_code, 401)
        self.api.credentials(HTTP_X_DEVICE_KEY=self.key)
        self.assertEqual(self.pin().status_code, 402)
        self.sub.resume()
        self.assertEqual(self.pin().status_code, 200)

    def test_sync_accepts_orders_taken_before_the_cut_off_only(self):
        cashier = self.r.memberships.get(display_name='سامر')
        item = Item.objects.filter(restaurant=self.r).first()
        self.set_cover(trial_ends=today() - timedelta(days=10))
        cut = self.sub.blocks_at

        def order(at):
            return {'client_uuid': str(uuid.uuid4()), 'membership': cashier.id, 'created_at': at.isoformat(),
                    'lines': [{'item': item.id, 'qty': 1}]}
        res = self.api.post('/api/device/sync/orders', {'orders': [
            order(cut - timedelta(hours=2)), order(min(cut + timedelta(hours=2), timezone.now()))]}, format='json')
        ok = [x['ok'] for x in res.data['results']]
        self.assertEqual(ok, [True, False])


class LimitTests(Base):
    def test_plan_caps_devices_once_paying(self):
        self.sub.record_payment(months=1, amount=Decimal('15'), currency='USD')
        self.set_cover(trial_ends=today() - timedelta(days=1), paid_until=self.sub.paid_until)  # trial over, paid
        owner = APIClient()
        token = owner.post('/api/auth/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'}).data['token']
        owner.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        branch = self.r.branches.first()
        url = f'/api/restaurants/{self.r.id}/devices'
        self.assertEqual(owner.post(url, {'branch': branch.id, 'name': 'كاشير 2'}).status_code, 201)  # 2 of 2
        r = owner.post(url, {'branch': branch.id, 'name': 'كاشير 3'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('ترقية', str(r.data))
        self.assertEqual(Device.objects.filter(restaurant=self.r, is_active=True).count(), 2)

    def test_trial_is_unrestricted(self):
        Device.register(branch=self.r.branches.first(), name='x')
        self.assertIsNone(self.sub.limit_message('device'))


class PlatformPageTests(Base):
    def setUp(self):
        super().setUp()
        call_command('seed_platform', stdout=StringIO())
        self.team = User.objects.get(phone='+963944000000')

    def test_only_the_kasho_team_gets_in(self):
        self.client.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})
        self.assertEqual(self.client.get('/platform/').status_code, 404)
        self.client.post('/dashboard/logout')
        self.client.post('/dashboard/login', {'phone': '0944000000', 'password': 'kasho-team-2026'})
        self.assertRedirects(self.client.get('/dashboard/'), '/platform/')
        # the team account opening a restaurant's dashboard is told why, not given a 404
        r = self.client.get(f'/dashboard/r/{self.r.id}/menu', follow=True)
        self.assertRedirects(r, f'/platform/restaurants/{self.r.id}')
        self.assertContains(r, 'بحساب فريق كاشو')

    def test_seeded_states_and_every_page_renders(self):
        states = {s.restaurant.name: s.status for s in Subscription.objects.select_related('restaurant')}
        self.assertEqual(states['شاورما الشام'], Status.ACTIVE)
        self.assertEqual(states['فطائر أم سليم'], Status.TRIAL)
        self.assertEqual(states['كافيه الروضة'], Status.OVERDUE)
        self.assertEqual(states['مشاوي الحارة'], Status.EXPIRED)
        self.assertEqual(states['بيتزا النخبة'], Status.SUSPENDED)
        self.assertEqual(states['مطعم الياسمين'], Status.ACTIVE)
        self.client.force_login(self.team)
        for url in ['', 'restaurants', 'restaurants?status=overdue', 'restaurants?q=0955000003',
                    'restaurants/new', f'restaurants/{self.r.id}', 'plans', 'payments']:
            self.assertEqual(self.client.get('/platform/' + url).status_code, 200, url)
        self.assertContains(self.client.get('/platform/restaurants?q=0955000003'), 'كافيه الروضة')

    def test_actions_from_the_restaurant_page(self):
        self.client.force_login(self.team)
        url = f'/platform/restaurants/{self.r.id}/do'
        before = Subscription.objects.get(restaurant=self.r).paid_until
        self.client.post(url, {'do': 'payment', 'months': '3', 'amount': '75', 'currency': 'USD', 'method': 'transfer'})
        sub = Subscription.objects.get(restaurant=self.r)
        self.assertEqual(sub.paid_until, add_months(before + timedelta(days=1), 3) - timedelta(days=1))
        p = Payment.objects.filter(restaurant=self.r).order_by('-id').first()
        self.assertEqual(p.recorded_by, self.team)
        self.client.post(url, {'do': 'void', 'payment': p.id})
        self.assertEqual(Subscription.objects.get(restaurant=self.r).paid_until, before)
        self.client.post(url, {'do': 'suspend', 'reason': 'تجربة'})
        self.assertTrue(Subscription.objects.get(restaurant=self.r).is_blocked)
        self.client.post(url, {'do': 'resume'})
        self.assertFalse(Subscription.objects.get(restaurant=self.r).is_blocked)
        plan = Plan.objects.last()
        self.client.post(url, {'do': 'plan', 'plan': plan.id})
        self.assertEqual(Subscription.objects.get(restaurant=self.r).plan, plan)
        # the owner's dashboard shows the warning once it runs out
        self.set_cover(trial_ends=today() - timedelta(days=2))
        self.client.force_login(User.objects.get(phone='+963933000000'))
        self.assertContains(self.client.get(f'/dashboard/r/{self.r.id}/'), 'رح يوقف')

    def test_open_a_new_customer(self):
        self.client.force_login(self.team)
        plan = Plan.objects.get(name='مطعم')
        r = self.client.post('/platform/restaurants/new', {
            'name': 'مطعم تجربة', 'owner_phone': '0966123456', 'owner_name': 'خالد', 'password': 'Strong-pass-1',
            'plan': plan.id, 'trial_days': '30'})
        new = Restaurant.objects.get(name='مطعم تجربة')
        self.assertRedirects(r, f'/platform/restaurants/{new.id}')
        sub = subscription_of(new)
        self.assertEqual((sub.plan, sub.days_left), (plan, 30))
        self.assertEqual(new.branches.count(), 1)
        self.assertEqual(new.memberships.get().user.phone, '+963966123456')
        self.assertEqual(Subscription.objects.filter(restaurant=new).count(), 1)
