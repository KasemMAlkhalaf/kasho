import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.menu.models import Item
from apps.restaurants.models import Branch, Device, Membership, Restaurant

MONEY = dict(max_digits=14, decimal_places=2)
ZERO = Decimal('0')
DAY_STARTS_AT_HOUR = 4  # an order at 1 a.m. still belongs to the previous working day


def business_date(at=None):
    return (timezone.localtime(at or timezone.now()) - timedelta(hours=DAY_STARTS_AT_HOUR)).date()


class Currency(models.TextChoices):
    SYP = 'SYP', 'ليرة سورية'
    USD = 'USD', 'دولار'


class Shift(models.Model):
    """A cashier drawer session in one branch: opened with the cash in the
    drawer, closed with the counted cash, so differences show up."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='shifts')
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name='shifts')
    opened_by = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name='+')
    opened_at = models.DateTimeField(default=timezone.now)
    opening_syp = models.DecimalField('نقد البداية ل.س', default=ZERO, **MONEY)
    opening_usd = models.DecimalField('نقد البداية $', default=ZERO, **MONEY)
    closed_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    closed_at = models.DateTimeField(null=True, blank=True)
    counted_syp = models.DecimalField('النقد المعدود ل.س', null=True, blank=True, **MONEY)
    counted_usd = models.DecimalField('النقد المعدود $', null=True, blank=True, **MONEY)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = 'وردية'
        verbose_name_plural = 'الورديات'
        ordering = ['-opened_at']
        constraints = [
            models.UniqueConstraint(fields=['branch'], condition=Q(closed_at__isnull=True), name='one_open_shift_per_branch'),
        ]

    def __str__(self):
        return f'وردية {self.id} · {self.branch}'

    def totals(self):
        """Money taken in this shift, and the cash the drawer should hold.
        Payments of orders cancelled later were handed back, so they don't count."""
        pays = list(self.payments.filter(order__status=Order.Status.PAID))
        sums = {}
        for p in pays:
            key = f'{p.method}_{p.currency}'
            sums[key] = sums.get(key, ZERO) + p.amount
        orders = list(Order.objects.filter(payments__in=pays).distinct())
        change = sum((o.change_due for o in orders), ZERO)
        cash_syp = sums.get('cash_SYP', ZERO)
        cash_usd = sums.get('cash_USD', ZERO)
        return {
            'orders': len(orders),
            'sales_syp': sum((p.amount_syp for p in pays), ZERO) - change,
            'cash_syp': cash_syp,
            'cash_usd': cash_usd,
            'card_syp': sums.get('card_SYP', ZERO),
            'change_given_syp': change,
            'expected_syp': self.opening_syp + cash_syp - change,
            'expected_usd': self.opening_usd + cash_usd,
        }


class Order(models.Model):
    class Type(models.TextChoices):
        DINE_IN = 'dine_in', 'صالة'
        TAKEAWAY = 'takeaway', 'سفري'
        DELIVERY = 'delivery', 'توصيل'

    class Kitchen(models.TextChoices):
        NEW = 'new', 'جديد'
        PREPARING = 'preparing', 'عم يتحضّر'
        READY = 'ready', 'جاهز'
        DONE = 'done', 'انسلّم'

    class Source(models.TextChoices):
        POS = 'pos', 'الكاشير'
        QR = 'qr', 'QR الطاولة'
        APP = 'app', 'تطبيق الزبائن'

    class Status(models.TextChoices):
        OPEN = 'open', 'مفتوح'
        PAID = 'paid', 'مدفوع'
        CANCELLED = 'cancelled', 'ملغى'

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='orders')
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name='orders')
    client_uuid = models.UUIDField(default=uuid.uuid4, help_text='Sent by the device; a retry never makes a second order')
    business_date = models.DateField(default=business_date)
    number = models.PositiveIntegerField('رقم الطلب')
    type = models.CharField('النوع', max_length=10, choices=Type.choices, default=Type.TAKEAWAY)
    table = models.CharField('الطاولة', max_length=20, blank=True)
    table_ref = models.ForeignKey('floors.Table', null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name='orders', help_text='The table on the floor plan, if any')
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    status = models.CharField('الحالة', max_length=10, choices=Status.choices, default=Status.OPEN)
    subtotal = models.DecimalField(default=ZERO, **MONEY)
    discount = models.DecimalField('الخصم', default=ZERO, **MONEY)
    delivery_fee = models.DecimalField('أجرة التوصيل', default=ZERO, **MONEY)
    total = models.DecimalField(default=ZERO, **MONEY)
    change_due = models.DecimalField('الباقي للزبون', default=ZERO, **MONEY)
    created_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.PROTECT, related_name='+',
                                   help_text='Empty for a customer order that went to the kitchen by itself (paid online)')
    source = models.CharField('المصدر', max_length=5, choices=Source.choices, default=Source.POS)
    customer_name = models.CharField('اسم الزبون', max_length=80, blank=True)
    customer_phone = models.CharField('هاتف الزبون', max_length=20, blank=True)
    address = models.CharField('عنوان التوصيل', max_length=255, blank=True)
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    device_ref = models.CharField('رقم مؤقت من الجهاز', max_length=20, blank=True,
                                  help_text='Shown on receipts printed while the device was offline')
    created_at = models.DateTimeField(default=timezone.now)
    synced_at = models.DateTimeField(null=True, blank=True, help_text='Set when the order arrived later from an offline device')
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    cancel_reason = models.CharField(max_length=255, blank=True)
    kitchen_status = models.CharField('حالة المطبخ', max_length=10, choices=Kitchen.choices, default=Kitchen.NEW)
    kitchen_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'طلب'
        verbose_name_plural = 'الطلبات'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['branch', 'business_date', 'kitchen_status'])]
        constraints = [
            models.UniqueConstraint(fields=['restaurant', 'client_uuid'], name='order_client_uuid_unique'),
            models.UniqueConstraint(fields=['branch', 'business_date', 'number'], name='order_number_per_day'),
        ]

    def __str__(self):
        return f'#{self.number} ({self.business_date})'

    @property
    def taken_by(self):
        return self.created_by.display_name if self.created_by_id else self.get_source_display()

    @property
    def paid_syp(self):
        return sum((p.amount_syp for p in self.payments.all()), ZERO)


class OrderLine(models.Model):
    """A copy of what was sold at the price it was sold for; later menu
    edits never change old orders."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, null=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField(max_length=120)
    size_name = models.CharField(max_length=60, blank=True)
    modifiers = models.JSONField(default=list, help_text='[{"id", "name", "price"}]')
    unit_price = models.DecimalField(**MONEY)
    qty = models.PositiveIntegerField(default=1)
    line_total = models.DecimalField(**MONEY)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['id']


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = 'cash', 'نقدي'
        CARD = 'card', 'بطاقة / تحويل'
        TERYAQ = 'teryaq', 'ترياق بنك'

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='payments')
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.PROTECT, related_name='payments',
                              help_text='Empty for money that never went through a drawer (paid online)')
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.SYP)
    amount = models.DecimalField(**MONEY)
    rate = models.DecimalField('سعر الدولار وقتها', default=Decimal('1'), max_digits=12, decimal_places=2)
    amount_syp = models.DecimalField(**MONEY)
    created_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(default=timezone.now)
    reference = models.CharField('مرجع الدفع', max_length=64, blank=True, help_text='Teryaq Bank payment id')
    late = models.BooleanField(default=False, help_text='Arrived from an offline device after its shift was closed')

    class Meta:
        ordering = ['id']
