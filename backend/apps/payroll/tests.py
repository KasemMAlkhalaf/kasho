from datetime import datetime, timedelta
from decimal import Decimal as D
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.restaurants.models import Restaurant

from . import services
from .models import Adjustment, Attendance, PayProfile, Payout


def at(day, hour, month=None):
    month = month or timezone.localdate().replace(day=1)
    return timezone.make_aware(datetime(month.year, month.month, day, hour))


class PayrollTests(TestCase):
    def setUp(self):
        cache.clear()
        out = StringIO()
        call_command('seed_demo', empty_stock=True, stdout=out)
        self.key = next(line.split()[-1] for line in out.getvalue().splitlines() if 'kd_' in line)
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.cashier = self.r.memberships.get(display_name='سامر')
        self.waiter = self.r.memberships.get(display_name='رامي')
        self.month = timezone.localdate().replace(day=1)

    def shift(self, m, day, start, end):
        return Attendance.objects.create(restaurant=self.r, membership=m, check_in=at(day, start), check_out=at(day, end))

    def test_pin_toggles_in_and_out(self):
        c = APIClient()
        c.credentials(HTTP_X_DEVICE_KEY=self.key)
        r = c.post('/api/device/attendance', {'pin': '1111'}, format='json')
        self.assertEqual((r.status_code, r.data['name'], r.data['action']), (200, 'سامر', 'in'))
        self.assertIsNotNone(services.is_checked_in(self.cashier))
        r = c.post('/api/device/attendance', {'pin': '1111'}, format='json')
        self.assertEqual(r.data['action'], 'out')
        self.assertIsNone(services.is_checked_in(self.cashier))
        self.assertEqual(c.post('/api/device/attendance', {'pin': '0000'}, format='json').status_code, 400)
        self.assertEqual(APIClient().post('/api/device/attendance', {'pin': '1111'}, format='json').status_code, 403)

    def test_forgotten_check_out_starts_a_new_day(self):
        old = Attendance.objects.create(restaurant=self.r, membership=self.cashier,
                                        check_in=timezone.now() - timedelta(hours=20))
        rec, action = services.check_in_out(self.cashier)
        self.assertEqual(action, 'in')
        self.assertNotEqual(rec.pk, old.pk)
        old.refresh_from_db()
        self.assertIsNone(old.check_out)

    def test_monthly_daily_hourly(self):
        PayProfile.objects.create(membership=self.cashier, pay_type='hourly', rate=D('10000'))
        PayProfile.objects.create(membership=self.waiter, pay_type='daily', rate=D('50000'))
        owner = self.r.memberships.get(role='owner')
        PayProfile.objects.create(membership=owner, pay_type='monthly', rate=D('2000000'))
        self.shift(self.cashier, 1, 9, 17)
        self.shift(self.cashier, 2, 9, 13)
        self.shift(self.waiter, 1, 9, 12)
        self.shift(self.waiter, 1, 18, 22)  # same day twice = one day
        self.shift(self.waiter, 3, 9, 12)
        rows = {x['m'].id: x for x in services.sheet(self.r, self.month)}
        self.assertEqual((rows[self.cashier.id]['hours'], rows[self.cashier.id]['base']), (D('12'), D('120000')))
        self.assertEqual((rows[self.waiter.id]['days'], rows[self.waiter.id]['base']), (2, D('100000')))
        self.assertEqual(rows[owner.id]['base'], D('2000000'))

    def test_adjustments_and_paying_freezes_the_month(self):
        PayProfile.objects.create(membership=self.waiter, pay_type='daily', rate=D('50000'))
        self.shift(self.waiter, 1, 9, 17)
        for kind, amount in [('advance', 20000), ('bonus', 15000), ('deduction', 5000)]:
            Adjustment.objects.create(restaurant=self.r, membership=self.waiter, kind=kind, amount=D(amount),
                                      date=self.month)
        self.assertEqual(services.sheet_row(self.waiter, self.month)['net'], D('40000'))
        out = services.pay(self.waiter, self.month)
        self.assertEqual(out.net, D('40000'))
        self.shift(self.waiter, 2, 9, 17)  # after paying: the sheet keeps what was paid
        self.assertEqual(services.sheet_row(self.waiter, self.month)['net'], D('40000'))
        Payout.objects.all().delete()
        self.assertEqual(services.sheet_row(self.waiter, self.month)['net'], D('90000'))

    def test_dashboard_payroll_is_owner_only(self):
        base = f'/dashboard/r/{self.r.id}/'
        self.client.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})
        self.client.post(f'{base}staff/{self.waiter.id}', {})  # untouched form must not break anything
        PayProfile.objects.update_or_create(membership=self.waiter, defaults={'pay_type': 'daily', 'rate': D('50000')})
        self.shift(self.waiter, 1, 9, 17)
        m = f'{self.month:%Y-%m}'
        r = self.client.get(f'{base}payroll?month={m}')
        self.assertContains(r, 'رامي')
        self.assertContains(r, '50,000')
        self.client.post(f'{base}payroll/do', {'do': 'adjust', 'month': m, 'membership': self.waiter.id,
                                              'kind': 'advance', 'amount': '10,000', 'date': str(self.month)})
        self.client.post(f'{base}payroll/do', {'do': 'pay', 'month': m, 'membership': self.waiter.id})
        self.assertEqual(Payout.objects.get().net, D('40000'))
        r = self.client.post(f'{base}payroll/do', {'do': 'adjust', 'month': m, 'membership': self.waiter.id,
                                                  'kind': 'bonus', 'amount': '5000', 'date': str(self.month)})
        self.assertEqual(Adjustment.objects.count(), 1)  # refused: month already paid
        r = self.client.get(f'{base}attendance?month={m}&m={self.waiter.id}')
        self.assertContains(r, 'رامي')
        rec = Attendance.objects.get()
        self.client.post(f'{base}attendance/do', {'do': 'edit', 'id': rec.id, 'month': m,
                                                 'check_in': f'{self.month:%Y-%m}-01T10:00',
                                                 'check_out': f'{self.month:%Y-%m}-01T18:30', 'note': 'تصحيح'})
        rec.refresh_from_db()
        self.assertEqual(rec.hours, D('8.50'))
