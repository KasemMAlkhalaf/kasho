import uuid
from datetime import timedelta
from decimal import Decimal as D
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.menu.models import Item
from apps.orders import services as orders
from apps.orders.models import Order, Shift
from apps.restaurants.models import Restaurant

from . import services
from .models import Ingredient, Move, RecipeLine, Supplier


class InventoryTests(TestCase):
    def setUp(self):
        cache.clear()
        call_command('seed_demo', empty_stock=True, stdout=StringIO())
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.branch = self.r.branches.get(name='الفرع الرئيسي')
        self.cashier = self.r.memberships.get(display_name='سامر')
        self.item = Item.objects.get(restaurant=self.r, name='شيش طاووق')
        self.chicken = Ingredient.objects.create(restaurant=self.r, name='صدر دجاج', unit='kg', min_stock=D('2'))
        self.bread = Ingredient.objects.create(restaurant=self.r, name='خبز', unit='pc')
        RecipeLine.objects.create(item=self.item, ingredient=self.chicken, qty=D('0.25'))
        RecipeLine.objects.create(item=self.item, ingredient=self.bread, qty=D('2'))
        Shift.objects.create(restaurant=self.r, branch=self.branch, opened_by=self.cashier)
        self.supplier = Supplier.objects.create(restaurant=self.r, name='مسلخ الشام')
        services.record_purchase(restaurant=self.r, branch=self.branch, supplier=self.supplier,
                                 lines=[(self.chicken, D('10'), D('60000')), (self.bread, D('100'), D('500'))],
                                 paid=D('300000'))

    def have(self, ing):
        return services.stock(self.branch).get(ing.id, D(0))

    def sell(self, qty=1, pay=True):
        order, _ = orders.create_order(
            restaurant=self.r, branch=self.branch, membership=self.cashier, device=None,
            data={'client_uuid': uuid.uuid4(), 'lines': [{'item': self.item.id, 'qty': qty}],
                  'payments': [{'method': 'cash', 'currency': 'SYP', 'amount': self.item.price * qty}] if pay else None})
        return order

    def test_purchase_adds_stock_and_owes_the_rest(self):
        self.assertEqual(self.have(self.chicken), D('10'))
        p = self.r.purchases.get()
        self.assertEqual((p.total, p.paid, p.due), (D('650000'), D('300000'), D('350000')))
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.cost, D('60000'))

    def test_average_cost_blends_old_and_new_stock(self):
        services.record_purchase(restaurant=self.r, branch=self.branch, supplier=None,
                                 lines=[(self.chicken, D('10'), D('70000'))])
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.cost, D('65000'))
        self.assertEqual(services.item_cost(self.item), D('17250'))  # 0.25×65000 + 2×500

    def test_paying_more_than_the_bill_is_refused(self):
        with self.assertRaises(ValidationError):
            services.record_purchase(restaurant=self.r, branch=self.branch, supplier=None,
                                     lines=[(self.bread, D('1'), D('500'))], paid=D('1000'))
        self.assertEqual(self.r.purchases.count(), 1)

    def test_sale_takes_the_recipe_and_cancel_gives_it_back(self):
        o = self.sell(qty=2, pay=False)
        self.assertEqual(self.have(self.chicken), D('9.5'))
        self.assertEqual(self.have(self.bread), D('96'))
        orders.cancel_order(o, self.cashier, 'غلط')
        self.assertEqual(self.have(self.chicken), D('10'))
        self.assertTrue(Move.objects.filter(order=o, kind=Move.Kind.RETURN).exists())

    def test_cancel_after_the_kitchen_started_is_a_loss(self):
        o = self.sell(pay=False)
        Order.objects.filter(pk=o.pk).update(kitchen_status=Order.Kitchen.PREPARING)
        o.refresh_from_db()
        orders.cancel_order(o, self.cashier, 'الزبون راح')
        self.assertEqual(self.have(self.chicken), D('9.75'))
        today = timezone.localdate()
        rep = services.cost_report(self.r, today - timedelta(days=1), today)
        self.assertEqual(rep['cancelled'], D('16000'))

    def test_items_without_recipe_take_nothing(self):
        other = Item.objects.filter(restaurant=self.r).exclude(pk=self.item.pk).first()
        before = Move.objects.count()
        orders.create_order(restaurant=self.r, branch=self.branch, membership=self.cashier, device=None,
                            data={'client_uuid': uuid.uuid4(), 'lines': [{'item': other.id, 'qty': 1,
                                  **({'size': other.sizes.first().name} if other.sizes.exists() else {})}]})
        self.assertEqual(Move.objects.count(), before)

    def test_count_fixes_the_stock_and_values_the_gap(self):
        self.sell()
        c = services.confirm_count(branch=self.branch, counted={self.chicken: D('9.5')})
        self.assertEqual(self.have(self.chicken), D('9.5'))
        self.assertEqual(c.value_diff, D('-15000'))  # 0.25 kg missing
        self.assertEqual(self.have(self.bread), D('98'))  # not counted, not touched

    def test_cost_report(self):
        self.sell(qty=2)
        services.record_waste(branch=self.branch, ingredient=self.bread, qty=D('10'))
        today = timezone.localdate()
        rep = services.cost_report(self.r, today, today)
        self.assertEqual(rep['sales'], self.item.price * 2)
        self.assertEqual(rep['cost'], D('32000'))
        self.assertEqual(rep['waste'], D('5000'))
        self.assertEqual(rep['gross'], self.item.price * 2 - D('32000'))

    def test_transfer_between_branches(self):
        other = self.r.branches.create(name='فرع المزة')
        services.transfer(source=self.branch, target=other, ingredient=self.chicken, qty=D('3'))
        self.assertEqual(self.have(self.chicken), D('7'))
        self.assertEqual(services.stock(other)[self.chicken.id], D('3'))
        self.assertEqual(services.total_stock(self.chicken), D('10'))


class StockPagesTests(TestCase):
    def setUp(self):
        cache.clear()
        call_command('seed_demo', stdout=StringIO())
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.base = f'/dashboard/r/{self.r.id}/'
        self.client.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})

    def test_every_page_opens_empty_and_full(self):
        pages = ['stock', 'stock/materials', 'stock/recipes', 'stock/recipes/addons', 'stock/purchases',
                 'stock/purchases/new', 'stock/counts', 'stock/moves']
        for p in pages:
            self.assertEqual(self.client.get(self.base + p).status_code, 200, p)
        self.client.post(self.base + 'stock/materials', {'name': 'رز', 'unit': 'kg', 'cost': '0', 'min_stock': '5'})
        rice = Ingredient.objects.get(restaurant=self.r, name='رز')
        item = Item.objects.filter(restaurant=self.r).first()
        self.client.post(f'{self.base}stock/recipes/{item.id}', {'ingredient': [rice.id], 'qty': ['0.2'], 'size': ['']})
        self.assertEqual(item.recipe.get().qty, D('0.2'))
        branch = self.r.branches.first()
        r = self.client.post(self.base + 'stock/purchases/new', {
            'branch': branch.id, 'supplier': '', 'date': '', 'invoice_no': '7',
            'ingredient': [rice.id, ''], 'qty': ['20', ''], 'price': ['15,000', ''], 'paid': '100000'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(services.stock(branch)[rice.id], D('20'))
        self.client.post(self.base + 'stock/counts', {'branch': branch.id, f'c_{rice.id}': '19'})
        self.client.post(self.base + 'stock/do', {'do': 'waste', 'branch': branch.id, 'ingredient': rice.id, 'qty': '1'})
        self.assertEqual(services.stock(branch)[rice.id], D('18'))
        for p in pages + [f'stock/recipes/{item.id}', f'stock/moves?ingredient={rice.id}&kind=count']:
            self.assertEqual(self.client.get(self.base + p).status_code, 200, p)
        self.assertContains(self.client.get(self.base + 'stock/purchases'), '200,000')
