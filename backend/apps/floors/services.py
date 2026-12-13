"""Table rules. Every time the waiter sends food to a table it becomes its
own order (a round), so the kitchen gets each round as a ticket and an
offline device can still take it. The table is busy while any of its orders
is open; paying the table pays them all at once."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.orders.models import ZERO, Currency, Order, Payment, Shift
from apps.orders.services import ORDER_ROLES, PAY_ROLES, pay_order, require_role

from .models import Table

CENT = Decimal('0.01')


def table_for_order(branch, table_id, lenient=False):
    """The table an order is sent to. An offline device may name a table
    deleted since; that order is still accepted, just without the table."""
    if not table_id:
        return None
    t = Table.objects.filter(pk=table_id, floor__branch=branch, kind=Table.Kind.TABLE).first()
    if t is None and not lenient:
        raise ValidationError({'table_id': 'الطاولة غير موجودة بهالفرع.'})
    return t


def open_orders(table):
    return table.orders.filter(status=Order.Status.OPEN).order_by('created_at', 'id')


def status_for_branch(branch):
    """{table_id: {...}} for every busy table of the branch."""
    out = {}
    qs = (Order.objects.filter(branch=branch, status=Order.Status.OPEN, table_ref__isnull=False)
          .select_related('created_by').order_by('created_at', 'id'))
    for o in qs:
        s = out.setdefault(o.table_ref_id, {
            'table': o.table_ref_id, 'orders': 0, 'total': ZERO, 'since': o.created_at,
            'waiter': o.taken_by, 'kitchen': 'done',
        })
        s['orders'] += 1
        s['total'] += o.total
        # the least advanced round decides: one round still new → the table waits for the kitchen
        order = ['new', 'preparing', 'ready', 'done']
        if order.index(o.kitchen_status) < order.index(s['kitchen']):
            s['kitchen'] = o.kitchen_status
    return out


def _syp(p, rate):
    if p['currency'] == Currency.USD:
        if not rate:
            raise ValidationError('حدد سعر الدولار في إعدادات المطعم أولاً.')
        if p['method'] != Payment.Method.CASH:
            raise ValidationError('الدفع بالدولار نقدي فقط.')
        return (p['amount'] * rate).quantize(CENT), rate
    return p['amount'], Decimal('1')


def pay_table(table, payments, membership):
    """Pays every open order at the table. The money is split over the
    orders (card first, then cash) so each order is paid exactly, and any
    extra cash is the change on the last one, as with a single order."""
    require_role(membership, PAY_ROLES)
    with transaction.atomic():
        orders = list(open_orders(table).select_for_update())
        if not orders:
            raise ValidationError('الطاولة فاضية، ما في شي للدفع.')
        if len(orders) == 1:
            return [pay_order(orders[0], payments, membership)]
        shift = Shift.objects.filter(branch=table.floor.branch, closed_at__isnull=True).first()
        if shift is None:
            raise ValidationError('افتح الوردية أولاً لاستلام النقود.')
        rate = table.floor.branch.restaurant.usd_rate
        due_total = sum((o.total for o in orders), ZERO)

        pieces = []  # what is left of each payment: [payment, syp_left, amount_left, rate]
        for p in payments:
            syp, r = _syp(p, rate)
            pieces.append([p, syp, p['amount'], r])
        card = sum((x[1] for x in pieces if x[0]['method'] != Payment.Method.CASH), ZERO)
        if card > due_total:
            raise ValidationError('الدفع بالبطاقة أكبر من المطلوب.')
        if sum((x[1] for x in pieces), ZERO) < due_total:
            raise ValidationError(f'المبلغ ناقص، المطلوب {due_total:,.0f} ل.س.')
        pieces.sort(key=lambda x: x[0]['method'] == Payment.Method.CASH)  # card first

        now, rows = timezone.now(), []

        def take(order, piece, syp):
            p, _, _, r = piece
            last = syp >= piece[1]
            amount = piece[2] if last else (syp / r).quantize(CENT) if r != 1 else syp
            piece[1] -= syp
            piece[2] -= amount
            rows.append(Payment(order=order, shift=shift, method=p['method'], currency=p['currency'], amount=amount,
                                rate=r, amount_syp=syp, created_by=membership, created_at=now))

        for order in orders:
            need = order.total
            for piece in pieces:
                if need <= 0:
                    break
                if piece[1] <= 0:
                    continue
                syp = min(need, piece[1])
                take(order, piece, syp)
                need -= syp
        change = ZERO
        for piece in pieces:  # extra cash stays with the last order, given back as change
            if piece[1] > 0:
                change += piece[1]
                take(orders[-1], piece, piece[1])
        Payment.objects.bulk_create(rows)
        for o in orders:
            o.status, o.paid_at = Order.Status.PAID, now
            o.change_due = change if o is orders[-1] else ZERO
            o.save(update_fields=['status', 'paid_at', 'change_due'])
        return orders


def move_table(table, to, membership):
    """Moves the people (their open orders) to another table, joining it if busy."""
    require_role(membership, ORDER_ROLES)
    if to.pk == table.pk:
        raise ValidationError('هي نفس الطاولة.')
    if to.floor.branch_id != table.floor.branch_id or not to.is_table:
        raise ValidationError('الطاولة غير موجودة بهالفرع.')
    with transaction.atomic():
        n = open_orders(table).update(table_ref=to, table=to.name)
    if not n:
        raise ValidationError('الطاولة فاضية، ما في شي ينتقل.')
    return n

