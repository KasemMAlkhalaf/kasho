"""Kasho's own business: plans, each restaurant's subscription, the
payments Kasho receives, and a log of what the Kasho team changed.

There is no background job. A subscription's state is worked out from its
dates whenever it is read:

    trial      inside the free trial, nothing paid yet
    active     paid up to `paid_until`
    overdue    the paid (or trial) period ended, but within the grace days:
               everything still works and the cashier sees a warning
    expired    past the grace days: staff can no longer sign in or sell
    suspended  stopped by hand by the Kasho team
"""
import calendar
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

TRIAL_DAYS = getattr(settings, 'KASHO_TRIAL_DAYS', 14)
GRACE_DAYS = getattr(settings, 'KASHO_GRACE_DAYS', 5)
WARN_DAYS = 5  # the cashier starts seeing "ends in N days"


def today():
    return timezone.localdate()


def add_months(d, months):
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def start_of(d):
    """Midnight at the start of local date d, as an aware datetime."""
    return timezone.make_aware(datetime.combine(d, time.min))


class Plan(models.Model):
    name = models.CharField('اسم الخطة', max_length=60)
    price_usd = models.DecimalField('السعر الشهري ($)', max_digits=8, decimal_places=2)
    max_branches = models.PositiveIntegerField('أقصى عدد فروع', default=1, help_text='0 = بلا حد')
    max_devices = models.PositiveIntegerField('أقصى عدد أجهزة', default=2, help_text='0 = بلا حد')
    is_active = models.BooleanField('متاحة للمطاعم الجديدة', default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'خطة'
        verbose_name_plural = 'الخطط'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.name

    @classmethod
    def default(cls):
        return cls.objects.filter(is_active=True).first() or cls.objects.first()


class Status(models.TextChoices):
    TRIAL = 'trial', 'تجريبي'
    ACTIVE = 'active', 'فعّال'
    OVERDUE = 'overdue', 'متأخر بالدفع'
    EXPIRED = 'expired', 'منتهي'
    SUSPENDED = 'suspended', 'موقوف'


BLOCKED = {Status.EXPIRED, Status.SUSPENDED}


class Subscription(models.Model):
    restaurant = models.OneToOneField('restaurants.Restaurant', on_delete=models.CASCADE, related_name='subscription')
    plan = models.ForeignKey(Plan, null=True, on_delete=models.PROTECT, related_name='subscriptions')
    trial_ends = models.DateField('آخر يوم تجريبي')
    paid_until = models.DateField('مدفوع لغاية', null=True, blank=True)
    suspended = models.BooleanField('موقوف يدوياً', default=False)
    suspended_reason = models.CharField('سبب الإيقاف', max_length=255, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField('ملاحظات', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'اشتراك'
        verbose_name_plural = 'الاشتراكات'

    def __str__(self):
        return f'{self.restaurant} · {self.get_status_display()}'

    @classmethod
    def start(cls, restaurant, plan=None, trial_days=TRIAL_DAYS):
        sub, created = cls.objects.get_or_create(
            restaurant=restaurant,
            defaults={'plan': plan or Plan.default(), 'trial_ends': today() + timedelta(days=max(trial_days, 0) - 1)},
        )
        if created:
            Event.log(restaurant, Event.Kind.CREATED, f'بدأت الفترة التجريبية لغاية {sub.trial_ends:%Y/%m/%d}')
        return sub

    # ---- state, worked out from the dates ----

    @property
    def access_until(self):
        """Last day the restaurant is covered (trial or paid)."""
        return max(self.trial_ends, self.paid_until) if self.paid_until else self.trial_ends

    @property
    def grace_until(self):
        return self.access_until + timedelta(days=GRACE_DAYS)

    @property
    def status(self):
        t = today()
        if self.suspended:
            return Status.SUSPENDED
        if t <= self.access_until:
            return Status.ACTIVE if self.paid_until and self.paid_until >= t else Status.TRIAL
        if t <= self.grace_until:
            return Status.OVERDUE
        return Status.EXPIRED

    def get_status_display(self):
        return Status(self.status).label

    @property
    def is_blocked(self):
        return self.status in BLOCKED

    @property
    def days_left(self):
        """Days of cover left including today; negative once it ran out."""
        return (self.access_until - today()).days + 1

    @property
    def days_over(self):
        """Days since the cover ended (0 while covered)."""
        return max((today() - self.access_until).days, 0)

    @property
    def blocks_at(self):
        """When staff stop being able to work: an order taken offline before
        this moment is still accepted when the device syncs."""
        if self.suspended:
            return self.suspended_at or timezone.now()
        return start_of(self.grace_until + timedelta(days=1))

    def warning(self):
        """What the cashier and the owner should read now, or ''."""
        s, d = self.status, self.days_left
        if s == Status.SUSPENDED:
            return 'اشتراك المطعم موقوف. تواصل مع كاشو.'
        if s == Status.EXPIRED:
            return 'انتهى اشتراك المطعم. تواصل مع كاشو للتجديد.'
        if s == Status.OVERDUE:
            left = (self.grace_until - today()).days + 1
            return f'انتهى الاشتراك. النظام رح يوقف بعد {left} يوم إذا ما تجدد.'
        if d <= WARN_DAYS:
            what = 'الفترة التجريبية' if s == Status.TRIAL else 'الاشتراك'
            return f'{what} بتخلص بعد {d} يوم.' if d > 1 else f'{what} بتخلص اليوم.'
        return ''

    def as_json(self):
        return {
            'status': self.status,
            'label': self.get_status_display(),
            'plan': self.plan.name if self.plan else None,
            'access_until': self.access_until,
            'days_left': self.days_left,
            'blocked': self.is_blocked,
            'blocks_at': self.blocks_at,
            'warning': self.warning(),
        }

    # ---- limits ----

    def limit_message(self, what):
        """Why one more branch/device isn't allowed, or None. The free trial
        is unrestricted so a restaurant can try everything."""
        plan = self.plan
        if plan is None or self.status == Status.TRIAL:
            return None
        r = self.restaurant
        if what == 'branch' and plan.max_branches and r.branches.filter(is_active=True).count() >= plan.max_branches:
            return f'خطة «{plan.name}» بتسمح بـ {plan.max_branches} فرع بس. تواصل مع كاشو لترقية الخطة.'
        if what == 'device' and plan.max_devices and r.devices.filter(is_active=True).count() >= plan.max_devices:
            return f'خطة «{plan.name}» بتسمح بـ {plan.max_devices} جهاز بس. أوقف جهاز قديم أو تواصل مع كاشو لترقية الخطة.'
        return None

    # ---- changes made by the Kasho team ----

    @transaction.atomic
    def record_payment(self, *, months, amount, currency, method='cash', note='', by=None, paid_on=None):
        """Adds `months` after the current cover ends (or from today if it
        already ran out)."""
        start = max(self.access_until + timedelta(days=1), today())
        end = add_months(start, months) - timedelta(days=1)
        p = Payment.objects.create(
            restaurant=self.restaurant, months=months, amount=amount, currency=currency, method=method,
            note=note, paid_on=paid_on or today(), period_start=start, period_end=end,
            previous_paid_until=self.paid_until, recorded_by=by,
        )
        self.paid_until = end
        self.save(update_fields=['paid_until'])
        Event.log(self.restaurant, Event.Kind.PAYMENT,
                  f'دفعة {amount:,.0f} {currency} عن {months} شهر · لغاية {end:%Y/%m/%d}', by)
        return p

    @transaction.atomic
    def void_payment(self, payment, by=None):
        """Only the latest payment can be undone; the cover goes back to what it was."""
        latest = self.restaurant.billing_payments.filter(voided=False).order_by('-id').first()
        if latest is None or latest.pk != payment.pk:
            raise ValueError('بس آخر دفعة فيك تلغيها.')
        payment.voided = True
        payment.save(update_fields=['voided'])
        self.paid_until = payment.previous_paid_until
        self.save(update_fields=['paid_until'])
        Event.log(self.restaurant, Event.Kind.PAYMENT_VOID, f'إلغاء دفعة {payment.amount:,.0f} {payment.currency}', by)

    def extend_trial(self, days, by=None):
        self.trial_ends = max(self.trial_ends, today() - timedelta(days=1)) + timedelta(days=days)
        self.save(update_fields=['trial_ends'])
        Event.log(self.restaurant, Event.Kind.TRIAL, f'تمديد التجربة {days} يوم · لغاية {self.trial_ends:%Y/%m/%d}', by)

    def change_plan(self, plan, by=None):
        old = self.plan
        self.plan = plan
        self.save(update_fields=['plan'])
        Event.log(self.restaurant, Event.Kind.PLAN, f'تغيير الخطة من «{old}» إلى «{plan}»', by)

    def suspend(self, reason, by=None):
        self.suspended, self.suspended_reason, self.suspended_at = True, reason, timezone.now()
        self.save(update_fields=['suspended', 'suspended_reason', 'suspended_at'])
        Event.log(self.restaurant, Event.Kind.SUSPENDED, f'إيقاف: {reason}' if reason else 'إيقاف', by)
        from apps.accounts.models import ApiToken
        ApiToken.objects.filter(membership__restaurant=self.restaurant).delete()  # staff out now

    def resume(self, by=None):
        self.suspended, self.suspended_reason, self.suspended_at = False, '', None
        self.save(update_fields=['suspended', 'suspended_reason', 'suspended_at'])
        Event.log(self.restaurant, Event.Kind.RESUMED, 'إعادة تشغيل', by)


class Payment(models.Model):
    """Money a restaurant paid Kasho, recorded by hand."""

    class Method(models.TextChoices):
        CASH = 'cash', 'كاش'
        TRANSFER = 'transfer', 'حوالة'
        OTHER = 'other', 'غير ذلك'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='billing_payments')
    amount = models.DecimalField('المبلغ', max_digits=14, decimal_places=2)
    currency = models.CharField('العملة', max_length=3, default='USD', choices=[('USD', 'دولار'), ('SYP', 'ليرة')])
    method = models.CharField('الطريقة', max_length=10, choices=Method.choices, default=Method.CASH)
    months = models.PositiveIntegerField('عدد الأشهر')
    paid_on = models.DateField('تاريخ الدفع')
    period_start = models.DateField()
    period_end = models.DateField()
    previous_paid_until = models.DateField(null=True, blank=True)
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    voided = models.BooleanField('ملغاة', default=False)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'دفعة اشتراك'
        verbose_name_plural = 'دفعات الاشتراكات'
        ordering = ['-paid_on', '-id']

    def __str__(self):
        return f'{self.restaurant} · {self.amount} {self.currency}'


class Event(models.Model):
    class Kind(models.TextChoices):
        CREATED = 'created', 'بداية'
        PAYMENT = 'payment', 'دفعة'
        PAYMENT_VOID = 'payment_void', 'إلغاء دفعة'
        TRIAL = 'trial', 'تمديد تجربة'
        PLAN = 'plan', 'تغيير خطة'
        SUSPENDED = 'suspended', 'إيقاف'
        RESUMED = 'resumed', 'إعادة تشغيل'
        NOTE = 'note', 'ملاحظة'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='billing_events')
    kind = models.CharField(max_length=20, choices=Kind.choices)
    text = models.CharField(max_length=255)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at', '-id']

    @classmethod
    def log(cls, restaurant, kind, text, by=None):
        return cls.objects.create(restaurant=restaurant, kind=kind, text=text[:255], by=by)


def subscription_of(restaurant):
    """The restaurant's subscription, creating a trial for one made before billing existed."""
    try:
        return restaurant.subscription
    except Subscription.DoesNotExist:
        return Subscription.start(restaurant)


ZERO = Decimal('0')
