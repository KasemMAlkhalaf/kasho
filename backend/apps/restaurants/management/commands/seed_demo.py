"""Fills an empty database with one fictional restaurant to try the system.

    python manage.py seed_demo

Owner sign-in:  0933000000 / kasho-demo-2026
Staff PINs:     cashier 1111, waiter 2222, kitchen 3333
The device key for the first cashier device is printed once.
"""
import os
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.menu.models import Category, Item, ItemSize, Modifier, ModifierGroup
from apps.restaurants.models import Branch, Device, Membership, Restaurant, Role

OWNER_PHONE = '0933000000'
OWNER_PASSWORD = 'kasho-demo-2026'

MENU = {
    'مشاوي': [('شيش طاووق', 45000), ('كباب حلبي', 55000), ('فروج مشوي', 90000)],
    'سندويش': [('شاورما دجاج', 18000), ('شاورما لحمة', 25000), ('فلافل', 8000)],
    'مقبلات': [('حمص', 15000), ('متبل', 15000), ('فتوش', 18000), ('تبولة', 18000)],
    'مشروبات': [('عصير برتقال', 12000), ('ليموناضة بالنعناع', 12000), ('قهوة عربية', 6000), ('شاي', 4000)],
}


class Command(BaseCommand):
    help = 'Create a fictional demo restaurant (مطعم الياسمين) with menu, staff and a device.'

    def add_arguments(self, parser):
        parser.add_argument('--sales', type=int, default=0, metavar='DAYS',
                            help='Also invent DAYS days of fictional sales history (for trying the dashboard).')
        parser.add_argument('--empty-stock', action='store_true',
                            help='Skip the demo materials, recipes, purchase and wages.')

    @transaction.atomic
    def handle(self, *args, **opts):
        if Restaurant.objects.filter(name='مطعم الياسمين').exists():
            raise CommandError('Demo data already exists.')

        owner = User.objects.filter(phone='+963933000000').first() or User.objects.create_user(
            OWNER_PHONE, OWNER_PASSWORD, name='صاحب مطعم الياسمين'
        )
        r = Restaurant.objects.create(name='مطعم الياسمين', phone='0110000000', address='دمشق',
                                      usd_rate=Decimal('13000'))
        main = Branch.objects.create(restaurant=r, name='الفرع الرئيسي', address='دمشق')
        Branch.objects.create(restaurant=r, name='فرع المزة', address='دمشق - المزة')

        owner_m = Membership.objects.create(restaurant=r, user=owner, display_name=owner.name, role=Role.OWNER)
        for name, role, pin in [('سامر', Role.CASHIER, '1111'), ('رامي', Role.WAITER, '2222'),
                                ('أبو خالد', Role.KITCHEN, '3333')]:
            m = Membership(restaurant=r, display_name=name, role=role)
            m.set_pin(pin)
            m.save()

        extras = ModifierGroup.objects.create(restaurant=r, name='إضافات', min_select=0, max_select=3)
        for i, (n, p) in enumerate([('ثوم زيادة', 2000), ('بطاطا', 5000), ('مخلل', 1000)]):
            Modifier.objects.create(group=extras, name=n, price=p, sort_order=i)
        sugar = ModifierGroup.objects.create(restaurant=r, name='السكر', min_select=1, max_select=1)
        for i, n in enumerate(['بدون سكر', 'وسط', 'حلو']):
            Modifier.objects.create(group=sugar, name=n, sort_order=i)

        for ci, (cat_name, items) in enumerate(MENU.items()):
            cat = Category.objects.create(restaurant=r, name=cat_name, sort_order=ci)
            for ii, (name, price) in enumerate(items):
                item = Item.objects.create(restaurant=r, category=cat, name=name, price=price, sort_order=ii)
                if cat_name in ('مشاوي', 'سندويش'):
                    item.modifier_groups.add(extras)
                if name in ('قهوة عربية', 'شاي'):
                    item.modifier_groups.add(sugar)
                if name == 'عصير برتقال':
                    ItemSize.objects.create(item=item, name='وسط', price=12000, sort_order=0)
                    ItemSize.objects.create(item=item, name='كبير', price=16000, sort_order=1)

        from apps.floors.demo import demo_floors
        demo_floors(main)
        from apps.inventory.demo import demo_stock
        from apps.online.models import settings_for
        online = settings_for(r)
        online.slug, online.app_enabled, online.qr_enabled, online.delivery_enabled = 'yasmine', True, True, True
        online.delivery_fee, online.message = 15000, 'أهلا فيكن! التوصيل داخل دمشق.'
        # Public demo: the Teryaq Bank demo has a fixed key for this restaurant
        # (its bank.demo_partners), so paying works right after a reset.
        key, secret = os.environ.get('KASHO_DEMO_TERYAQ_KEY'), os.environ.get('KASHO_DEMO_TERYAQ_WEBHOOK_SECRET')
        if key and secret:
            online.teryaq_enabled, online.teryaq_api_key, online.teryaq_webhook_secret = True, key, secret
        online.save()
        if not opts['empty_stock']:
            demo_stock(main)
        _, key = Device.register(branch=main, name='كاشير 1', created_by=owner_m)
        if opts['sales']:
            n = fake_history(r, main, opts['sales'])
            self.stdout.write(f'Invented {n} fictional orders over {opts["sales"]} days.')
        self.stdout.write(self.style.SUCCESS(f'Demo restaurant #{r.id} created.'))
        self.stdout.write(f'Owner: {OWNER_PHONE} / {OWNER_PASSWORD}')
        self.stdout.write('PINs: cashier 1111, waiter 2222, kitchen 3333')
        self.stdout.write(f'Device key (keep it, shown once): {key}')


def fake_history(restaurant, branch, days):
    """Fictional orders, busier at lunch and dinner and on weekends."""
    import random
    import uuid
    from datetime import datetime, time, timedelta

    from django.utils import timezone

    from apps.orders import services
    from apps.orders.models import Shift, business_date

    rnd = random.Random(7)
    staff = list(restaurant.memberships.filter(role__in=[Role.CASHIER, Role.OWNER]))
    cashier = restaurant.memberships.get(role=Role.CASHIER)
    items = list(restaurant.items.prefetch_related('sizes', 'modifier_groups__modifiers'))
    weights = [5 if i.category.name in ('سندويش', 'مشروبات') else 3 for i in items]
    tz = timezone.get_current_timezone()
    count = 0
    today = business_date()
    for back in range(days - 1, -1, -1):
        day = today - timedelta(days=back)
        opened = timezone.make_aware(datetime.combine(day, time(10, 30)), tz)
        shift = Shift.objects.create(restaurant=restaurant, branch=branch, opened_by=cashier, opened_at=opened,
                                     opening_syp=Decimal('100000'))
        busy = 1.4 if day.weekday() in (3, 4) else 1.0  # Thursday, Friday
        for _ in range(int(rnd.randint(18, 34) * busy)):
            hour = rnd.choices(range(11, 24), weights=[2, 5, 7, 5, 3, 2, 3, 5, 7, 8, 6, 3, 1])[0]
            at = timezone.make_aware(datetime.combine(day, time(hour, rnd.randint(0, 59))), tz)
            if at > timezone.now():
                continue
            lines = []
            for item in rnd.choices(items, weights=weights, k=rnd.randint(1, 4)):
                line = {'item': item.id, 'qty': rnd.choice([1, 1, 1, 2, 3])}
                sizes = list(item.sizes.all())
                if sizes:
                    line['size'] = rnd.choice(sizes).id
                mods = []
                for g in item.modifier_groups.all():
                    opts = list(g.modifiers.all())
                    mods += rnd.sample(opts, rnd.randint(g.min_select, min(g.max_select, len(opts), max(g.min_select, 1))))
                line['modifiers'] = [m.id for m in mods]
                lines.append(line)
            data = {'client_uuid': uuid.uuid4(), 'lines': lines,
                    'type': rnd.choice(['takeaway', 'takeaway', 'dine_in', 'delivery'])}
            if data['type'] == 'dine_in':
                data['table'] = str(rnd.randint(1, 12))
            order, _ = services.create_order(restaurant=restaurant, branch=branch, membership=rnd.choice(staff),
                                             device=None, data=data, created_at=at)
            if rnd.random() < 0.04:
                services.cancel_order(order, cashier, '')
                continue
            if rnd.random() < 0.12 and restaurant.usd_rate:
                usd = (order.total / restaurant.usd_rate).quantize(Decimal('1')) + 1
                pays = [{'method': 'cash', 'currency': 'USD', 'amount': usd}]
            elif rnd.random() < 0.15:
                pays = [{'method': 'card', 'currency': 'SYP', 'amount': order.total}]
            else:
                pays = [{'method': 'cash', 'currency': 'SYP', 'amount': (order.total / 5000).quantize(Decimal('1'), rounding='ROUND_CEILING') * 5000}]
            services.pay_order(order, pays, cashier, shift=shift, at=at)
            count += 1
        if back > 0:
            t = shift.totals()
            shift.closed_at = timezone.make_aware(datetime.combine(day, time(23, 55)), tz)
            shift.closed_by = cashier
            shift.counted_syp = t['expected_syp'] - rnd.choice([0, 0, 0, 0, 1000, 2000, -500])
            shift.counted_usd = t['expected_usd']
            shift.save()
    return count
