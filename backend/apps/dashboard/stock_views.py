"""Warehouse pages of the owner's dashboard: stock per branch, materials,
recipes, purchases and suppliers, counts, and the movement log."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from rest_framework.exceptions import ValidationError

from apps.inventory import services
from apps.inventory.models import ZERO, Ingredient, ModifierRecipeLine, Move, RecipeLine, Supplier, Unit
from apps.menu.models import Modifier

from .views import _ctx, _errors, restaurant_view


def _dec(v, default=None):
    try:
        d = Decimal(str(v).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        return default
    return d


def _branch_of(request):
    r = request.restaurant
    b = request.GET.get('branch') or request.POST.get('branch')
    qs = r.branches.filter(is_active=True)
    return (qs.filter(pk=b).first() if b and str(b).isdigit() else None) or qs.first()


def _fail(request, e):
    for m in _errors(e) if isinstance(e, ValidationError) else [str(e)]:
        messages.error(request, m)


# ---------- stock ----------

@restaurant_view
def stock(request):
    r = request.restaurant
    branch = _branch_of(request)
    ings = list(r.ingredients.filter(is_active=True))
    have = services.stock(branch) if branch else {}
    rows, value, low = [], ZERO, 0
    for i in ings:
        q = have.get(i.id, ZERO)
        v = (q * i.cost).quantize(Decimal('1'))
        state = 'out' if q <= 0 else 'low' if i.min_stock and q < i.min_stock else 'ok'
        low += state != 'ok'
        value += max(v, ZERO)
        rows.append({'i': i, 'qty': q, 'value': v, 'state': state})
    rows.sort(key=lambda x: ({'out': 0, 'low': 1, 'ok': 2}[x['state']], x['i'].name))
    end = timezone.localdate()
    report = services.cost_report(r, end - timedelta(days=29), end, branch.id if branch else None)
    return render(request, 'dashboard/stock.html', _ctx(
        request, 'stock', tab='stock', branch=branch, rows=rows, value=value, low=low, report=report,
        ingredients=ings))


@restaurant_view
@require_POST
def stock_action(request):
    r = request.restaurant
    branch = _branch_of(request)
    p = request.POST
    ing = get_object_or_404(r.ingredients, pk=p.get('ingredient') if str(p.get('ingredient', '')).isdigit() else 0)
    qty = _dec(p.get('qty'))
    try:
        if qty is None:
            raise ValidationError('اكتب الكمية.')
        if p.get('do') == 'waste':
            services.record_waste(branch=branch, ingredient=ing, qty=qty, note=p.get('note', '').strip(), by=request.user)
            messages.success(request, f'انسجل هدر {qty.normalize():f} {ing.get_unit_display()} {ing.name}.')
        elif p.get('do') == 'transfer':
            target = get_object_or_404(r.branches, pk=p.get('target'))
            services.transfer(source=branch, target=target, ingredient=ing, qty=qty, by=request.user)
            messages.success(request, f'انتقل {ing.name} إلى {target.name}.')
    except ValidationError as e:
        _fail(request, e)
    return redirect(f'/dashboard/r/{r.id}/stock?branch={branch.id}')


# ---------- materials ----------

@restaurant_view
def materials(request):
    r = request.restaurant
    if request.method == 'POST':
        p = request.POST
        ing = get_object_or_404(r.ingredients, pk=p['id']) if p.get('id') else Ingredient(restaurant=r)
        name = p.get('name', '').strip()
        cost, min_stock = _dec(p.get('cost') or 0), _dec(p.get('min_stock') or 0)
        if not name or cost is None or min_stock is None or p.get('unit') not in Unit.values:
            messages.error(request, 'عبّي الاسم والوحدة، والأرقام صح.')
        elif r.ingredients.filter(name=name).exclude(pk=ing.pk).exists():
            messages.error(request, f'في مادة اسمها «{name}».')
        else:
            ing.name, ing.unit, ing.cost, ing.min_stock = name, p['unit'], cost, min_stock
            ing.is_active = p.get('is_active') == 'on' if ing.pk else True
            ing.save()
            messages.success(request, f'انحفظت «{name}».')
        return redirect('dash:materials', rid=r.id)
    return render(request, 'dashboard/stock_materials.html', _ctx(
        request, 'stock', tab='materials', materials=r.ingredients.all(), units=Unit.choices))


# ---------- recipes ----------

@restaurant_view
def recipes(request):
    r = request.restaurant
    cats = []
    for c in r.categories.prefetch_related('items__sizes', 'items__recipe__ingredient', 'items__recipe__size'):
        rows = []
        for item in c.items.all():
            variants = [(s.name, s.price) for s in item.sizes.all()] or [('', item.price)]
            for n, (size, price) in enumerate(variants):
                cost = services.item_cost(item, size)
                rows.append({'item': item, 'size': size, 'price': price, 'cost': cost, 'first': n == 0,
                             'pct': (cost / price * 100).quantize(Decimal('1')) if price else None,
                             'has': bool(item.recipe.all())})
        cats.append((c, rows))
    return render(request, 'dashboard/stock_recipes.html', _ctx(request, 'stock', tab='recipes', cats=cats))


@restaurant_view
def recipe_edit(request, iid):
    r = request.restaurant
    item = get_object_or_404(r.items.prefetch_related('sizes'), pk=iid)
    ings = r.ingredients.filter(is_active=True)
    if request.method == 'POST':
        p = request.POST
        sizes = {str(s.id): s for s in item.sizes.all()}
        lines, bad = [], False
        for ing_id, qty, size in zip(p.getlist('ingredient'), p.getlist('qty'), p.getlist('size')):
            if not ing_id:
                continue
            q = _dec(qty)
            ing = ings.filter(pk=ing_id).first()
            if ing is None or q is None or q <= 0:
                bad = True
                continue
            lines.append(RecipeLine(item=item, ingredient=ing, qty=q, size=sizes.get(size)))
        if bad:
            messages.error(request, 'في سطر ناقص أو كميتو غلط، ما انحفظ.')
        RecipeLine.objects.filter(item=item).delete()
        RecipeLine.objects.bulk_create(lines)
        messages.success(request, f'انحفظت وصفة «{item.name}».')
        return redirect('dash:recipes', rid=r.id)
    lines = list(item.recipe.select_related('ingredient', 'size'))
    return render(request, 'dashboard/stock_recipe_form.html', _ctx(
        request, 'stock', tab='recipes', item=item, lines=lines, blanks=range(max(3, 6 - len(lines))),
        ingredients=ings, sizes=item.sizes.all(),
        costs=[(s.name or 'كل الأحجام', services.item_cost(item, s.name)) for s in item.sizes.all()]
        or [('', services.item_cost(item))]))


@restaurant_view
def modifier_recipes(request):
    r = request.restaurant
    mods = Modifier.objects.filter(group__restaurant=r).select_related('group').prefetch_related('recipe__ingredient')
    ings = r.ingredients.filter(is_active=True)
    if request.method == 'POST':
        p = request.POST
        for m in mods:
            ing_id, qty = p.get(f'ing_{m.id}'), _dec(p.get(f'qty_{m.id}'))
            ModifierRecipeLine.objects.filter(modifier=m).delete()
            if ing_id and qty and qty > 0:
                ing = ings.filter(pk=ing_id).first()
                if ing:
                    ModifierRecipeLine.objects.create(modifier=m, ingredient=ing, qty=qty)
        messages.success(request, 'انحفظت وصفات الإضافات.')
        return redirect('dash:modifier_recipes', rid=r.id)
    rows = [{'m': m, 'line': next(iter(m.recipe.all()), None)} for m in mods]
    return render(request, 'dashboard/stock_modifiers.html', _ctx(
        request, 'stock', tab='recipes', rows=rows, ingredients=ings))


# ---------- purchases & suppliers ----------

@restaurant_view
def purchases(request):
    r = request.restaurant
    if request.method == 'POST' and request.POST.get('do') == 'supplier':
        name = request.POST.get('name', '').strip()
        if name:
            Supplier.objects.create(restaurant=r, name=name, phone=request.POST.get('phone', '').strip())
            messages.success(request, f'انضاف المورّد «{name}».')
        return redirect('dash:purchases', rid=r.id)
    if request.method == 'POST' and request.POST.get('do') == 'pay':
        pur = get_object_or_404(r.purchases, pk=request.POST.get('purchase', '') if request.POST.get('purchase', '').isdigit() else 0)
        amount = _dec(request.POST.get('amount'))
        if amount is None or amount <= 0 or amount > pur.due:
            messages.error(request, f'المبلغ لازم يكون بين 1 و {pur.due:,.0f}.')
        else:
            pur.paid += amount
            pur.save(update_fields=['paid'])
            messages.success(request, 'انسجلت الدفعة للمورّد.')
        return redirect('dash:purchases', rid=r.id)
    suppliers = r.suppliers.annotate(due=Sum('purchases__total') - Sum('purchases__paid'))
    return render(request, 'dashboard/stock_purchases.html', _ctx(
        request, 'stock', tab='purchases', suppliers=suppliers,
        purchases=r.purchases.select_related('supplier', 'branch').prefetch_related('lines__ingredient')[:100]))


@restaurant_view
def purchase_new(request):
    r = request.restaurant
    ings = r.ingredients.filter(is_active=True)
    if request.method == 'POST':
        p = request.POST
        branch = _branch_of(request)
        sid = p.get('supplier', '')
        supplier = r.suppliers.filter(pk=sid).first() if sid.isdigit() else None
        lines, bad = [], []
        for n, (ing_id, qty, price) in enumerate(zip(p.getlist('ingredient'), p.getlist('qty'), p.getlist('price')), 1):
            if not ing_id:
                continue
            ing, q, pr = ings.filter(pk=ing_id).first(), _dec(qty), _dec(price)
            if ing is None or q is None or pr is None:
                bad.append(n)
            else:
                lines.append((ing, q, pr))
        try:
            if bad:
                raise ValidationError(f'السطر {"، ".join(map(str, bad))}: الكمية أو السعر ناقص.')
            date = p.get('date') or None
            pur = services.record_purchase(restaurant=r, branch=branch, supplier=supplier, lines=lines, date=date,
                                           invoice_no=p.get('invoice_no', '').strip(),
                                           paid=_dec(p.get('paid') or 0, ZERO), note=p.get('note', '').strip(),
                                           by=request.user)
            messages.success(request, f'انسجلت الفاتورة بـ {pur.total:,.0f} ل.س ودخلت المواد على {branch.name}.')
            return redirect('dash:purchases', rid=r.id)
        except ValidationError as e:
            _fail(request, e)
    return render(request, 'dashboard/stock_purchase_form.html', _ctx(
        request, 'stock', tab='purchases', ingredients=ings, suppliers=r.suppliers.all(), rows=range(8),
        today=timezone.localdate(), post=request.POST or None))


# ---------- counts ----------

@restaurant_view
def counts(request):
    r = request.restaurant
    branch = _branch_of(request)
    ings = list(r.ingredients.filter(is_active=True))
    if request.method == 'POST':
        counted = {}
        for i in ings:
            v = request.POST.get(f'c_{i.id}', '').strip()
            if v != '':
                q = _dec(v)
                if q is None:
                    messages.error(request, f'«{i.name}»: رقم غلط.')
                    return redirect(f'/dashboard/r/{r.id}/stock/counts?branch={branch.id}')
                counted[i] = q
        try:
            c = services.confirm_count(branch=branch, counted=counted, note=request.POST.get('note', '').strip(),
                                       by=request.user)
            word = 'ناقص' if c.value_diff < 0 else 'زايد'
            messages.success(request, f'انحفظ الجرد. الفرق: {abs(c.value_diff):,.0f} ل.س {word}.' if c.value_diff
                             else 'انحفظ الجرد، كل شي مطابق ✓')
        except ValidationError as e:
            _fail(request, e)
        return redirect(f'/dashboard/r/{r.id}/stock/counts?branch={branch.id}')
    have = services.stock(branch) if branch else {}
    history = r.stock_counts.select_related('branch', 'created_by').prefetch_related('lines__ingredient')[:30]
    return render(request, 'dashboard/stock_counts.html', _ctx(
        request, 'stock', tab='counts', branch=branch, rows=[(i, have.get(i.id, ZERO)) for i in ings],
        history=history))


# ---------- movement log ----------

@restaurant_view
def moves(request):
    r = request.restaurant
    qs = r.stock_moves.select_related('ingredient', 'branch', 'order', 'by')
    g = request.GET
    if g.get('branch', '').isdigit():
        qs = qs.filter(branch_id=g['branch'])
    if g.get('ingredient', '').isdigit():
        qs = qs.filter(ingredient_id=g['ingredient'])
    if g.get('kind') in Move.Kind.values:
        qs = qs.filter(kind=g['kind'])
    if g.get('q'):
        qs = qs.filter(Q(note__icontains=g['q']) | Q(ingredient__name__icontains=g['q']))
    return render(request, 'dashboard/stock_moves.html', _ctx(
        request, 'stock', tab='moves', moves=qs[:300], kinds=Move.Kind.choices, ingredients=r.ingredients.all(),
        f=g))
