"""Customer orders and Teryaq Bank payments.

A customer order waits (for payment or for a staff member) and only then
becomes a real order: numbered, in the kitchen, taking stock. Money from
Teryaq Bank is only believed when the bank says so: its signed webhook, or
our own question to the bank (`refresh`), never the customer's page."""
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from apps.billing.access import SubscriptionBlocked, check_can_work
from apps.orders.models import ZERO, Order, Payment, Shift
from apps.orders.services import ORDER_ROLES, PAY_ROLES, create_order, price_lines, require_role

from . import bank
from .models import BankPayment, CustomerOrder, settings_for

ASK_BANK_EVERY = timedelta(seconds=3)
NAMESPACE = uuid.UUID('6b1f8c1e-2d4a-4e55-9a65-6b61736f0001')


def _err(msg):
    return ValidationError({'detail': msg})


# ---------- placing ----------

def place(restaurant, data, table=None):
    """data: {kind, lines, name, phone, address, note, pay}. Returns the CustomerOrder;
    when paid by Teryaq it carries a fresh bank payment."""
    try:
        check_can_work(restaurant)
    except SubscriptionBlocked:
        raise _err('المطعم ما عم يستقبل طلبات هلق.')
    s = settings_for(restaurant)
    kind = CustomerOrder.Kind.TABLE if table else data.get('kind')
    if table:
        if not s.qr_enabled:
            raise _err('الطلب من الطاولة متوقف هلق. اطلب من الكاشير أو الجرسون.')
        branch = table.floor.branch
    else:
        if not s.app_enabled:
            raise _err('المطعم ما عم يستقبل طلبات أونلاين هلق.')
        if kind == CustomerOrder.Kind.PICKUP and not s.pickup_enabled or \
                kind == CustomerOrder.Kind.DELIVERY and not s.delivery_enabled or \
                kind not in (CustomerOrder.Kind.PICKUP, CustomerOrder.Kind.DELIVERY):
            raise _err('طريقة الاستلام هي مو متاحة.')
        branch = s.order_branch
        if branch is None:
            raise _err('المطعم ما عم يستقبل طلبات هلق.')

    pay = data.get('pay')
    if pay == CustomerOrder.Pay.TERYAQ and not s.teryaq_ready or \
            pay == CustomerOrder.Pay.RESTAURANT and not s.pay_at_restaurant or \
            pay not in CustomerOrder.Pay.values:
        raise _err('طريقة الدفع هي مو متاحة.')

    name, phone = (data.get('name') or '').strip()[:80], (data.get('phone') or '').strip()[:20]
    address = (data.get('address') or '').strip()[:255]
    if kind != CustomerOrder.Kind.TABLE:
        if not name or len(''.join(c for c in phone if c.isdigit())) < 9:
            raise _err('اكتب اسمك ورقم موبايلك ليتواصل معك المطعم.')
        if kind == CustomerOrder.Kind.DELIVERY and len(address) < 5:
            raise _err('اكتب عنوان التوصيل بالتفصيل.')

    lines = price_lines(restaurant, data.get('lines') or [])
    subtotal = sum((l.line_total for l in lines), ZERO)
    fee = s.delivery_fee if kind == CustomerOrder.Kind.DELIVERY else ZERO
    if kind == CustomerOrder.Kind.DELIVERY and s.min_order and subtotal < s.min_order:
        raise _err(f'أقل طلب للتوصيل {s.min_order:,.0f} ل.س.')

    paid_online = pay == CustomerOrder.Pay.TERYAQ
    auto = kind == CustomerOrder.Kind.TABLE and not s.qr_approval
    co = CustomerOrder.objects.create(
        restaurant=restaurant, branch=branch, kind=kind, table=table, name=name, phone=phone, address=address,
        note=(data.get('note') or '').strip()[:255], lines=data['lines'],
        summary=[{'name': l.name, 'size': l.size_name, 'modifiers': [m['name'] for m in l.modifiers],
                  'qty': l.qty, 'line_total': str(l.line_total), 'note': l.note} for l in lines],
        subtotal=subtotal, delivery_fee=fee, total=subtotal + fee, pay=pay,
        status=CustomerOrder.Status.AWAITING_PAYMENT if paid_online else CustomerOrder.Status.PENDING)
    if paid_online:
        try:
            start_for_customer_order(co)
        except bank.BankError as e:
            co.delete()
            raise _err(str(e))
    elif auto:
        accept(co)
    return co


def _order_data(co):
    return {
        'client_uuid': uuid.uuid5(NAMESPACE, co.token),
        'type': {'table': Order.Type.DINE_IN, 'pickup': Order.Type.TAKEAWAY,
                 'delivery': Order.Type.DELIVERY}[co.kind],
        'table_id': co.table_id,
        'note': ' · '.join(x for x in [co.note, co.phone if co.kind != 'table' else ''] if x)[:255],
        'lines': co.lines,
        'delivery_fee': co.delivery_fee,
        'source': Order.Source.QR if co.kind == CustomerOrder.Kind.TABLE else Order.Source.APP,
        'customer_name': co.name, 'customer_phone': co.phone, 'address': co.address,
    }


def accept(co, membership=None, device=None, bank_payment=None):
    """Turns the customer's order into a real order. `membership` None: it
    went to the kitchen by itself (paid online, or no approval needed)."""
    if membership is not None:
        require_role(membership, ORDER_ROLES)
    with transaction.atomic():
        co = CustomerOrder.objects.select_for_update().get(pk=co.pk)
        if co.status == CustomerOrder.Status.ACCEPTED:
            return co
        allowed = {CustomerOrder.Status.PENDING} if bank_payment is None else \
            {CustomerOrder.Status.AWAITING_PAYMENT, CustomerOrder.Status.EXPIRED}
        if co.status not in allowed:
            raise _err(f'الطلب {co.get_status_display()}.')
        if co.table_id and co.table is None:
            co.table_id = None
        # a paid order is taken as it was priced, even if the menu changed in the meantime
        order, _ = create_order(restaurant=co.restaurant, branch=co.branch, membership=membership, device=device,
                                data=_order_data(co), lenient=bank_payment is not None)
        if bank_payment is not None:
            _record(order, bank_payment.amount, bank_payment, membership)
        co.order, co.status = order, CustomerOrder.Status.ACCEPTED
        co.decided_by, co.decided_at = membership, timezone.now()
        co.save(update_fields=['order', 'status', 'decided_by', 'decided_at'])
        return co


def reject(co, membership, reason=''):
    require_role(membership, ORDER_ROLES)
    with transaction.atomic():
        co = CustomerOrder.objects.select_for_update().get(pk=co.pk)
        if co.status != CustomerOrder.Status.PENDING:
            raise _err(f'الطلب {co.get_status_display()}.')
        co.status, co.reject_reason = CustomerOrder.Status.REJECTED, reason.strip()[:255]
        co.decided_by, co.decided_at = membership, timezone.now()
        co.save(update_fields=['status', 'reject_reason', 'decided_by', 'decided_at'])
        return co


# ---------- Teryaq Bank ----------

def _create(restaurant, amount, reference, description, **links):
    s = settings_for(restaurant)
    if not s.teryaq_ready:
        raise bank.BankError('الدفع بترياق بنك مو مفعّل عند المطعم.')
    if amount <= 0:
        raise bank.BankError('ما في مبلغ للدفع.')
    key = f'kasho-{restaurant.id}-{uuid.uuid4().hex}'
    remote = bank.create_payment(s.teryaq_api_key, amount=amount, reference=reference,
                                 description=description, idempotency_key=key,
                                 metadata={'kasho_restaurant': restaurant.id})
    orders = links.pop('orders', None)
    bp = BankPayment.objects.create(
        restaurant=restaurant, intent_id=remote['id'], amount=amount, qr_payload=remote.get('qr_payload')
        or f"teryaqpay://pay/{remote['id']}",
        expires_at=parse_datetime(remote.get('expires_at') or '') or timezone.now() + timedelta(minutes=15), **links)
    if orders:
        bp.orders.set(orders)
    return bp


def start_for_customer_order(co):
    what = {'table': f'طاولة {co.table.name}' if co.table else 'طاولة', 'pickup': 'استلام',
            'delivery': 'توصيل'}[co.kind]
    return _create(co.restaurant, co.total, f'kasho-co-{co.id}', f'{co.restaurant.name} · طلب {what}',
                   customer_order=co)


def _due(orders):
    for o in orders:
        if o.status != Order.Status.OPEN:
            raise _err(f'الطلب #{o.number} مو مفتوح.')
    return sum((o.total - o.paid_syp for o in orders), ZERO)


def start_for_orders(restaurant, orders, membership=None, table=None):
    """The till (one order) or a table's whole bill."""
    if membership is not None:
        require_role(membership, PAY_ROLES)
    orders = list(orders)
    if not orders:
        raise _err('ما في شي للدفع.')
    amount = _due(orders)
    ref = f'kasho-t-{table.id}' if table else f'kasho-o-{orders[0].id}'
    desc = f'{restaurant.name} · ' + (f'فاتورة طاولة {table.name}' if table else f'طلب #{orders[0].number}')
    return _create(restaurant, amount, ref, desc, orders=orders, table=table, created_by=membership)


def refresh(bp, force=False):
    """Asks the bank, at most every few seconds, in case its webhook didn't
    reach us (a local server, a network cut)."""
    if bp.status != BankPayment.Status.PENDING:
        return bp
    now = timezone.now()
    if not force and bp.checked_at and now - bp.checked_at < ASK_BANK_EVERY:
        return bp
    BankPayment.objects.filter(pk=bp.pk).update(checked_at=now)
    try:
        remote = bank.get_payment(settings_for(bp.restaurant).teryaq_api_key, bp.intent_id)
    except bank.BankError:
        return bp
    return apply(bp.intent_id, remote.get('status'), remote.get('amount_minor'))


def apply(intent_id, status, amount_minor=None):
    """What the bank says happened. Safe to call many times."""
    with transaction.atomic():
        bp = BankPayment.objects.select_for_update().filter(intent_id=intent_id).first()
        if bp is None or bp.status != BankPayment.Status.PENDING:
            return bp
        if status == 'succeeded':
            if amount_minor is not None and int(amount_minor) != bank.to_minor(bp.amount):
                return bp  # not what we asked for: leave it for a person to look at
            bp.status, bp.paid_at = BankPayment.Status.SUCCEEDED, timezone.now()
            bp.save(update_fields=['status', 'paid_at'])
            _fulfil(bp)
        elif status in ('expired', 'cancelled'):
            bp.status = status
            bp.save(update_fields=['status'])
            co = bp.customer_order
            if co and co.status == CustomerOrder.Status.AWAITING_PAYMENT:
                co.status = CustomerOrder.Status.EXPIRED
                co.save(update_fields=['status'])
        return bp


def _record(order, amount, bp, membership=None):
    """A Teryaq payment on an order. It never went through a drawer, but it
    is linked to the open shift (if any) so the day's report shows it."""
    shift = Shift.objects.filter(branch=order.branch, closed_at__isnull=True).first()
    Payment.objects.create(order=order, shift=shift, method=Payment.Method.TERYAQ, amount=amount, amount_syp=amount,
                           created_by=membership, reference=bp.intent_id)
    order.refresh_from_db()
    if order.status == Order.Status.OPEN and order.paid_syp >= order.total:
        order.status, order.paid_at = Order.Status.PAID, timezone.now()
        order.save(update_fields=['status', 'paid_at'])


def _fulfil(bp):
    if bp.customer_order_id:
        co = bp.customer_order
        if co.status in (CustomerOrder.Status.AWAITING_PAYMENT, CustomerOrder.Status.EXPIRED):
            accept(co, bank_payment=bp)
        else:  # paid twice (two tabs): give this one back
            _refund_quietly(bp, bp.amount, 'دفعة مكررة')
        return
    left = bp.amount
    for o in bp.orders.select_for_update().order_by('created_at', 'id'):
        if o.status != Order.Status.OPEN:
            continue
        part = min(o.total - o.paid_syp, left)
        if part > 0:
            _record(o, part, bp, bp.created_by)
            left -= part
    if left > 0:  # an order was paid or cancelled while the customer was paying
        _refund_quietly(bp, left, 'الطلب اندفع أو انلغى قبل وصول الدفعة')


def _refund_quietly(bp, amount, reason):
    try:
        bank.refund(settings_for(bp.restaurant).teryaq_api_key, bp.intent_id, amount, reason,
                    f'kasho-refund-{bp.intent_id}-{bank.to_minor(bp.refunded + amount)}')
        bp.refunded += amount
        bp.note = reason
        bp.save(update_fields=['refunded', 'note'])
    except bank.BankError as e:
        bp.note = f'لازم ترجع {amount:,.0f} ل.س للزبون بإيدك: {e}'
        bp.save(update_fields=['note'])


def refund_order(order, reason, membership):
    """A paid order is cancelled: the Teryaq part goes back to the customer's
    wallet. If the bank says no, the cancel stops (nothing changes)."""
    key = settings_for(order.restaurant).teryaq_api_key
    for p in order.payments.filter(method=Payment.Method.TERYAQ):
        bp = BankPayment.objects.select_for_update().filter(intent_id=p.reference).first()
        if bp is None:
            continue
        try:
            bank.refund(key, bp.intent_id, p.amount, reason or 'إلغاء الطلب', f'kasho-refund-{p.id}')
        except bank.BankError as e:
            raise _err(f'ما قدرنا نرجّع المبلغ عبر ترياق بنك: {e}')
        bp.refunded += p.amount
        bp.save(update_fields=['refunded'])


def cancel_bank_payment(bp):
    if bp.status != BankPayment.Status.PENDING:
        return bp
    try:
        bank.cancel_payment(settings_for(bp.restaurant).teryaq_api_key, bp.intent_id)
    except bank.BankError:
        return refresh(bp, force=True)  # it may have been paid just now
    return apply(bp.intent_id, 'cancelled')


# ---------- what the customer sees ----------

def track(co):
    for bp in co.bank_payments.filter(status=BankPayment.Status.PENDING):
        refresh(bp)
    co.refresh_from_db()
    o = co.order
    pay = co.bank_payments.order_by('-created_at').first()
    stage = co.status
    if o is not None:
        stage = 'cancelled' if o.status == Order.Status.CANCELLED else o.kitchen_status
    return {
        'token': co.token, 'kind': co.kind, 'kind_label': co.get_kind_display(),
        'status': co.status, 'status_label': co.get_status_display(), 'stage': stage,
        'reject_reason': co.reject_reason, 'table': co.table.name if co.table else '',
        'restaurant': co.restaurant.name, 'name': co.name,
        'lines': co.summary, 'subtotal': str(co.subtotal), 'delivery_fee': str(co.delivery_fee),
        'total': str(co.total), 'pay': co.pay, 'paid': bool(o and o.status == Order.Status.PAID),
        'number': o.number if o else None, 'created_at': co.created_at,
        'payment': pay.as_json() if pay else None,
        'back': f'/t/{co.table.qr_token}' if co.table else f'/m/{settings_for(co.restaurant).slug}',
    }


def table_bill(table):
    from apps.floors.services import open_orders
    orders = list(open_orders(table).prefetch_related('lines', 'payments'))
    lines = [{'name': l.name, 'size': l.size_name, 'qty': l.qty, 'line_total': str(l.line_total)}
             for o in orders for l in o.lines.all()]
    due = sum((o.total - o.paid_syp for o in orders), ZERO)
    return {'orders': len(orders), 'lines': lines, 'total': str(sum((o.total for o in orders), ZERO)),
            'due': str(due)}
