"""Customers order from their phones: from the restaurant's link (pickup or
delivery) or from the QR on a table. They pay at the restaurant or with
their Teryaq Bank wallet. Each restaurant is its own merchant at Teryaq Bank,
so the money goes straight to the restaurant, never through Kasho."""
import re
import secrets

from django.db import models
from django.utils import timezone

from apps.orders.models import MONEY, ZERO, Order


def _token():
    return secrets.token_urlsafe(16)


class OnlineSettings(models.Model):
    restaurant = models.OneToOneField('restaurants.Restaurant', on_delete=models.CASCADE, related_name='online')
    slug = models.SlugField('رابط المطعم', max_length=40, unique=True, allow_unicode=False,
                            help_text='The customer link: /m/<slug>')
    branch = models.ForeignKey('restaurants.Branch', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                               help_text='Where pickup and delivery orders go')

    app_enabled = models.BooleanField('الطلب من رابط المطعم', default=False)
    pickup_enabled = models.BooleanField('استلام من المطعم', default=True)
    delivery_enabled = models.BooleanField('توصيل', default=False)
    delivery_fee = models.DecimalField('أجرة التوصيل', default=ZERO, **MONEY)
    min_order = models.DecimalField('أقل طلب للتوصيل', default=ZERO, **MONEY)

    qr_enabled = models.BooleanField('الطلب من QR الطاولة', default=False)
    qr_approval = models.BooleanField('طلبات QR بدها موافقة الكاشير', default=True,
                                      help_text='Unless paid online, a table order waits for a staff member to accept it')
    qr_bill = models.BooleanField('الزبون بيشوف فاتورة الطاولة ويدفعها', default=True)

    pay_at_restaurant = models.BooleanField('الدفع بالمطعم / عند الاستلام', default=True)
    teryaq_enabled = models.BooleanField('الدفع بترياق بنك', default=False)
    teryaq_api_key = models.CharField('مفتاح ترياق بنك', max_length=200, blank=True)
    teryaq_webhook_secret = models.CharField('سر الإشعارات', max_length=200, blank=True)

    message = models.CharField('رسالة للزبائن', max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'إعدادات الطلب أونلاين'
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.slug

    @property
    def teryaq_ready(self):
        return self.teryaq_enabled and bool(self.teryaq_api_key)

    @property
    def order_branch(self):
        return self.branch if self.branch and self.branch.is_active else \
            self.restaurant.branches.filter(is_active=True).first()


def settings_for(restaurant):
    s = OnlineSettings.objects.filter(restaurant=restaurant).first()
    if s:
        return s
    base = re.sub(r'[^a-z0-9]+', '-', (restaurant.name or '').lower()).strip('-')[:20] or 'r'
    slug = f'{base}-{restaurant.id}' if base != 'r' else f'r{restaurant.id}'
    while OnlineSettings.objects.filter(slug=slug).exists():
        slug = f'r{restaurant.id}-{secrets.token_hex(2)}'
    return OnlineSettings.objects.create(restaurant=restaurant, slug=slug)


class CustomerOrder(models.Model):
    """What the customer sent. It becomes a real order (with a number, in
    the kitchen) once it's paid online or a staff member accepts it."""

    class Kind(models.TextChoices):
        TABLE = 'table', 'على الطاولة'
        PICKUP = 'pickup', 'استلام'
        DELIVERY = 'delivery', 'توصيل'

    class Status(models.TextChoices):
        AWAITING_PAYMENT = 'awaiting_payment', 'بانتظار الدفع'
        PENDING = 'pending', 'بانتظار الموافقة'
        ACCEPTED = 'accepted', 'انقبل'
        REJECTED = 'rejected', 'انرفض'
        EXPIRED = 'expired', 'ما اندفع'

    class Pay(models.TextChoices):
        RESTAURANT = 'restaurant', 'بالمطعم / عند الاستلام'
        TERYAQ = 'teryaq', 'ترياق بنك'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='customer_orders')
    branch = models.ForeignKey('restaurants.Branch', on_delete=models.CASCADE, related_name='+')
    token = models.CharField(max_length=32, unique=True, default=_token, help_text='The customer follows the order with it')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    table = models.ForeignKey('floors.Table', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField('الاسم', max_length=80, blank=True)
    phone = models.CharField('الهاتف', max_length=20, blank=True)
    address = models.CharField('العنوان', max_length=255, blank=True)
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    lines = models.JSONField(help_text='As sent, checked against the menu: [{item, size, modifiers, qty, note}]')
    summary = models.JSONField(default=list, help_text='[{name, size, modifiers, qty, line_total}] for showing')
    subtotal = models.DecimalField(**MONEY)
    delivery_fee = models.DecimalField(default=ZERO, **MONEY)
    total = models.DecimalField(**MONEY)
    pay = models.CharField(max_length=10, choices=Pay.choices)
    status = models.CharField(max_length=20, choices=Status.choices)
    order = models.OneToOneField(Order, null=True, blank=True, on_delete=models.SET_NULL, related_name='customer_order')
    reject_reason = models.CharField(max_length=255, blank=True)
    decided_by = models.ForeignKey('restaurants.Membership', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'طلب زبون'
        verbose_name_plural = 'طلبات الزبائن'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['restaurant', 'status'])]

    def __str__(self):
        return f'{self.get_kind_display()} · {self.name or self.table or self.token[:6]}'


class BankPayment(models.Model):
    """A payment request at Teryaq Bank and what it pays for: a customer's
    order, an order at the till, or a table's whole bill."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'بانتظار الدفع'
        SUCCEEDED = 'succeeded', 'مدفوع'
        EXPIRED = 'expired', 'انتهت المهلة'
        CANCELLED = 'cancelled', 'ملغى'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='bank_payments')
    intent_id = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(**MONEY)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    qr_payload = models.CharField(max_length=255)
    expires_at = models.DateTimeField()
    customer_order = models.ForeignKey(CustomerOrder, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name='bank_payments')
    orders = models.ManyToManyField(Order, blank=True, related_name='bank_payments',
                                    help_text='The open orders it pays (till or table bill)')
    table = models.ForeignKey('floors.Table', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    refunded = models.DecimalField(default=ZERO, **MONEY)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey('restaurants.Membership', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(default=timezone.now)
    paid_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True, help_text='Last time we asked the bank ourselves')

    class Meta:
        verbose_name = 'دفعة ترياق بنك'
        verbose_name_plural = 'دفعات ترياق بنك'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.intent_id} · {self.amount}'

    @property
    def link(self):
        return self.qr_payload

    def as_json(self):
        return {'id': self.intent_id, 'status': self.status, 'amount': str(self.amount),
                'qr_payload': self.qr_payload, 'expires_at': self.expires_at, 'paid_at': self.paid_at}
