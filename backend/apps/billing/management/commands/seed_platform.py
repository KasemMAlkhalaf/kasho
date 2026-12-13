"""Local demo of Kasho's own page: a Kasho-team login and a few fictional
customers, one in each subscription state. Safe to run again.

    python manage.py seed_platform

Kasho team sign-in:  0944000000 / kasho-team-2026   (local demo only;
in production make your own with `createsuperuser`)
"""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Event, Payment, Plan, add_months, subscription_of, today
from apps.restaurants.models import Branch, Membership, Restaurant, Role

TEAM_PHONE, TEAM_PASSWORD = '0944000000', 'kasho-team-2026'
OWNER_PASSWORD = 'kasho-demo-2026'

# name, address, owner, phone, plan index, joined days ago, state
CUSTOMERS = [
    ('شاورما الشام', 'دمشق - الشعلان', 'أبو أحمد', '0955000001', 1, 120, 'active'),
    ('فطائر أم سليم', 'حمص - الإنشاءات', 'سليم', '0955000002', 0, 11, 'trial_ending'),
    ('كافيه الروضة', 'دمشق - الروضة', 'رنا', '0955000003', 0, 75, 'overdue'),
    ('مشاوي الحارة', 'حلب - الفرقان', 'أبو علي', '0955000004', 1, 90, 'expired'),
    ('بيتزا النخبة', 'اللاذقية - الزراعة', 'مازن', '0955000005', 0, 50, 'suspended'),
]


class Command(BaseCommand):
    help = 'Kasho-team login + fictional customers in every subscription state (local demo).'

    def handle(self, *args, **opts):
        team = User.objects.filter(phone='+963944000000').first()
        if team is None:
            team = User.objects.create_superuser(TEAM_PHONE, TEAM_PASSWORD, name='فريق كاشو')
        plans = list(Plan.objects.all())
        t = today()

        demo = Restaurant.objects.filter(name='مطعم الياسمين').first()
        if demo and not demo.billing_payments.exists():
            sub = subscription_of(demo)
            sub.plan = plans[1]
            sub.trial_ends = t - timedelta(days=40)
            sub.save()
            self._pay(demo, team, t - timedelta(days=39), 1, Decimal('25'))
            self._pay(demo, team, t - timedelta(days=8), 1, Decimal('325000'), 'SYP')

        for name, address, owner, phone, pi, joined, state in CUSTOMERS:
            if Restaurant.objects.filter(name=name).exists():
                continue
            user = User.objects.filter(phone='+963' + phone[1:]).first() or User.objects.create_user(
                phone, OWNER_PASSWORD, name=owner)
            r = Restaurant.objects.create(name=name, address=address)
            Restaurant.objects.filter(pk=r.pk).update(created_at=timezone.now() - timedelta(days=joined))
            Branch.objects.create(restaurant=r, name='الفرع الرئيسي', address=address)
            Membership.objects.create(restaurant=r, user=user, display_name=owner, role=Role.OWNER)
            sub = subscription_of(r)
            sub.plan = plans[pi]
            sub.trial_ends = t - timedelta(days=joined - 13)
            sub.save()
            r.billing_events.update(text=f'بدأت الفترة التجريبية لغاية {sub.trial_ends:%Y/%m/%d}',
                                    at=timezone.now() - timedelta(days=joined))
            price = plans[pi].price_usd
            if state == 'active':
                self._pay(r, team, t - timedelta(days=joined - 14), 3, price * 3)
                self._pay(r, team, t - timedelta(days=20), 3, price * 3, method='transfer', note='حوالة الهرم')
            elif state == 'trial_ending':
                sub.trial_ends = t + timedelta(days=2)
                sub.save()
            elif state == 'overdue':
                self._pay(r, team, t - timedelta(days=62), 2, price * 2)
            elif state == 'expired':
                self._pay(r, team, t - timedelta(days=77), 2, price * 2)
            elif state == 'suspended':
                self._pay(r, team, t - timedelta(days=37), 1, price)
                sub.suspend('ما رد على الهاتف بعد انتهاء الاشتراك', by=team)
        self.stdout.write(self.style.SUCCESS('Platform demo ready.'))
        self.stdout.write(f'Kasho team: {TEAM_PHONE} / {TEAM_PASSWORD}  ->  /platform/')

    def _pay(self, r, team, paid_on, months, amount, currency='USD', method='cash', note=''):
        """A payment made on a past date, extending cover like record_payment would have then."""
        sub = subscription_of(r)
        start = max(sub.access_until + timedelta(days=1), paid_on)
        end = add_months(start, months) - timedelta(days=1)
        Payment.objects.create(restaurant=r, months=months, amount=amount, currency=currency, method=method,
                               note=note, paid_on=paid_on, period_start=start, period_end=end,
                               previous_paid_until=sub.paid_until, recorded_by=team)
        sub.paid_until = end
        sub.save(update_fields=['paid_until'])
        e = Event.log(r, Event.Kind.PAYMENT, f'دفعة {amount:,.0f} {currency} عن {months} شهر · لغاية {end:%Y/%m/%d}', team)
        Event.objects.filter(pk=e.pk).update(at=timezone.make_aware(timezone.datetime.combine(paid_on, timezone.datetime.min.time())) + timedelta(hours=12))
