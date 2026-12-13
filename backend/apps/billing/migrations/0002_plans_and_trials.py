"""Three starting plans (prices are placeholders, edited from /platform/plans),
and a fresh trial for every restaurant that existed before billing."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import migrations
from django.utils import timezone

PLANS = [
    ('أساسي', Decimal('15'), 1, 2),
    ('مطعم', Decimal('25'), 2, 5),
    ('سلسلة', Decimal('45'), 0, 0),
]


def forward(apps, schema_editor):
    Plan = apps.get_model('billing', 'Plan')
    Subscription = apps.get_model('billing', 'Subscription')
    Restaurant = apps.get_model('restaurants', 'Restaurant')
    if not Plan.objects.exists():
        for i, (name, price, branches, devices) in enumerate(PLANS):
            Plan.objects.create(name=name, price_usd=price, max_branches=branches, max_devices=devices, sort_order=i)
    plan = Plan.objects.order_by('sort_order', 'id').first()
    ends = timezone.localdate() + timedelta(days=getattr(settings, 'KASHO_TRIAL_DAYS', 14) - 1)
    for r in Restaurant.objects.filter(subscription__isnull=True):
        Subscription.objects.create(restaurant=r, plan=plan, trial_ends=ends)


class Migration(migrations.Migration):
    dependencies = [('billing', '0001_initial'), ('restaurants', '0001_initial')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
