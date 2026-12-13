from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.billing.access import check_can_work
from apps.restaurants.access import RestaurantScopedMixin

from . import services
from .models import Order, Shift, business_date
from .serializers import (
    CancelInput, KitchenInput, OrderInput, OrderSerializer, PayInput, ShiftCloseInput, ShiftOpenInput, ShiftSerializer,
)

ALL_ROLES = None


class BranchAware:
    """A device always works in its own branch; a phone sign-in names one."""

    def device(self):
        return self.request.auth.device if self.request.auth.is_staff_token else None

    def branch_for(self, branch_id):
        device = self.device()
        if device:
            return device.branch
        if not branch_id:
            raise ValidationError({'branch': 'حدد الفرع.'})
        branch = self.restaurant.branches.filter(pk=branch_id, is_active=True).first()
        if branch is None or not self.membership.can_use_branch(branch.id):
            raise ValidationError({'branch': 'الفرع غير موجود.'})
        return branch

    def visible_branch_id(self):
        device = self.device()
        return device.branch_id if device else self.request.query_params.get('branch')


class OrderViewSet(BranchAware, RestaurantScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                   viewsets.GenericViewSet):
    """GET ?status=open|paid|cancelled&date=YYYY-MM-DD (default: today)."""

    serializer_class = OrderSerializer
    write_roles = ALL_ROLES  # each action checks its own roles in services

    def get_queryset(self):
        qs = self.restaurant.orders.select_related('created_by', 'branch').prefetch_related('lines', 'payments')
        if self.action == 'list':
            p = self.request.query_params
            qs = qs.filter(business_date=p.get('date') or business_date())
            if p.get('status'):
                qs = qs.filter(status=p['status'])
        branch = self.visible_branch_id()
        return qs.filter(branch_id=branch) if branch else qs

    def create(self, request, *args, **kwargs):
        check_can_work(self.restaurant)
        s = OrderInput(data=request.data)
        s.is_valid(raise_exception=True)
        order, created = services.create_order(
            restaurant=self.restaurant, branch=self.branch_for(s.validated_data.get('branch')),
            membership=self.membership, device=self.device(), data=s.validated_data,
        )
        order.refresh_from_db()
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def pay(self, request, *args, **kwargs):
        s = PayInput(data=request.data)
        s.is_valid(raise_exception=True)
        order = services.pay_order(self.get_object(), s.validated_data['payments'], self.membership)
        return Response(OrderSerializer(order).data)

    @action(detail=False)
    def kitchen(self, request, *args, **kwargs):
        """The kitchen board: everything not yet handed over, oldest first,
        plus orders cancelled after the kitchen saw them (so they stop cooking)."""
        recent = business_date() - timedelta(days=1)  # orders after midnight belong to yesterday's working day
        qs = (self.get_queryset().filter(business_date__gte=recent)
              .exclude(kitchen_status=Order.Kitchen.DONE)
              .exclude(status=Order.Status.CANCELLED, kitchen_status=Order.Kitchen.NEW)
              .order_by('created_at'))
        return Response(OrderSerializer(qs[:200], many=True).data)

    @action(detail=True, methods=['post'], url_path='kitchen')
    def set_kitchen(self, request, *args, **kwargs):
        """Any member: the kitchen moves orders along, the cashier or waiter
        marks them handed over."""
        s = KitchenInput(data=request.data)
        s.is_valid(raise_exception=True)
        order = self.get_object()
        order.kitchen_status = s.validated_data['status']
        order.kitchen_updated_at = timezone.now()
        order.save(update_fields=['kitchen_status', 'kitchen_updated_at'])
        return Response(OrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, *args, **kwargs):
        s = CancelInput(data=request.data)
        s.is_valid(raise_exception=True)
        order = services.cancel_order(self.get_object(), self.membership, s.validated_data['reason'])
        return Response(OrderSerializer(order).data)


class ShiftViewSet(BranchAware, RestaurantScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                   viewsets.GenericViewSet):
    serializer_class = ShiftSerializer
    read_roles = services.PAY_ROLES
    write_roles = services.PAY_ROLES

    def get_queryset(self):
        qs = self.restaurant.shifts.select_related('branch', 'opened_by', 'closed_by')
        branch = self.visible_branch_id()
        return qs.filter(branch_id=branch) if branch else qs

    @action(detail=False)
    def current(self, request, *args, **kwargs):
        branch = self.branch_for(request.query_params.get('branch'))
        shift = branch.shifts.filter(closed_at__isnull=True).first()
        return Response(ShiftSerializer(shift).data if shift else None)

    @action(detail=False, methods=['post'])
    def open(self, request, *args, **kwargs):
        check_can_work(self.restaurant)
        s = ShiftOpenInput(data=request.data)
        s.is_valid(raise_exception=True)
        branch = self.branch_for(s.validated_data.get('branch'))
        try:
            with transaction.atomic():
                shift = Shift.objects.create(
                    restaurant=self.restaurant, branch=branch, opened_by=self.membership,
                    opening_syp=s.validated_data['opening_syp'], opening_usd=s.validated_data['opening_usd'],
                )
        except IntegrityError:
            raise ValidationError('في وردية مفتوحة بهذا الفرع، سكّرها أولاً.')
        return Response(ShiftSerializer(shift).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def close(self, request, *args, **kwargs):
        s = ShiftCloseInput(data=request.data)
        s.is_valid(raise_exception=True)
        shift = self.get_object()
        if shift.closed_at:
            raise ValidationError('الوردية مسكّرة مسبقاً.')
        shift.counted_syp = s.validated_data['counted_syp']
        shift.counted_usd = s.validated_data['counted_usd']
        shift.note = s.validated_data['note']
        shift.closed_at = timezone.now()
        shift.closed_by = self.membership
        shift.save()
        return Response(ShiftSerializer(shift).data)

