"""Warehouse rules. Every change goes through here so the ledger and the
average cost always agree."""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import ZERO, Ingredient, ModifierRecipeLine, Move, Purchase, PurchaseLine, RecipeLine, StockCount, StockCountLine

CENT = Decimal('0.01')
COST = Decimal('0.0001')


def stock(branch, ingredient_ids=None):
    """{ingredient_id: qty} in a branch."""
    qs = Move.objects.filter(branch=branch)
    if ingredient_ids is not None:
        qs = qs.filter(ingredient_id__in=ingredient_ids)
    return {r['ingredient']: r['q'] for r in qs.values('ingredient').annotate(q=Sum('qty'))}


def total_stock(ingredient):
    return Move.objects.filter(ingredient=ingredient).aggregate(q=Sum('qty'))['q'] or ZERO


# ---------- recipes & cost ----------

def recipe_for(item, size_name=''):
    """{ingredient: qty} for one of the item (common lines + the size's own)."""
    out = defaultdict(lambda: ZERO)
    for line in item.recipe.all():
        if line.size_id is None or (size_name and line.size.name == size_name):
            out[line.ingredient] += line.qty
    return out


def item_cost(item, size_name=''):
    return sum((q * ing.cost for ing, q in recipe_for(item, size_name).items()), ZERO).quantize(CENT)


def modifier_cost(modifier):
    return sum((l.qty * l.ingredient.cost for l in modifier.recipe.select_related('ingredient')), ZERO).quantize(CENT)


# ---------- sales ----------

def consume_order(order, lines):
    """Takes what an order's lines need out of its branch. Items without a
    recipe take nothing."""
    need = defaultdict(lambda: ZERO)
    items = {l.item_id for l in lines if l.item_id}
    recipes = defaultdict(list)
    for r in RecipeLine.objects.filter(item_id__in=items).select_related('ingredient', 'size'):
        recipes[r.item_id].append(r)
    mod_ids = {m['id'] for l in lines for m in (l.modifiers or []) if 'id' in m}
    mod_recipes = defaultdict(list)
    for r in ModifierRecipeLine.objects.filter(modifier_id__in=mod_ids).select_related('ingredient'):
        mod_recipes[r.modifier_id].append(r)
    for l in lines:
        for r in recipes.get(l.item_id, []):
            if r.size_id is None or (l.size_name and r.size.name == l.size_name):
                need[r.ingredient] += r.qty * l.qty
        for m in l.modifiers or []:
            for r in mod_recipes.get(m.get('id'), []):
                need[r.ingredient] += r.qty * l.qty
    Move.objects.bulk_create([
        Move(restaurant_id=order.restaurant_id, branch_id=order.branch_id, ingredient=ing, kind=Move.Kind.SALE,
             qty=-q, unit_cost=ing.cost, order=order, at=order.created_at)
        for ing, q in need.items() if q
    ])


def order_cancelled(order, kitchen_had_started):
    """Before the kitchen starts, the materials go back on the shelf. After,
    they were used: the sale moves stay and count as waste in the reports."""
    if kitchen_had_started:
        return
    moves = list(order.stock_moves.filter(kind=Move.Kind.SALE))
    Move.objects.bulk_create([
        Move(restaurant_id=m.restaurant_id, branch_id=m.branch_id, ingredient_id=m.ingredient_id, kind=Move.Kind.RETURN,
             qty=-m.qty, unit_cost=m.unit_cost, order=order, note='طلب ملغى قبل التحضير')
        for m in moves
    ])


# ---------- the shelves ----------

@transaction.atomic
def record_purchase(*, restaurant, branch, supplier, lines, date=None, invoice_no='', paid=ZERO, note='', by=None):
    """lines: [(ingredient, qty, unit_price)]. Updates each material's average cost."""
    if not lines:
        raise ValidationError('الفاتورة فاضية.')
    p = Purchase.objects.create(restaurant=restaurant, branch=branch, supplier=supplier, date=date or timezone.localdate(),
                                invoice_no=invoice_no, paid=paid, note=note, created_by=by)
    total = ZERO
    for ing, qty, price in lines:
        if qty <= 0 or price < 0:
            raise ValidationError(f'«{ing.name}»: الكمية لازم تكون أكبر من صفر.')
        ing = Ingredient.objects.select_for_update().get(pk=ing.pk)
        have = max(total_stock(ing), ZERO)
        ing.cost = ((have * ing.cost + qty * price) / (have + qty)).quantize(COST)
        ing.save(update_fields=['cost'])
        line_total = (qty * price).quantize(CENT)
        total += line_total
        PurchaseLine.objects.create(purchase=p, ingredient=ing, qty=qty, unit_price=price, line_total=line_total)
        Move.objects.create(restaurant=restaurant, branch=branch, ingredient=ing, kind=Move.Kind.PURCHASE, qty=qty,
                            unit_cost=price, purchase=p, by=by, note=supplier.name if supplier else '')
    if paid > total:
        raise ValidationError('المدفوع أكبر من مجموع الفاتورة.')
    p.total = total
    p.save(update_fields=['total'])
    return p


def record_waste(*, branch, ingredient, qty, note='', by=None):
    if qty <= 0:
        raise ValidationError('الكمية لازم تكون أكبر من صفر.')
    ingredient.refresh_from_db(fields=['cost'])  # the caller's copy may predate the last purchase
    return Move.objects.create(restaurant_id=branch.restaurant_id, branch=branch, ingredient=ingredient,
                               kind=Move.Kind.WASTE, qty=-qty, unit_cost=ingredient.cost, note=note, by=by)


@transaction.atomic
def transfer(*, source, target, ingredient, qty, by=None):
    if source == target:
        raise ValidationError('اختار فرعين مختلفين.')
    if qty <= 0:
        raise ValidationError('الكمية لازم تكون أكبر من صفر.')
    ingredient.refresh_from_db(fields=['cost'])
    for b, q, note in [(source, -qty, f'إلى {target.name}'), (target, qty, f'من {source.name}')]:
        Move.objects.create(restaurant_id=b.restaurant_id, branch=b, ingredient=ingredient, kind=Move.Kind.TRANSFER,
                            qty=q, unit_cost=ingredient.cost, note=note, by=by)


@transaction.atomic
def confirm_count(*, branch, counted, note='', by=None):
    """counted: {ingredient: qty on the shelf}. Only the materials counted change."""
    if not counted:
        raise ValidationError('ما عبّيت ولا مادة.')
    have = stock(branch, [i.id for i in counted])
    costs = dict(Ingredient.objects.filter(pk__in=[i.id for i in counted]).values_list('id', 'cost'))
    c = StockCount.objects.create(restaurant_id=branch.restaurant_id, branch=branch, note=note, created_by=by)
    value = ZERO
    for ing, qty in counted.items():
        if qty < 0:
            raise ValidationError(f'«{ing.name}»: الكمية ما بتكون سالبة.')
        expected = have.get(ing.id, ZERO)
        line = StockCountLine.objects.create(count=c, ingredient=ing, expected=expected, counted=qty, unit_cost=costs[ing.id])
        value += line.value
        if line.diff:
            Move.objects.create(restaurant_id=branch.restaurant_id, branch=branch, ingredient=ing, kind=Move.Kind.COUNT,
                                qty=line.diff, unit_cost=line.unit_cost, count=c, by=by)
    c.value_diff = value
    c.save(update_fields=['value_diff'])
    return c


# ---------- reports ----------

def cost_report(restaurant, start, end, branch=None):
    """Sales, what they cost in materials, and what was lost, for a period of
    working days."""
    from apps.orders.models import Order

    orders = Order.objects.filter(restaurant=restaurant, business_date__gte=start, business_date__lte=end)
    moves = Move.objects.filter(restaurant=restaurant)
    if branch:
        orders, moves = orders.filter(branch_id=branch), moves.filter(branch_id=branch)
    paid = orders.filter(status=Order.Status.PAID)
    sales = paid.aggregate(t=Sum('total'))['t'] or ZERO

    def value(qs):
        return -sum((m.qty * m.unit_cost for m in qs), ZERO)

    cost = value(moves.filter(kind=Move.Kind.SALE, order__in=paid))
    cancelled = value(moves.filter(kind__in=[Move.Kind.SALE, Move.Kind.RETURN],
                                   order__in=orders.filter(status=Order.Status.CANCELLED)))
    in_range = moves.filter(at__date__gte=start, at__date__lte=end)
    waste = value(in_range.filter(kind=Move.Kind.WASTE))
    counts = value(in_range.filter(kind=Move.Kind.COUNT))  # positive = missing on the shelf
    return {
        'sales': sales, 'cost': cost.quantize(CENT), 'gross': (sales - cost).quantize(CENT),
        'cost_pct': (cost / sales * 100).quantize(Decimal('0.1')) if sales else None,
        'waste': waste.quantize(CENT), 'cancelled': cancelled.quantize(CENT), 'missing': counts.quantize(CENT),
        'loss': (waste + cancelled + counts).quantize(CENT),
    }
