import hashlib
import hmac
import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models

from apps.accounts.models import hash_secret


class Restaurant(models.Model):
    """One customer of Kasho (a tenant). Everything else belongs to one."""

    name = models.CharField('اسم المطعم', max_length=120)
    phone = models.CharField('الهاتف', max_length=20, blank=True)
    address = models.CharField('العنوان', max_length=255, blank=True)
    currency = models.CharField('العملة الأساسية', max_length=3, default='SYP')
    usd_rate = models.DecimalField(
        'سعر الدولار', max_digits=12, decimal_places=2, default=Decimal('0'),
        help_text='كم ليرة يساوي الدولار، يحدده المدير. صفر = لا يقبل الدولار.',
    )
    is_active = models.BooleanField('فعّال', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'مطعم'
        verbose_name_plural = 'المطاعم'

    def __str__(self):
        return self.name


class Branch(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='branches')
    name = models.CharField('اسم الفرع', max_length=120)
    address = models.CharField('العنوان', max_length=255, blank=True)
    phone = models.CharField('الهاتف', max_length=20, blank=True)
    is_active = models.BooleanField('فعّال', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'فرع'
        verbose_name_plural = 'الفروع'
        ordering = ['id']

    def __str__(self):
        return f'{self.restaurant} · {self.name}'


class Role(models.TextChoices):
    OWNER = 'owner', 'مالك'
    MANAGER = 'manager', 'مدير'
    CASHIER = 'cashier', 'كاشير'
    WAITER = 'waiter', 'كرسون'
    KITCHEN = 'kitchen', 'مطبخ'


MANAGER_ROLES = {Role.OWNER, Role.MANAGER}


def pin_digest(restaurant_id: int, pin: str) -> str:
    """Keyed hash of a staff PIN, unique within a restaurant so a PIN alone
    finds its owner on the device. Brute force is limited by throttling."""
    msg = f'{restaurant_id}:{pin}'.encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


class Membership(models.Model):
    """A person's role in a restaurant. Owners and managers have a User
    account (phone + password); cashiers, waiters and kitchen staff may only
    have a name and a PIN for the restaurant's devices."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='memberships'
    )
    display_name = models.CharField('الاسم', max_length=120)
    role = models.CharField('الدور', max_length=20, choices=Role.choices)
    branches = models.ManyToManyField(
        Branch, blank=True, related_name='staff', help_text='فارغ = كل الفروع'
    )
    pin_hash = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField('فعّال', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'موظف'
        verbose_name_plural = 'الموظفون'
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['restaurant', 'user'], condition=models.Q(user__isnull=False), name='one_membership_per_user'
            ),
            models.UniqueConstraint(
                fields=['restaurant', 'pin_hash'], condition=~models.Q(pin_hash=''), name='unique_pin_per_restaurant'
            ),
        ]

    def __str__(self):
        return f'{self.display_name} · {self.get_role_display()}'

    @property
    def is_manager(self):
        return self.role in MANAGER_ROLES

    def set_pin(self, pin: str):
        self.pin_hash = pin_digest(self.restaurant_id, pin) if pin else ''

    def can_use_branch(self, branch_id) -> bool:
        if self.is_manager:
            return True
        ids = [b.id for b in self.branches.all()]
        return not ids or branch_id in ids


class Device(models.Model):
    """A cashier, waiter or kitchen device registered by a manager. Staff can
    only sign in with their PIN on a registered, active device."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='devices')
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='devices')
    name = models.CharField('اسم الجهاز', max_length=80)
    key_hash = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField('فعّال', default=True)
    created_by = models.ForeignKey(Membership, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'جهاز'
        verbose_name_plural = 'الأجهزة'
        ordering = ['id']

    def __str__(self):
        return f'{self.name} · {self.branch.name}'

    @classmethod
    def register(cls, *, branch, name, created_by=None):
        secret = 'kd_' + secrets.token_urlsafe(32)
        device = cls.objects.create(
            restaurant=branch.restaurant, branch=branch, name=name,
            key_hash=hash_secret(secret), created_by=created_by,
        )
        return device, secret

    @classmethod
    def find(cls, secret: str):
        if not secret:
            return None
        return cls.objects.select_related('restaurant', 'branch').filter(key_hash=hash_secret(secret)).first()
