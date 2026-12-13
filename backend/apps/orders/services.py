"""Order rules. Prices always come from the menu on the server, never from
the device, and every change happens inside one transaction."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.restaurants.models import MANAGER_ROLES, Role

from .models import ZERO, Currency, Order, OrderLine, Payment, Shift, business_date

ORDER_ROLES = {Role.OWNER, Role.MANAGER, Role.CASHIER, Role.WAITER}
PAY_ROLES = {Role.OWNER, Role.MANAGER, Role.CASHIER}


def require_role(membership, roles):
    if membership.role not in roles:
        raise PermissionDenied('ليس لديك صلاحية لهذا الإجراء.')


def price_lines(restaurant, lines, lenient=False):
    """Turns [{item, size, modifiers, qty, note}] into unsaved OrderLines.
    `lenient` is for orders already sold on an offline device: an item or
    add-on hidden since then is still accepted, at today's menu price."""
    if not lines:
        raise ValidationError({'lines': 'الطلب فارغ.'})
    items = {
        i.id: i for i in restaurant.items.filter(id__in=[l['item'] for l in lines])
        .prefetch_related('sizes', 'modifier_groups__modifiers')
    }
    out = []
    for n, l in enumerate(lines, 1):
        item = items.get(l['item'])
        if item is None or (not item.is_active and not lenient):
            raise ValidationError({'lines': f'السطر {n}: الصنف غير موجود.'})
        if not item.is_available and not lenient:
            raise ValidationError({'lines': f'«{item.name}» غير متوفر الآن.'})

        sizes = {s.id: s for s in item.sizes.all()}
        size = None
        if sizes:
            size = sizes.get(l.get('size'))
            if size is None:
                raise ValidationError({'lines': f'«{item.name}»: اختر الحجم.'})
        elif l.get('size'):
            raise ValidationError({'lines': f'«{item.name}» ليس له أحجام.'})

        chosen = list(dict.fromkeys(l.get('modifiers') or []))
        mods = []
        for group in item.modifier_groups.all():
            options = {m.id: m for m in group.modifiers.all() if m.is_active or lenient}
            picked = [options[i] for i in chosen if i in options]
            if not lenient and not group.min_select <= len(picked) <= group.max_select:
                if group.min_select == group.max_select:
                    msg = f'اختر {group.min_select} من «{group.name}».'
                else:
                    msg = f'اختر من {group.min_select} إلى {group.max_select} من «{group.name}».'
                raise ValidationError({'lines': f'«{item.name}»: {msg}'})
            mods += picked
        if len(mods) != len(chosen):
            raise ValidationError({'lines': f'«{item.name}»: إضافة غير صالحة لهذا الصنف.'})

        unit = (size.price if size else item.price) + sum((m.price for m in mods), ZERO)
        qty = l['qty']
        out.append(OrderLine(
            item=item, name=item.name, size_name=size.name if size else '',
            modifiers=[{'id': m.id, 'name': m.name, 'price': str(m.price)} for m in mods],
            unit_price=unit, qty=qty, line_total=unit * qty, note=l.get('note', ''),
        ))
    return out


def create_order(*, restaurant, branch, membership, device, data, created_at=None, shift=None, lenient=False):
    """`membership` is None only for a customer's order that went to the
    kitchen by itself (apps.online): paid online, or a table QR order when
    the owner turned approval off."""
    if membership is not None:
        require_role(membership, ORDER_ROLES)
    existing = restaurant.orders.filter(client_uuid=data['client_uuid']).first()
    if existing:
        return existing, False  # the device retried a request that already went through

    from apps.floors.services import table_for_order
    table = table_for_order(branch, data.get('table_id'), lenient=lenient)
    lines = price_lines(restaurant, data['lines'], lenient=lenient)
    subtotal = sum((l.line_total for l in lines), ZERO)
    discount = data.get('discount') or ZERO
    delivery_fee = data.get('delivery_fee') or ZERO
    if discount:
        if membership is None:
            raise ValidationError({'discount': 'ما في خصم على طلبات الزبائن.'})
        require_role(membership, MANAGER_ROLES)
        if discount > subtotal:
            raise ValidationError({'discount': 'الخصم أكبر من قيمة الطلب.'})

    for attempt in range(5):
        try:
            with transaction.atomic():
                at = created_at or timezone.now()
                day = business_date(at)
                last = Order.objects.filter(branch=branch, business_date=day).aggregate(m=Max('number'))['m']
                order = Order.objects.create(
                    restaurant=restaurant, branch=branch, client_uuid=data['client_uuid'], business_date=day,
                    number=(last or 0) + 1,
                    type=Order.Type.DINE_IN if table else data.get('type', Order.Type.TAKEAWAY),
                    table=table.name if table else data.get('table', ''), table_ref=table, note=data.get('note', ''),
                    subtotal=subtotal, discount=discount, delivery_fee=delivery_fee,
                    total=subtotal - discount + delivery_fee,
                    created_by=membership, device=device, created_at=at,
                    source=data.get('source', Order.Source.POS), customer_name=data.get('customer_name', ''),
                    customer_phone=data.get('customer_phone', ''), address=data.get('address', ''),
                    device_ref=data.get('device_ref', ''), synced_at=timezone.now() if lenient else None,
                )
                for l in lines:
                    l.order = order
                OrderLine.objects.bulk_create(lines)
                from apps.inventory.services import consume_order
                consume_order(order, lines)  # the recipes come out of the branch's stock
                if data.get('payments'):
                    pay_order(order, data['payments'], membership, shift=shift, lenient=lenient, at=at)
                return order, True
        except IntegrityError:
            existing = restaurant.orders.filter(client_uuid=data['client_uuid']).first()
            if existing:
                return existing, False
            if attempt == 4:
                raise
    raise AssertionError('unreachable')


def pay_order(order, payments, membership, shift=None, lenient=False, at=None):
    """Pays the whole remaining amount. Cash may exceed it (change is
    given back in SYP); cards can't. An offline device's sale (`lenient`)
    is recorded as it happened, in the shift the device had open."""
    require_role(membership, PAY_ROLES)
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.status != Order.Status.OPEN:
            raise ValidationError('هذا الطلب ليس مفتوحاً.')
        if shift is None or shift.branch_id != order.branch_id:
            shift = Shift.objects.filter(branch=order.branch, closed_at__isnull=True).first()
        if shift is None:
            raise ValidationError('افتح الوردية أولاً لاستلام النقود.')
        rate = order.restaurant.usd_rate
        due = order.total - order.paid_syp
        rows, cash, other = [], ZERO, ZERO
        for p in payments:
            if p['currency'] == Currency.USD:
                if not rate:
                    raise ValidationError('حدد سعر الدولار في إعدادات المطعم أولاً.')
                if p['method'] != Payment.Method.CASH:
                    raise ValidationError('الدفع بالدولار نقدي فقط.')
                amount_syp, r = (p['amount'] * rate).quantize(Decimal('0.01')), rate
            else:
                amount_syp, r = p['amount'], Decimal('1')
            if p['method'] == Payment.Method.CASH:
                cash += amount_syp
            else:
                other += amount_syp
            rows.append(Payment(order=order, shift=shift, method=p['method'], currency=p['currency'],
                                amount=p['amount'], rate=r, amount_syp=amount_syp, created_by=membership,
                                created_at=at or timezone.now(), late=shift.closed_at is not None))
        # An offline sale was already paid on the device; if a price changed
        # meanwhile the money is still recorded exactly as it was taken.
        if not lenient:
            if other > due:
                raise ValidationError('الدفع بالبطاقة أكبر من المطلوب.')
            if cash + other < due:
                raise ValidationError(f'المبلغ ناقص، المطلوب {due:,.0f} ل.س.')
        Payment.objects.bulk_create(rows)
        order.change_due = max(cash + other - due, ZERO)
        order.status = Order.Status.PAID
        order.paid_at = at or timezone.now()
        order.save(update_fields=['change_due', 'status', 'paid_at'])
        return order


def cancel_order(order, membership, reason):
    """Open orders: the cashier or whoever took them. Paid orders (money
    goes back to the customer): owner or manager, with a reason."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.status == Order.Status.CANCELLED:
            raise ValidationError('الطلب ملغى مسبقاً.')
        if order.status == Order.Status.PAID:
            require_role(membership, MANAGER_ROLES)
            if not reason.strip():
                raise ValidationError({'reason': 'اكتب سبب إلغاء طلب مدفوع.'})
        elif membership.role not in PAY_ROLES and order.created_by_id != membership.id:
            raise PermissionDenied('لا يمكنك إلغاء طلب أخذه موظف آخر.')
        if order.status == Order.Status.PAID and order.payments.filter(method=Payment.Method.TERYAQ).exists():
            from apps.online.services import refund_order
            refund_order(order, reason.strip(), membership)  # raises if the bank won't: then nothing is cancelled
        from apps.inventory.services import order_cancelled
        order_cancelled(order, kitchen_had_started=order.kitchen_status != Order.Kitchen.NEW)
        order.status = Order.Status.CANCELLED
        order.cancelled_at = timezone.now()
        order.cancelled_by = membership
        order.cancel_reason = reason.strip()
        order.save(update_fields=['status', 'cancelled_at', 'cancelled_by', 'cancel_reason'])
        return order
