from decimal import Decimal

from rest_framework import serializers

from .models import Currency, Order, OrderLine, Payment, Shift

AMOUNT = dict(max_digits=14, decimal_places=2, min_value=Decimal('0'))


class LineInput(serializers.Serializer):
    item = serializers.IntegerField()
    size = serializers.IntegerField(required=False, allow_null=True)
    modifiers = serializers.ListField(child=serializers.IntegerField(), required=False)
    qty = serializers.IntegerField(min_value=1, max_value=999, default=1)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class PaymentInput(serializers.Serializer):
    # Teryaq Bank payments only come from the bank itself (apps.online), never typed in
    method = serializers.ChoiceField([Payment.Method.CASH, Payment.Method.CARD], default=Payment.Method.CASH)
    currency = serializers.ChoiceField(Currency.choices, default=Currency.SYP)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))


class OrderInput(serializers.Serializer):
    client_uuid = serializers.UUIDField()
    branch = serializers.IntegerField(required=False, help_text='Only for phone sign-ins; a device uses its own branch')
    type = serializers.ChoiceField(Order.Type.choices, default=Order.Type.TAKEAWAY)
    table = serializers.CharField(max_length=20, required=False, allow_blank=True)
    table_id = serializers.IntegerField(required=False, allow_null=True, help_text='A table on the floor plan')
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)
    discount = serializers.DecimalField(required=False, **AMOUNT)
    lines = LineInput(many=True)
    payments = PaymentInput(many=True, required=False)


class PayInput(serializers.Serializer):
    payments = PaymentInput(many=True, allow_empty=False)


class KitchenInput(serializers.Serializer):
    status = serializers.ChoiceField(Order.Kitchen.choices)


class CancelInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')


class OrderLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = ['id', 'item', 'name', 'size_name', 'modifiers', 'unit_price', 'qty', 'line_total', 'note']


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ['id', 'method', 'currency', 'amount', 'rate', 'amount_syp', 'reference', 'created_at']


class OrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    created_by_name = serializers.CharField(source='taken_by', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'client_uuid', 'number', 'device_ref', 'business_date', 'branch', 'branch_name', 'type', 'table',
            'table_ref', 'note', 'source', 'customer_name', 'customer_phone', 'address',
            'status', 'subtotal', 'discount', 'delivery_fee', 'total', 'change_due', 'created_by_name', 'created_at', 'paid_at',
            'cancelled_at', 'cancel_reason', 'kitchen_status', 'kitchen_updated_at', 'lines', 'payments',
        ]


class ShiftOpenInput(serializers.Serializer):
    branch = serializers.IntegerField(required=False)
    opening_syp = serializers.DecimalField(default=Decimal('0'), **AMOUNT)
    opening_usd = serializers.DecimalField(default=Decimal('0'), **AMOUNT)


class ShiftCloseInput(serializers.Serializer):
    counted_syp = serializers.DecimalField(**AMOUNT)
    counted_usd = serializers.DecimalField(default=Decimal('0'), **AMOUNT)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')


class ShiftSerializer(serializers.ModelSerializer):
    opened_by_name = serializers.CharField(source='opened_by.display_name', read_only=True)
    closed_by_name = serializers.CharField(source='closed_by.display_name', read_only=True, default=None)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    totals = serializers.SerializerMethodField()

    class Meta:
        model = Shift
        fields = [
            'id', 'branch', 'branch_name', 'opened_by_name', 'opened_at', 'opening_syp', 'opening_usd',
            'closed_by_name', 'closed_at', 'counted_syp', 'counted_usd', 'note', 'totals',
        ]

    def get_totals(self, shift):
        t = shift.totals()
        if shift.closed_at:
            t['diff_syp'] = shift.counted_syp - t['expected_syp']
            t['diff_usd'] = shift.counted_usd - t['expected_usd']
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in t.items()}
