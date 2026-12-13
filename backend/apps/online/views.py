"""Customer and Teryaq Bank endpoints.

Public (no sign-in, for the customer's phone):
    GET  /api/public/r/<slug>                     restaurant, what's on, menu
    POST /api/public/r/<slug>/orders              {kind: pickup|delivery, lines, name, phone, address, note, pay}
    GET  /api/public/t/<qr>                       the same for a table (from its QR), plus its bill
    POST /api/public/t/<qr>/orders                {lines, name?, note, pay}
    POST /api/public/t/<qr>/bill/pay              pay the table's whole bill with Teryaq Bank
    GET  /api/public/t/<qr>/bill/pay/<intent>     that payment's state
    GET  /api/public/orders/<token>               follow an order
    POST /api/public/orders/<token>/pay           new Teryaq payment request after one expired
    GET  /api/public/qr.svg?d=…                   a QR picture (teryaqpay:// links and this site only)

Staff (/api/restaurants/<id>/…):
    GET  customer-orders?status=pending|all       the branch's customer orders
    POST customer-orders/<id>/accept | reject     {reason}
    POST orders/<id>/teryaq                       a payment request for the order (show its QR)
    POST tables/<id>/teryaq                       … for the table's whole bill
    GET  teryaq/<intent>                          its state (asks the bank if needed)
    POST teryaq/<intent>/cancel

Bank:
    POST /api/online/teryaq/webhook/<restaurant id>   signed `Teryaq-Signature`
"""
import io
import json
from datetime import timedelta

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.floors.models import Table
from apps.menu.views import menu_payload
from apps.orders.models import Order
from apps.orders.serializers import LineInput, OrderSerializer
from apps.orders.views import BranchAware
from apps.restaurants.access import RestaurantScopedMixin
from apps.restaurants.models import Role

from . import bank, services
from .models import BankPayment, CustomerOrder, OnlineSettings, settings_for


class Public(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'public'


def _settings(slug):
    s = OnlineSettings.objects.select_related('restaurant').filter(slug=slug, restaurant__is_active=True).first()
    if s is None:
        raise NotFound('المطعم غير موجود.')
    return s


def _table(qr):
    t = Table.objects.select_related('floor__branch__restaurant').filter(
        qr_token=qr, kind=Table.Kind.TABLE, floor__branch__is_active=True,
        floor__branch__restaurant__is_active=True).first()
    if t is None:
        raise NotFound('رمز الطاولة غير صالح. اطلب من الجرسون.')
    return t


def _info(s, table=None):
    r = s.restaurant
    teryaq = s.teryaq_ready
    if table:
        on = s.qr_enabled
        ways = ['table'] if on else []
    else:
        on = s.app_enabled
        ways = [k for k, ok in [('pickup', s.pickup_enabled), ('delivery', s.delivery_enabled)] if ok] if on else []
    return {
        'name': r.name, 'phone': r.phone, 'address': r.address, 'slug': s.slug, 'message': s.message,
        'ordering': on and bool(ways), 'ways': ways,
        'pay': [p for p, ok in [('teryaq', teryaq), ('restaurant', s.pay_at_restaurant)] if ok],
        'delivery_fee': str(s.delivery_fee), 'min_order': str(s.min_order),
        'approval': s.qr_approval if table else True, 'bill': bool(table and s.qr_bill),
    }


class RestaurantPage(Public):
    def get(self, request, slug):
        s = _settings(slug)
        return Response({'restaurant': _info(s), 'menu': menu_payload(s.restaurant, request)})


class TablePage(Public):
    def get(self, request, qr):
        t = _table(qr)
        r = t.floor.branch.restaurant
        s = settings_for(r)
        out = {'restaurant': _info(s, t), 'table': {'name': t.name, 'floor': t.floor.name},
               'menu': menu_payload(r, request)}
        if s.qr_bill:
            out['bill'] = services.table_bill(t)
        return Response(out)


class PlaceInput(serializers.Serializer):
    kind = serializers.ChoiceField(['pickup', 'delivery'], required=False)
    lines = LineInput(many=True, allow_empty=False, max_length=60)
    name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)
    pay = serializers.ChoiceField(CustomerOrder.Pay.values)


class PlaceOrder(Public):
    throttle_scope = 'public_order'

    def post(self, request, slug=None, qr=None):
        table = _table(qr) if qr else None
        restaurant = table.floor.branch.restaurant if table else _settings(slug).restaurant
        s = PlaceInput(data=request.data)
        s.is_valid(raise_exception=True)
        data = {**s.validated_data, 'lines': [dict(l) for l in s.validated_data['lines']]}
        co = services.place(restaurant, data, table)
        return Response(services.track(co), status=201)


class TrackOrder(Public):
    def get(self, request, token):
        co = get_object_or_404(CustomerOrder.objects.select_related('restaurant', 'table', 'order'), token=token)
        return Response(services.track(co))


class RetryPay(Public):
    throttle_scope = 'public_order'

    def post(self, request, token):
        co = get_object_or_404(CustomerOrder, token=token)
        if co.pay != CustomerOrder.Pay.TERYAQ or co.status not in (
                CustomerOrder.Status.AWAITING_PAYMENT, CustomerOrder.Status.EXPIRED):
            raise ValidationError({'detail': 'الطلب ما بدو دفع.'})
        for bp in co.bank_payments.filter(status=BankPayment.Status.PENDING):
            services.cancel_bank_payment(bp)
        co.refresh_from_db()
        if co.status == CustomerOrder.Status.ACCEPTED:  # the old one was paid after all
            return Response(services.track(co))
        try:
            services.start_for_customer_order(co)
        except bank.BankError as e:
            raise ValidationError({'detail': str(e)})
        co.status = CustomerOrder.Status.AWAITING_PAYMENT
        co.save(update_fields=['status'])
        return Response(services.track(co))


class TableBillPay(Public):
    throttle_scope = 'public_order'

    def post(self, request, qr):
        from apps.floors.services import open_orders
        t = _table(qr)
        r = t.floor.branch.restaurant
        s = settings_for(r)
        if not (s.qr_enabled and s.qr_bill and s.teryaq_ready):
            raise ValidationError({'detail': 'الدفع من الموبايل مو متاح بهالمطعم. ادفع عند الكاشير.'})
        try:
            bp = services.start_for_orders(r, open_orders(t), table=t)
        except bank.BankError as e:
            raise ValidationError({'detail': str(e)})
        return Response(bp.as_json(), status=201)


class TableBillPayState(Public):
    def get(self, request, qr, intent):
        t = _table(qr)
        bp = get_object_or_404(BankPayment, intent_id=intent, table=t)
        bp = services.refresh(bp)
        return Response({**bp.as_json(), 'bill': services.table_bill(t)})


def qr_svg(request):
    d = request.GET.get('d', '')
    own = settings.KASHO_PUBLIC_URL and d.startswith(settings.KASHO_PUBLIC_URL)
    if not d or len(d) > 300 or not (d.startswith('teryaqpay://') or own or d.startswith(request.build_absolute_uri('/'))):
        raise Http404
    buf = io.BytesIO()
    if request.GET.get('fmt') == 'png':  # the cashier app shows it without an SVG library
        qrcode.make(d, box_size=10, border=2).save(buf, format='PNG')
        resp = HttpResponse(buf.getvalue(), content_type='image/png')
    else:
        qrcode.make(d, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2).save(buf)
        resp = HttpResponse(buf.getvalue(), content_type='image/svg+xml')
    resp['Cache-Control'] = 'public, max-age=3600'
    return resp


# ---------- staff ----------

def co_json(co):
    return {
        'id': co.id, 'kind': co.kind, 'kind_label': co.get_kind_display(), 'status': co.status,
        'status_label': co.get_status_display(), 'table': co.table.name if co.table else '',
        'table_id': co.table_id, 'name': co.name, 'phone': co.phone, 'address': co.address, 'note': co.note,
        'lines': co.summary, 'subtotal': str(co.subtotal), 'delivery_fee': str(co.delivery_fee),
        'total': str(co.total), 'pay': co.pay, 'pay_label': co.get_pay_display(),
        'created_at': co.created_at, 'order': co.order_id, 'number': co.order.number if co.order else None,
    }


class StaffBase(BranchAware, RestaurantScopedMixin, APIView):
    write_roles = {Role.OWNER, Role.MANAGER, Role.CASHIER, Role.WAITER}

    def scoped(self):
        qs = CustomerOrder.objects.filter(restaurant=self.restaurant).select_related('table', 'order')
        b = self.visible_branch_id()
        return qs.filter(branch_id=b) if b else qs


class CustomerOrders(StaffBase):
    def get(self, request, restaurant_pk):
        qs = self.scoped()
        if request.query_params.get('status', 'pending') == 'pending':
            qs = qs.filter(status=CustomerOrder.Status.PENDING).order_by('created_at')
        else:
            qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=1))
        return Response([co_json(c) for c in qs[:100]])


class DecideInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')


class CustomerOrderDecide(StaffBase):
    def post(self, request, restaurant_pk, pk, action):
        co = get_object_or_404(self.scoped(), pk=pk)
        if action == 'accept':
            co = services.accept(co, self.membership, self.device())
        else:
            s = DecideInput(data=request.data)
            s.is_valid(raise_exception=True)
            co = services.reject(co, self.membership, s.validated_data['reason'])
        co.refresh_from_db()
        out = co_json(co)
        if co.order:
            o = Order.objects.select_related('created_by', 'branch').prefetch_related('lines', 'payments').get(pk=co.order_id)
            out['order_data'] = OrderSerializer(o).data
        return Response(out)


class TeryaqStart(StaffBase):
    write_roles = {Role.OWNER, Role.MANAGER, Role.CASHIER}

    def post(self, request, restaurant_pk, pk, what):
        b = self.visible_branch_id()
        try:
            if what == 'orders':
                qs = self.restaurant.orders.filter(pk=pk)
                if b:
                    qs = qs.filter(branch_id=b)
                o = get_object_or_404(qs)
                bp = services.start_for_orders(self.restaurant, [o], self.membership)
            else:
                from apps.floors.services import open_orders
                qs = Table.objects.filter(pk=pk, floor__branch__restaurant=self.restaurant)
                if b:
                    qs = qs.filter(floor__branch_id=b)
                t = get_object_or_404(qs)
                bp = services.start_for_orders(self.restaurant, open_orders(t), self.membership, table=t)
        except bank.BankError as e:
            raise ValidationError({'detail': str(e)})
        return Response(bp.as_json(), status=201)


class TeryaqState(StaffBase):
    def get(self, request, restaurant_pk, intent):
        bp = get_object_or_404(BankPayment, restaurant=self.restaurant, intent_id=intent)
        return Response(self._out(services.refresh(bp)))

    def post(self, request, restaurant_pk, intent):  # cancel
        bp = get_object_or_404(BankPayment, restaurant=self.restaurant, intent_id=intent)
        return Response(self._out(services.cancel_bank_payment(bp)))

    def _out(self, bp):
        orders = Order.objects.filter(bank_payments=bp).select_related('created_by', 'branch').prefetch_related(
            'lines', 'payments').order_by('created_at', 'id')
        return {**bp.as_json(), 'orders': OrderSerializer(orders, many=True).data}


# ---------- the bank ----------

class Webhook(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, restaurant_id):
        s = OnlineSettings.objects.filter(restaurant_id=restaurant_id).first()
        body = request.body
        if s is None or not bank.verify_signature(request.headers.get('Teryaq-Signature'), body,
                                                  s.teryaq_webhook_secret):
            return Response({'error': 'bad signature'}, status=400)
        try:
            event = json.loads(body)
        except ValueError:
            return Response({'error': 'bad body'}, status=400)
        data = event.get('data') or {}
        kind = {'payment.succeeded': 'succeeded', 'payment.expired': 'expired',
                'payment.cancelled': 'cancelled'}.get(event.get('type'))
        if kind and data.get('id') and BankPayment.objects.filter(
                restaurant_id=restaurant_id, intent_id=data['id']).exists():
            services.apply(data['id'], kind, data.get('amount_minor'))
        return Response({'received': True})
