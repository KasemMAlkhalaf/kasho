"""Attendance and wages (الدوام والرواتب).

Each employee is paid monthly, by the day or by the hour, at their own rate.
Staff check in and out on a restaurant device with their PIN. At the end of
the month the sheet adds bonuses and takes off deductions and advances;
paying someone freezes that month's numbers in a Payout."""
from decimal import Decimal

from django.conf import settings
from django.db import models

MONEY = dict(max_digits=14, decimal_places=2)
ZERO = Decimal('0')


class PayType(models.TextChoices):
    NONE = 'none', 'بدون راتب'
    MONTHLY = 'monthly', 'شهري'
    DAILY = 'daily', 'يومي'
    HOURLY = 'hourly', 'بالساعة'


class PayProfile(models.Model):
    membership = models.OneToOneField('restaurants.Membership', on_delete=models.CASCADE, related_name='pay')
    pay_type = models.CharField('طريقة الدفع', max_length=10, choices=PayType.choices, default=PayType.NONE)
    rate = models.DecimalField('الأجر (ل.س)', default=ZERO, help_text='بالشهر أو باليوم أو بالساعة', **MONEY)

    def __str__(self):
        return f'{self.membership} · {self.get_pay_type_display()} {self.rate}'


class Attendance(models.Model):
    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='attendance')
    membership = models.ForeignKey('restaurants.Membership', on_delete=models.CASCADE, related_name='attendance')
    branch = models.ForeignKey('restaurants.Branch', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    device = models.ForeignKey('restaurants.Device', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    check_in = models.DateTimeField('الحضور')
    check_out = models.DateTimeField('الانصراف', null=True, blank=True)
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name='+', help_text='Set when a manager fixed it by hand')

    class Meta:
        ordering = ['-check_in']
        indexes = [models.Index(fields=['restaurant', 'check_in'])]

    @property
    def hours(self):
        if not self.check_out:
            return None
        return Decimal((self.check_out - self.check_in).total_seconds() / 3600).quantize(Decimal('0.01'))


class Adjustment(models.Model):
    class Kind(models.TextChoices):
        ADVANCE = 'advance', 'سلفة'
        BONUS = 'bonus', 'مكافأة'
        DEDUCTION = 'deduction', 'خصم'

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='pay_adjustments')
    membership = models.ForeignKey('restaurants.Membership', on_delete=models.CASCADE, related_name='pay_adjustments')
    kind = models.CharField('النوع', max_length=10, choices=Kind.choices)
    amount = models.DecimalField('المبلغ', **MONEY)
    date = models.DateField('التاريخ')
    note = models.CharField('ملاحظة', max_length=255, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']


class Payout(models.Model):
    """A month's pay, handed over. The numbers are copied so later edits to
    attendance or the rate don't change what was paid."""

    restaurant = models.ForeignKey('restaurants.Restaurant', on_delete=models.CASCADE, related_name='payouts')
    membership = models.ForeignKey('restaurants.Membership', on_delete=models.CASCADE, related_name='payouts')
    month = models.DateField(help_text='First day of the month paid')
    pay_type = models.CharField(max_length=10, choices=PayType.choices)
    rate = models.DecimalField(**MONEY)
    days = models.PositiveIntegerField(default=0)
    hours = models.DecimalField(max_digits=8, decimal_places=2, default=ZERO)
    base = models.DecimalField(**MONEY)
    bonuses = models.DecimalField(default=ZERO, **MONEY)
    deductions = models.DecimalField(default=ZERO, **MONEY)
    advances = models.DecimalField(default=ZERO, **MONEY)
    net = models.DecimalField(**MONEY)
    paid_at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-month']
        constraints = [models.UniqueConstraint(fields=['membership', 'month'], name='one_payout_per_month')]
