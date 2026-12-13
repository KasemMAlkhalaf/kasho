"""The restaurant owner's web dashboard (owners and managers).

Server-rendered pages with a normal session login. Every form goes through
the same DRF serializers as the API, so a rule (unique PIN, last owner,
same-restaurant menu links…) lives in one place."""
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from rest_framework.exceptions import ValidationError

from apps.accounts.phone import normalize_phone
from apps.menu.images import BadImage, clear_item_image, set_item_image
from apps.menu.serializers import CategorySerializer, ItemSerializer, ModifierGroupSerializer
from apps.orders.models import Order, business_date
from apps.payroll.models import PayProfile, PayType
from apps.restaurants.models import MANAGER_ROLES, Device, Membership, Restaurant, Role
from apps.restaurants.serializers import BranchSerializer, DeviceSerializer, MembershipSerializer, RestaurantSerializer

from apps.billing.models import subscription_of

from .reports import Report, compare_today, parse_range

LOGIN_LIMIT = 10  # attempts per 10 minutes per IP


def _ip(request):
    return request.META.get('REMOTE_ADDR', '')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('dash:home')
    error = None
    if request.method == 'POST':
        key = f'dash-login:{_ip(request)}'
        tries = cache.get(key, 0)
        if tries >= LOGIN_LIMIT:
            error = 'محاولات كثيرة. جرّب بعد 10 دقائق.'
        else:
            try:
                phone = normalize_phone(request.POST.get('phone', ''))
            except DjangoValidationError:
                phone = None
            user = phone and authenticate(request, phone=phone, password=request.POST.get('password', ''))
            if user:
                cache.delete(key)
                login(request, user)
                nxt = request.GET.get('next', '')
                return redirect(nxt if nxt.startswith(('/dashboard/', '/platform/')) else 'dash:home')
            cache.set(key, tries + 1, 600)
            error = 'رقم الهاتف أو كلمة المرور غير صحيحة.'
    return render(request, 'dashboard/login.html', {'error': error, 'demo': settings.KASHO_DEMO})


@require_POST
def logout_view(request):
    logout(request)
    return redirect('dash:login')


def _managed(user):
    return (Membership.objects.select_related('restaurant')
            .filter(user=user, is_active=True, restaurant__is_active=True, role__in=MANAGER_ROLES))


@login_required
def home(request):
    ms = list(_managed(request.user))
    if request.user.is_staff and not ms:
        return redirect('plat:home')  # the Kasho team's own page
    if len(ms) == 1 and not request.user.is_staff:
        return redirect('dash:overview', rid=ms[0].restaurant_id)
    return render(request, 'dashboard/pick.html', {'memberships': ms})


def restaurant_view(fn):
    """Owners and managers only; anyone else gets a 404 for the restaurant."""

    @login_required
    @wraps(fn)
    def inner(request, rid, *args, **kwargs):
        m = _managed(request.user).filter(restaurant_id=rid).first()
        if m is None:
            if request.user.is_staff and Restaurant.objects.filter(pk=rid).exists():
                # The Kasho team account isn't a member: say so instead of a bare 404.
                messages.error(request, 'أنت داخل بحساب فريق كاشو. لوحة المطعم (المنيو، الموظفين…) بتفتح بحساب '
                                        'صاحب المطعم: اطلع وادخل برقمو.')
                return redirect('plat:restaurant', rid=rid)
            raise Http404
        request.membership, request.restaurant = m, m.restaurant
        return fn(request, *args, **kwargs)

    return inner


def _ctx(request, section, **extra):
    r = request.restaurant
    return {'r': r, 'me': request.membership, 'section': section, 'branches': r.branches.all(),
            'others': _managed(request.user).exclude(restaurant=r), 'sub': subscription_of(r), **extra}


def _sctx(request):
    return {'restaurant': request.restaurant, 'membership': request.membership}


def _errors(e):
    """DRF errors → list of Arabic messages for the page."""
    detail = e.detail if isinstance(e, ValidationError) else e
    out = []
    if isinstance(detail, dict):
        for v in detail.values():
            out += _errors(v)
    elif isinstance(detail, list):
        for v in detail:
            out += _errors(v)
    else:
        out.append(str(detail))
    return out


def _save(request, serializer):
    """is_valid + save; on failure the messages go to the page. Returns the object or None."""
    try:
        serializer.is_valid(raise_exception=True)
        return serializer.save()
    except ValidationError as e:
        for msg in _errors(e):
            messages.error(request, msg)
    return None


def _branch(request):
    b = request.GET.get('branch')
    return int(b) if b and b.isdigit() and request.restaurant.branches.filter(pk=b).exists() else None


# ---------- overview & reports ----------

@restaurant_view
def overview(request):
    r = request.restaurant
    start, end = parse_range(request.GET)
    branch = _branch(request)
    rep = Report(r, start, end, branch)
    return render(request, 'dashboard/overview.html', _ctx(
        request, 'overview', start=start, end=end, branch=branch, kpis=rep.kpis(), daily=rep.daily(),
        hourly=rep.hourly(), top=rep.top_items(), pays=rep.payments(), by_branch=rep.by_branch(),
        by_staff=rep.by_staff(), by_type=rep.by_type(), today=compare_today(r, branch),
        open_shifts=r.shifts.filter(closed_at__isnull=True).select_related('branch', 'opened_by'),
    ))


@restaurant_view
def orders(request):
    r = request.restaurant
    day = request.GET.get('date') or business_date().isoformat()
    qs = (r.orders.filter(business_date=day).select_related('branch', 'created_by')
          .prefetch_related('lines', 'payments').order_by('-created_at'))
    status = request.GET.get('status')
    if status in dict(Order.Status.choices):
        qs = qs.filter(status=status)
    branch = _branch(request)
    if branch:
        qs = qs.filter(branch_id=branch)
    return render(request, 'dashboard/orders.html', _ctx(
        request, 'orders', orders=qs[:500], day=day, status=status, branch=branch,
        statuses=Order.Status.choices))


@restaurant_view
def shifts(request):
    qs = request.restaurant.shifts.select_related('branch', 'opened_by', 'closed_by')[:100]
    rows = []
    for s in qs:
        t = s.totals()
        diff = (s.counted_syp - t['expected_syp']) if s.closed_at and s.counted_syp is not None else None
        diff_usd = (s.counted_usd - t['expected_usd']) if s.closed_at and s.counted_usd is not None else None
        rows.append({'s': s, 't': t, 'diff': diff, 'diff_usd': diff_usd,
                     'late': s.payments.filter(late=True).exists()})
    return render(request, 'dashboard/shifts.html', _ctx(request, 'shifts', rows=rows))


# ---------- menu ----------

@restaurant_view
def menu(request):
    r = request.restaurant
    cats = r.categories.prefetch_related('items__sizes')
    return render(request, 'dashboard/menu.html', _ctx(
        request, 'menu', categories=cats, groups=r.modifier_groups.prefetch_related('modifiers')))


@restaurant_view
@require_POST
def category_save(request, cid=None):
    obj = get_object_or_404(request.restaurant.categories, pk=cid) if cid else None
    data = {'name': request.POST.get('name', '').strip(), 'is_active': request.POST.get('is_active') == 'on' if obj else True}
    if request.POST.get('sort_order', '').isdigit():
        data['sort_order'] = int(request.POST['sort_order'])
    s = CategorySerializer(obj, data=data, partial=obj is not None, context=_sctx(request))
    if obj is None:
        try:
            s.is_valid(raise_exception=True)
            s.save(restaurant=request.restaurant)
            messages.success(request, 'انضاف القسم.')
        except ValidationError as e:
            for m in _errors(e):
                messages.error(request, m)
    elif _save(request, s):
        messages.success(request, 'انحفظ القسم.')
    return redirect('dash:menu', rid=request.restaurant.id)


def _item_data(post):
    sizes = []
    for name, price in zip(post.getlist('size_name'), post.getlist('size_price')):
        if name.strip():
            sizes.append({'name': name.strip(), 'price': price.replace(',', '') or '0'})
    return {
        'name': post.get('name', '').strip(),
        'description': post.get('description', '').strip(),
        'category': post.get('category'),
        'price': (post.get('price') or '0').replace(',', ''),
        'is_active': post.get('is_active') == 'on',
        'is_available': post.get('is_available') == 'on',
        'modifier_groups': [g for g in post.getlist('modifier_groups') if g],
        'sizes': sizes,
    }


@restaurant_view
def item_edit(request, iid=None):
    r = request.restaurant
    item = get_object_or_404(r.items.prefetch_related('sizes', 'modifier_groups'), pk=iid) if iid else None
    if request.method == 'POST':
        s = ItemSerializer(item, data=_item_data(request.POST), context=_sctx(request))
        saved = _save(request, s)
        if saved:
            try:
                if request.FILES.get('image'):
                    set_item_image(saved, request.FILES['image'])
                elif request.POST.get('remove_image') == 'on':
                    clear_item_image(saved)
            except BadImage as e:
                messages.error(request, f'انحفظ الصنف بس الصورة لا: {e}')
                return redirect('dash:item_edit', rid=r.id, iid=saved.id)
            messages.success(request, 'انحفظ الصنف.')
            return redirect('dash:menu', rid=r.id)
    return render(request, 'dashboard/item_form.html', _ctx(
        request, 'menu', item=item, post=request.POST if request.method == 'POST' else None,
        categories=r.categories.all(), groups=r.modifier_groups.all(),
        chosen={g.id for g in item.modifier_groups.all()} if item else set(),
        sizes=list(item.sizes.all()) if item else [],
        default_category=request.GET.get('category')))


@restaurant_view
@require_POST
def item_toggle(request, iid):
    """Quick switch from the menu list: available now / sold out."""
    item = get_object_or_404(request.restaurant.items, pk=iid)
    item.is_available = not item.is_available
    item.save(update_fields=['is_available', 'updated_at'])
    return redirect(f'/dashboard/r/{request.restaurant.id}/menu#cat-{item.category_id}')


@restaurant_view
@require_POST
def item_delete(request, iid):
    item = get_object_or_404(request.restaurant.items, pk=iid)
    item.delete()  # old orders keep their own copy of the name and price
    messages.success(request, f'انحذف «{item.name}».')
    return redirect('dash:menu', rid=request.restaurant.id)


def _parse_modifiers(text):
    """One option per line: «اسم» or «اسم = سعر»."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, _, price = line.partition('=')
        out.append({'name': name.strip(), 'price': (price.strip().replace(',', '') or '0')})
    return out


@restaurant_view
def group_edit(request, gid=None):
    r = request.restaurant
    group = get_object_or_404(r.modifier_groups.prefetch_related('modifiers'), pk=gid) if gid else None
    if request.method == 'POST':
        mods = _parse_modifiers(request.POST.get('modifiers', ''))
        if group:  # keep ids of options whose name stays, so devices' cached menus still match
            ids = {m.name: m.id for m in group.modifiers.all()}
            for m in mods:
                if m['name'] in ids:
                    m['id'] = ids[m['name']]
        data = {'name': request.POST.get('name', '').strip(), 'min_select': request.POST.get('min_select') or 0,
                'max_select': request.POST.get('max_select') or 1, 'modifiers': mods}
        if _save(request, ModifierGroupSerializer(group, data=data, context=_sctx(request))):
            messages.success(request, 'انحفظت المجموعة.')
            return redirect('dash:menu', rid=r.id)
    text = '\n'.join(f'{m.name} = {m.price:.0f}' if m.price else m.name for m in group.modifiers.all()) if group else ''
    return render(request, 'dashboard/group_form.html', _ctx(
        request, 'menu', group=group, text=request.POST.get('modifiers', text), post=request.POST or None))


# ---------- staff & devices ----------

@restaurant_view
def staff(request):
    r = request.restaurant
    return render(request, 'dashboard/staff.html', _ctx(
        request, 'staff', staff=r.memberships.select_related('user').prefetch_related('branches').order_by('-is_active', 'role', 'id'),
        roles=Role.choices))


@restaurant_view
def staff_edit(request, mid=None):
    r = request.restaurant
    m = get_object_or_404(r.memberships, pk=mid) if mid else None
    if request.method == 'POST':
        p = request.POST
        data = {'display_name': p.get('display_name', '').strip(), 'role': p.get('role'),
                'branches': [b for b in p.getlist('branches') if b], 'is_active': p.get('is_active') == 'on'}
        if p.get('pin'):
            data['pin'] = p['pin'].strip()
        if m is None:
            for k in ('phone', 'password'):
                if p.get(k):
                    data[k] = p[k].strip()
        saved = _save(request, MembershipSerializer(m, data=data, partial=m is not None, context=_sctx(request)))
        if saved:
            if request.membership.role == Role.OWNER and p.get('pay_type') in PayType.values:
                try:
                    rate = Decimal((p.get('pay_rate') or '0').replace(',', ''))
                except InvalidOperation:
                    rate = Decimal('0')
                PayProfile.objects.update_or_create(membership=saved, defaults={
                    'pay_type': p['pay_type'], 'rate': max(rate, Decimal('0'))})
            messages.success(request, 'انحفظ الموظف.')
            return redirect('dash:staff', rid=r.id)
    return render(request, 'dashboard/staff_form.html', _ctx(
        request, 'staff', m=m, roles=Role.choices, post=request.POST or None,
        pay=PayProfile.objects.filter(membership=m).first() if m else None, pay_types=PayType.choices,
        chosen={b.id for b in m.branches.all()} if m else set()))


@restaurant_view
def devices(request):
    r = request.restaurant
    new_key = request.session.pop('new_device_key', None)
    if request.method == 'POST':
        s = DeviceSerializer(data={'name': request.POST.get('name', '').strip() or 'جهاز', 'branch': request.POST.get('branch')},
                             context=_sctx(request))
        try:
            s.is_valid(raise_exception=True)
            _, key = Device.register(branch=s.validated_data['branch'], name=s.validated_data['name'],
                                     created_by=request.membership)
            request.session['new_device_key'] = key
        except ValidationError as e:
            for msg in _errors(e):
                messages.error(request, msg)
        return redirect('dash:devices', rid=r.id)
    return render(request, 'dashboard/devices.html', _ctx(
        request, 'devices', devices=r.devices.select_related('branch').order_by('-is_active', 'id'), new_key=new_key))


@restaurant_view
@require_POST
def device_deactivate(request, did):
    d = get_object_or_404(request.restaurant.devices, pk=did)
    d.is_active = False
    d.save(update_fields=['is_active'])
    d.tokens.all().delete()
    messages.success(request, f'انوقف الجهاز «{d.name}» وطلع كل يلي عليه.')
    return redirect('dash:devices', rid=request.restaurant.id)


# ---------- settings ----------

@restaurant_view
def settings_view(request):
    r = request.restaurant
    if request.method == 'POST':
        what = request.POST.get('form')
        if what == 'restaurant':
            data = {k: request.POST.get(k, '').strip() for k in ('name', 'phone', 'address')}
            data['usd_rate'] = request.POST.get('usd_rate', '').replace(',', '') or '0'
            if _save(request, RestaurantSerializer(r, data=data, partial=True, context=_sctx(request))):
                messages.success(request, 'انحفظت الإعدادات.')
        elif what == 'branch':
            bid = request.POST.get('id')
            b = get_object_or_404(r.branches, pk=bid) if bid else None
            data = {'name': request.POST.get('name', '').strip(), 'address': request.POST.get('address', '').strip(),
                    'is_active': request.POST.get('is_active') == 'on' if b else True}
            s = BranchSerializer(b, data=data, partial=b is not None, context=_sctx(request))
            try:
                s.is_valid(raise_exception=True)
                s.save(**({} if b else {'restaurant': r}))
                messages.success(request, 'انحفظ الفرع.')
            except ValidationError as e:
                for msg in _errors(e):
                    messages.error(request, msg)
        return redirect('dash:settings', rid=r.id)
    return render(request, 'dashboard/settings.html', _ctx(request, 'settings'))

