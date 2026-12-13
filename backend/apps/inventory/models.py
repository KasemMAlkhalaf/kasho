"""The warehouse (المستودع).

Materials (المواد) belong to the restaurant; stock is kept per branch as a
ledger of movements, so every kilo can be traced: bought, sold, wasted,
moved between branches, or corrected by a count. The stock of a material in
a branch is the sum of its movements there.

Menu items and add-ons have recipes. Each sale takes its recipe out of the
branch's stock at the material's current average cost, so the cost and the
profit of every dish are known."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

QTY = dict(max_digits=14, decimal_places=3)
MONEY = dict(max_digits=14, decimal_places=2)
ZERO = Decimal('0')


class Unit(models.TextChoices):
    KG = 'kg', 'كغ'
    G = 'g', 'غرام'
    L = 'l', 'لتر'
    ML = 'ml', 'مل'
    PIECE = 'pc', 'قطعة'
    PACK = 'pack', 'علبة'


class Ingredient(models.Model):
    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='ingredients')
    name = models.CharField('المادة', max_length=80)
    unit = models.CharField('الوحدة', max_length=6, choices=Unit.choices, default=Unit.KG)
    cost = models.DecimalField('الكلفة للوحدة (ل.س)', default=ZERO, help_text='متوسط سعر الشراء، بيتحدّث مع كل فاتورة',
                               max_digits=14, decimal_places=4)
    min_stock = models.DecimalField('الحد الأدنى', default=ZERO, help_text='تحتو بيطلع تنبيه', **QTY)
    is_active = models.BooleanField('مستعملة', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'مادة'
        verbose_name_plural = 'المواد'
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['restaurant', 'name'], name='ingredient_name_unique')]

    def __str__(self):
        return self.name


class Supplier(models.Model):
    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='suppliers')
    name = models.CharField('المورّد', max_length=120)
    phone = models.CharField('الهاتف', max_length=30, blank=True)
    note = models.CharField('ملاحظة', max_length=255, blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class RecipeLine(models.Model):
    """How much of a material one menu item takes. `size` empty = every size;
    a line for a size is added on top of the common ones."""

    item = models.ForeignKey('menu.Item', on_delete=models.CASCADE, related_name='recipe')
    size = models.ForeignKey('menu.ItemSize', null=True, blank=True, on_delete=models.CASCADE, related_name='recipe')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name='+')
    qty = models.DecimalField('الكمية', **QTY)

    class Meta:
        ordering = ['id']


class ModifierRecipeLine(models.Model):
    """What an add-on takes, e.g. «بطاطا زيادة» = 0.15 كغ بطاطا."""

    modifier = models.ForeignKey('menu.Modifier', on_delete=models.CASCADE, related_name='recipe')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name='+')
    qty = models.DecimalField('الكمية', **QTY)

    class Meta:
        ordering = ['id']


class Purchase(models.Model):
    """A supplier's invoice: materials into a branch."""

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='purchases')
    branch = models.ForeignKey('restaurants.Branch', on_delete=models.PROTECT, related_name='purchases')
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL, related_name='purchases')
    date = models.DateField('التاريخ', default=timezone.localdate)
    invoice_no = models.CharField('رقم الفاتورة', max_length=40, blank=True)
    total = models.DecimalField('المجموع', default=ZERO, **MONEY)
    paid = models.DecimalField('المدفوع', default=ZERO, **MONEY)
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']

    @property
    def due(self):
        return self.total - self.paid


class PurchaseLine(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name='lines')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name='+')
    qty = models.DecimalField(**QTY)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)
    line_total = models.DecimalField(**MONEY)

    class Meta:
        ordering = ['id']


class StockCount(models.Model):
    """A count of the shelves (جرد). Confirming it corrects the stock to what
    was counted; the differences are what went missing (or extra)."""

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='stock_counts')
    branch = models.ForeignKey('restaurants.Branch', on_delete=models.PROTECT, related_name='stock_counts')
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    value_diff = models.DecimalField('قيمة الفرق', default=ZERO, **MONEY)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class StockCountLine(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name='lines')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name='+')
    expected = models.DecimalField(**QTY)
    counted = models.DecimalField(**QTY)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta:
        ordering = ['ingredient__name']

    @property
    def diff(self):
        return self.counted - self.expected

    @property
    def value(self):
        return (self.diff * self.unit_cost).quantize(Decimal('0.01'))


class Move(models.Model):
    """One change to a branch's stock of a material (+ in, − out)."""

    class Kind(models.TextChoices):
        PURCHASE = 'purchase', 'شراء'
        SALE = 'sale', 'بيع'
        RETURN = 'return', 'رجوع طلب ملغى'
        WASTE = 'waste', 'هدر'
        COUNT = 'count', 'تصحيح جرد'
        TRANSFER = 'transfer', 'نقل بين الفروع'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='stock_moves')
    branch = models.ForeignKey('restaurants.Branch', on_delete=models.PROTECT, related_name='stock_moves')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name='moves')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    qty = models.DecimalField(**QTY)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=ZERO)
    order = models.ForeignKey('orders.Order', null=True, blank=True, on_delete=models.SET_NULL, related_name='stock_moves')
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.CASCADE, related_name='moves')
    count = models.ForeignKey(StockCount, null=True, blank=True, on_delete=models.CASCADE, related_name='moves')
    note = models.CharField(max_length=255, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-at', '-id']
        indexes = [models.Index(fields=['branch', 'ingredient']), models.Index(fields=['restaurant', 'kind', 'at'])]

    @property
    def value(self):
        return (self.qty * self.unit_cost).quantize(Decimal('0.01'))
