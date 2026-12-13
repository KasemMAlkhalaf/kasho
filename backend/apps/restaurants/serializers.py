import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from apps.accounts.phone import normalize_phone

from .models import MANAGER_ROLES, Branch, Device, Membership, Restaurant, Role, pin_digest

User = get_user_model()


class RestaurantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Restaurant
        fields = ['id', 'name', 'phone', 'address', 'currency', 'usd_rate', 'is_active', 'created_at']
        read_only_fields = ['id', 'is_active', 'created_at', 'currency']


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ['id', 'name', 'address', 'phone', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']

    def validate(self, attrs):
        restaurant = self.context.get('restaurant')
        reopening = self.instance is not None and not self.instance.is_active and attrs.get('is_active')
        if restaurant is not None and (self.instance is None or reopening):
            _check_limit(restaurant, 'branch')
        return attrs


def _check_limit(restaurant, what):
    """The restaurant's plan caps active branches and devices."""
    from apps.billing.models import subscription_of
    msg = subscription_of(restaurant).limit_message(what)
    if msg:
        raise serializers.ValidationError(msg)


class MembershipSerializer(serializers.ModelSerializer):
    """Staff in a restaurant. The PIN is write-only and never returned.
    Owners and managers sign in with a phone and password, so creating one
    needs `phone` (and `password` if that phone has no account yet)."""

    pin = serializers.CharField(write_only=True, required=False, allow_blank=True)
    phone = serializers.CharField(write_only=True, required=False)
    password = serializers.CharField(write_only=True, required=False, style={'input_type': 'password'})
    branches = serializers.PrimaryKeyRelatedField(many=True, required=False, queryset=Branch.objects.none())
    has_pin = serializers.SerializerMethodField()
    user_phone = serializers.CharField(source='user.phone', read_only=True, default=None)

    class Meta:
        model = Membership
        fields = [
            'id', 'display_name', 'role', 'branches', 'is_active', 'has_pin', 'user_phone',
            'pin', 'phone', 'password', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        restaurant = self.context.get('restaurant')
        if restaurant is not None:
            self.fields['branches'].child_relation.queryset = restaurant.branches.all()

    def get_has_pin(self, obj):
        return bool(obj.pin_hash)

    def validate_pin(self, value):
        if value and not re.fullmatch(r'\d{4,6}', value):
            raise serializers.ValidationError('الرمز السري من 4 إلى 6 أرقام.')
        return value

    def validate(self, attrs):
        actor = self.context['membership']
        role = attrs.get('role', getattr(self.instance, 'role', None))
        # Only an owner may create, promote to or edit an owner or a manager.
        touches_managers = role in MANAGER_ROLES or (self.instance and self.instance.role in MANAGER_ROLES)
        if touches_managers and actor.role != Role.OWNER:
            raise serializers.ValidationError('فقط المالك يستطيع إدارة المالكين والمدراء.')

        restaurant = self.context['restaurant']
        pin = attrs.get('pin')
        if pin:
            clash = Membership.objects.filter(restaurant=restaurant, pin_hash=pin_digest(restaurant.id, pin))
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError({'pin': 'هذا الرمز مستخدم لموظف آخر، اختر رمزاً غيره.'})

        if self.instance is None:
            if role in MANAGER_ROLES:
                if not attrs.get('phone'):
                    raise serializers.ValidationError({'phone': 'المالك والمدير يحتاجان رقم هاتف لتسجيل الدخول.'})
            elif not pin:
                raise serializers.ValidationError({'pin': 'الموظف يحتاج رمزاً سرياً للدخول من الجهاز.'})

        if 'phone' in attrs:
            try:
                attrs['phone'] = normalize_phone(attrs['phone'])
            except DjangoValidationError as e:
                raise serializers.ValidationError({'phone': e.messages})

        # Never leave a restaurant without an active owner.
        if self.instance and self.instance.role == Role.OWNER:
            demoted = role != Role.OWNER or attrs.get('is_active') is False
            if demoted and not restaurant.memberships.filter(role=Role.OWNER, is_active=True).exclude(
                pk=self.instance.pk
            ).exists():
                raise serializers.ValidationError('لا يمكن إزالة آخر مالك للمطعم.')
        return attrs

    @transaction.atomic
    def create(self, validated):
        restaurant = self.context['restaurant']
        pin = validated.pop('pin', '')
        phone = validated.pop('phone', None)
        password = validated.pop('password', None)
        branches = validated.pop('branches', [])
        user = None
        if phone:
            user = User.objects.filter(phone=phone).first()
            if user is None:
                if not password:
                    raise serializers.ValidationError({'password': 'أدخل كلمة مرور لحساب الهاتف الجديد.'})
                try:
                    validate_password(password)
                except DjangoValidationError as e:
                    raise serializers.ValidationError({'password': e.messages})
                user = User.objects.create_user(phone, password, name=validated['display_name'])
            if Membership.objects.filter(restaurant=restaurant, user=user).exists():
                raise serializers.ValidationError({'phone': 'صاحب هذا الرقم موظف في المطعم مسبقاً.'})
        m = Membership(restaurant=restaurant, user=user, **validated)
        m.set_pin(pin)
        m.save()
        m.branches.set(branches)
        return m

    @transaction.atomic
    def update(self, instance, validated):
        pin = validated.pop('pin', None)
        validated.pop('phone', None)
        validated.pop('password', None)
        branches = validated.pop('branches', None)
        for k, v in validated.items():
            setattr(instance, k, v)
        if pin is not None:
            instance.set_pin(pin)
        instance.save()
        if branches is not None:
            instance.branches.set(branches)
        if pin is not None or validated.get('is_active') is False:
            instance.tokens.all().delete()  # sign the person out of every device
        return instance


class DeviceSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.none())

    class Meta:
        model = Device
        fields = ['id', 'name', 'branch', 'is_active', 'created_at', 'last_seen_at']
        read_only_fields = ['id', 'created_at', 'last_seen_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        restaurant = self.context.get('restaurant')
        if restaurant is not None:
            self.fields['branch'].queryset = restaurant.branches.filter(is_active=True)

    def validate(self, attrs):
        restaurant = self.context.get('restaurant')
        if restaurant is not None and self.instance is None:
            _check_limit(restaurant, 'device')
        return attrs
