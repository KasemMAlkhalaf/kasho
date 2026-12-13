import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

from .phone import normalize_phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password=None, **extra):
        user = self.model(phone=normalize_phone(phone), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self.create_user(phone, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """A person who signs in with a phone number and password: restaurant
    owners and managers, and Kasho's own team (is_staff)."""

    phone = models.CharField('الهاتف', max_length=20, unique=True)
    name = models.CharField('الاسم', max_length=120)
    is_active = models.BooleanField('فعّال', default=True)
    is_staff = models.BooleanField('فريق كاشو', default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = ['name']

    class Meta:
        verbose_name = 'مستخدم'
        verbose_name_plural = 'المستخدمون'

    def __str__(self):
        return f'{self.name} ({self.phone})'


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class ApiToken(models.Model):
    """A bearer token. A *user* token comes from phone + password; a *staff*
    token comes from a PIN on a registered device and is bound to that one
    membership and device. Only a hash of the secret is stored."""

    key_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name='tokens')
    membership = models.ForeignKey(
        'restaurants.Membership', null=True, blank=True, on_delete=models.CASCADE, related_name='tokens'
    )
    device = models.ForeignKey(
        'restaurants.Device', null=True, blank=True, on_delete=models.CASCADE, related_name='tokens'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(user__isnull=False) | models.Q(membership__isnull=False),
                name='token_has_owner',
            )
        ]

    @classmethod
    def issue(cls, *, user=None, membership=None, device=None, days=30):
        secret = secrets.token_urlsafe(32)
        token = cls.objects.create(
            key_hash=hash_secret(secret),
            user=user,
            membership=membership,
            device=device,
            expires_at=timezone.now() + timedelta(days=days),
        )
        return token, secret

    @classmethod
    def find(cls, secret: str):
        return (
            cls.objects.select_related('user', 'membership__restaurant', 'device')
            .filter(key_hash=hash_secret(secret), expires_at__gt=timezone.now())
            .first()
        )

    @property
    def is_staff_token(self):
        return self.membership_id is not None
