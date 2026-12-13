"""Floor plan API (/api/restaurants/<id>/…). A device works in its own
branch; a phone sign-in passes ?branch= (or "branch" in the body).

    GET    floors                 the plan: floors with their tables
    POST   floors                 {name}               managers
    PATCH  floors/<id>            {name, sort_order}   managers
    DELETE floors/<id>                                 managers, only with no busy table
    PUT    floors/<id>/layout     {tables: [...]}      managers: the whole floor at once
    GET    tables/status          busy tables right now
    GET    tables/<id>            the table and its open orders
    POST   tables/<id>/pay        {payments}           pays every open order at the table
    POST   tables/<id>/move       {to}                 moves its open orders to another table
"""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.orders.models import Order
from apps.orders.serializers import OrderSerializer, PayInput
from apps.orders.views import BranchAware
from apps.restaurants.access import RestaurantScopedMixin
from apps.restaurants.models import MANAGER_ROLES

from . import services
from .models import PLAN_H, PLAN_W, Floor, Table


class TableSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    x = serializers.IntegerField(min_value=0, max_value=PLAN_W)
    y = serializers.IntegerField(min_value=0, max_value=PLAN_H)
    w = serializers.IntegerField(min_value=10, max_value=PLAN_W)
    h = serializers.IntegerField(min_value=10, max_value=PLAN_H)
    seats = serializers.IntegerField(min_value=0, max_value=50, default=4)

    class Meta:
        model = Table
        fields = ['id', 'kind', 'name', 'seats', 'shape', 'x', 'y', 'w', 'h']


class FloorSerializer(serializers.ModelSerializer):
    tables = TableSerializer(many=True, read_only=True)

    class Meta:
        model = Floor
        fields = ['id', 'branch', 'name', 'sort_order', 'tables']
        read_only_fields = ['id', 'branch']


class Base(BranchAware, RestaurantScopedMixin, APIView):
    write_roles = None  # each method checks

    def branch(self):
        b = self.request.query_params.get('branch') or (self.request.data.get('branch') if isinstance(
            self.request.data, dict) else None)
        return self.branch_for(b)

    def managers_only(self):
        if self.membership.role not in MANAGER_ROLES:
            raise PermissionDenied('بس المالك أو المدير بيعدّل شكل الصالة.')

    def floor(self, pk):
        return get_object_or_404(Floor, pk=pk, branch=self.branch())

    def table(self, pk):
        return get_object_or_404(Table.objects.select_related('floor__branch__restaurant'), pk=pk,
                                 floor__branch=self.branch(), kind=Table.Kind.TABLE)


class FloorsView(Base):
    def get(self, request, restaurant_pk):
        floors = self.branch().floors.prefetch_related('tables')
        return Response({'width': PLAN_W, 'height': PLAN_H, 'floors': FloorSerializer(floors, many=True).data})

    def post(self, request, restaurant_pk):
        self.managers_only()
        s = FloorSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        branch = self.branch()
        last = branch.floors.order_by('-sort_order').first()
        floor = s.save(branch=branch, sort_order=(last.sort_order + 1) if last else 0)
        return Response(FloorSerializer(floor).data, status=status.HTTP_201_CREATED)


class FloorView(Base):
    def patch(self, request, restaurant_pk, pk):
        self.managers_only()
        s = FloorSerializer(self.floor(pk), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        return Response(FloorSerializer(s.save()).data)

    def delete(self, request, restaurant_pk, pk):
        self.managers_only()
        floor = self.floor(pk)
        if Order.objects.filter(table_ref__floor=floor, status=Order.Status.OPEN).exists():
            raise ValidationError('في طاولات مشغولة بهالطابق. ادفعها أو انقلها أول.')
        floor.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LayoutView(Base):
    """Replaces the floor's tables with the list sent: ids kept are updated,
    new ones (no id) are added, missing ones are removed, unless busy."""

    def put(self, request, restaurant_pk, pk):
        self.managers_only()
        floor = self.floor(pk)
        s = TableSerializer(data=request.data.get('tables', []), many=True)
        s.is_valid(raise_exception=True)
        rows = s.validated_data
        names = [r['name'].strip() for r in rows if r.get('kind', 'table') == Table.Kind.TABLE]
        if any(not n for n in names):
            raise ValidationError('كل طاولة لازم يكون إلها اسم أو رقم.')
        others = set(Table.objects.filter(floor__branch=floor.branch, kind=Table.Kind.TABLE)
                     .exclude(floor=floor).values_list('name', flat=True))
        dup = {n for n in names if names.count(n) > 1 or n in others}
        if dup:
            raise ValidationError(f'اسم الطاولة مكرر بالفرع: {"، ".join(sorted(dup))}')
        existing = {t.id: t for t in floor.tables.all()}
        keep = {r['id'] for r in rows if r.get('id') in existing}
        gone = [t for i, t in existing.items() if i not in keep]
        busy = Order.objects.filter(table_ref__in=gone, status=Order.Status.OPEN).values_list('table', flat=True)
        if busy:
            raise ValidationError(f'ما فيك تشيل طاولة مشغولة: {"، ".join(sorted(set(busy)))}')
        with transaction.atomic():
            Table.objects.filter(pk__in=[t.id for t in gone]).delete()
            for r in rows:
                r = dict(r)
                r['name'] = r.get('name', '').strip()
                t = existing.get(r.pop('id', None)) or Table(floor=floor)
                for k, v in r.items():
                    setattr(t, k, v)
                t.save()
                if t.is_table:  # open orders keep showing the table's current name
                    t.orders.filter(status=Order.Status.OPEN).exclude(table=t.name).update(table=t.name)
        return Response(FloorSerializer(Floor.objects.prefetch_related('tables').get(pk=floor.pk)).data)


class TableStatusView(Base):
    def get(self, request, restaurant_pk):
        return Response(list(services.status_for_branch(self.branch()).values()))


class TableView(Base):
    def get(self, request, restaurant_pk, pk):
        t = self.table(pk)
        orders = services.open_orders(t).select_related('created_by', 'branch').prefetch_related('lines', 'payments')
        return Response({'table': TableSerializer(t).data, 'floor': t.floor.name,
                         'orders': OrderSerializer(orders, many=True).data})


class TablePayView(Base):
    def post(self, request, restaurant_pk, pk):
        s = PayInput(data=request.data)
        s.is_valid(raise_exception=True)
        orders = services.pay_table(self.table(pk), s.validated_data['payments'], self.membership)
        fresh = Order.objects.filter(pk__in=[o.pk for o in orders]).select_related(
            'created_by', 'branch').prefetch_related('lines', 'payments').order_by('created_at', 'id')
        return Response(OrderSerializer(fresh, many=True).data)


class MoveInput(serializers.Serializer):
    to = serializers.IntegerField()


class TableMoveView(Base):
    def post(self, request, restaurant_pk, pk):
        s = MoveInput(data=request.data)
        s.is_valid(raise_exception=True)
        t = self.table(pk)
        to = Table.objects.filter(pk=s.validated_data['to'], floor__branch=t.floor.branch).first()
        if to is None:
            raise ValidationError('الطاولة غير موجودة بهالفرع.')
        n = services.move_table(t, to, self.membership)
        return Response({'moved': n, 'to': TableSerializer(to).data})
