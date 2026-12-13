"""Kasho's own page (/platform/): the Kasho team sees every restaurant,
its subscription and usage, records payments, extends trials, changes plans,
suspends and resumes, and opens accounts for new customers.

Only users with is_staff ("فريق كاشو") get in; everyone else gets a 404."""
from collections import Counter
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.phone import normalize_phone
from apps.orders.models import Order
from apps.restaurants.models import MANAGER_ROLES, Branch, Membership, Restaurant, Role

from .models import Event, Payment, Plan, Status, Subscription, subscription_of, today

User = get_user_model()


def team_only(fn):
    @login_required
    @wraps(fn)
    def inner(request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404
        return fn(request, *args, **kwargs)

    return inner


def _ctx(section, **extra):
    return {'section': section, **extra}


def _subs():
    """Every restaurant with its subscription (creating any that are missing)."""
    for r in Restaurant.objects.filter(subscription__isnull=True):
        subscription_of(r)
    return list(Subscription.objects.select_related('restaurant', 'plan').order_by('restaurant__name'))


def _decimal(v):
    try:
        d = Decimal(str(v).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d >= 0 else None


def _int(v, lo=1, hi=120):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


def _usage(rids):
    """Orders in the last 30 days, last order time, devices seen — per restaurant."""
    since = today() - timedelta(days=29)
    orders = {row['restaurant']: row for row in Order.objects.filter(restaurant__in=rids).values('restaurant').annotate(
        last=Max('created_at'),
        n30=Count('id', filter=Q(business_date__gte=since, status=Order.Status.PAID)),
        sales30=Sum('total', filter=Q(business_date__gte=since, status=Order.Status.PAID)),
    )}
    return orders


# ---------- overview ----------

@team_only
def home(request):
    subs = _subs()
    counts = {str(k): n for k, n in Counter(s.status for s in subs).items()}
    paying = [s for s in subs if s.status in (Status.ACTIVE, Status.OVERDUE) and s.plan]
    mrr = sum((s.plan.price_usd for s in paying), Decimal('0'))
    month_start = today().replace(day=1)
    month_pay = Payment.objects.filter(voided=False, paid_on__gte=month_start)
    received = {row['currency']: row['t'] for row in month_pay.values('currency').annotate(t=Sum('amount'))}
    attention = sorted(
        [s for s in subs if s.status in (Status.OVERDUE, Status.EXPIRED)
         or (s.status in (Status.TRIAL, Status.ACTIVE) and s.days_left <= 7)],
        key=lambda s: s.days_left)
    usage = _usage([s.restaurant_id for s in attention])
    return render(request, 'platform/home.html', _ctx(
        'home', counts=counts, total=len(subs), mrr=mrr, paying=len(paying), received=received, month_start=month_start,
        attention=[(s, usage.get(s.restaurant_id, {})) for s in attention],
        payments=Payment.objects.select_related('restaurant').filter(voided=False)[:8],
        newest=sorted(subs, key=lambda s: s.restaurant.created_at, reverse=True)[:6],
        statuses=Status.choices,
    ))


# ---------- restaurants ----------

@team_only
def restaurants(request):
    subs = _subs()
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()
    counts = {str(k): n for k, n in Counter(s.status for s in subs).items()}
    if status in Status.values:
        subs = [s for s in subs if s.status == status]
    if q:
        digits = q.replace(' ', '').lstrip('+0')  # 0955… and +963955… are the same phone
        if digits.startswith('963'):
            digits = digits[3:]
        cond = Q(name__icontains=q) | Q(memberships__display_name__icontains=q)
        if digits.isdigit():
            cond |= Q(phone__contains=digits) | Q(memberships__user__phone__contains=digits)
        hits = set(Restaurant.objects.filter(cond).values_list('id', flat=True))
        subs = [s for s in subs if s.restaurant_id in hits]
    rids = [s.restaurant_id for s in subs]
    usage = _usage(rids)
    owners = {}
    for m in Membership.objects.filter(restaurant__in=rids, role=Role.OWNER, is_active=True).select_related('user'):
        owners.setdefault(m.restaurant_id, m)
    branches = dict(Branch.objects.filter(restaurant__in=rids, is_active=True).values('restaurant')
                    .annotate(n=Count('id')).values_list('restaurant', 'n'))
    rows = [{'s': s, 'u': usage.get(s.restaurant_id, {}), 'owner': owners.get(s.restaurant_id),
             'branches': branches.get(s.restaurant_id, 0)} for s in subs]
    return render(request, 'platform/restaurants.html', _ctx(
        'restaurants', rows=rows, status=status, q=q, counts=counts, total=sum(counts.values()),
        statuses=Status.choices))


@team_only
def restaurant(request, rid):
    r = get_object_or_404(Restaurant, pk=rid)
    sub = subscription_of(r)
    u = _usage([r.id]).get(r.id, {})
    payments = list(r.billing_payments.select_related('recorded_by').order_by('-id'))
    latest = next((p for p in payments if not p.voided), None)
    return render(request, 'platform/restaurant.html', _ctx(
        'restaurants', r=r, sub=sub, u=u, payments=payments, latest=latest,
        events=r.billing_events.select_related('by')[:40], plans=Plan.objects.all(),
        managers=r.memberships.filter(role__in=MANAGER_ROLES).select_related('user'),
        staff_count=r.memberships.filter(is_active=True).count(),
        branches=r.branches.all(), devices=r.devices.select_related('branch').order_by('-is_active', '-last_seen_at'),
        methods=Payment.Method.choices, month_choices=[1, 2, 3, 6, 12],
        active_devices=r.devices.filter(is_active=True).count(), active_branches=r.branches.filter(is_active=True).count(),
    ))


@team_only
@require_POST
def restaurant_action(request, rid):
    """Every change on the restaurant page: which one is in `do`."""
    r = get_object_or_404(Restaurant, pk=rid)
    sub = subscription_of(r)
    p, by, do = request.POST, request.user, request.POST.get('do')
    back = redirect('plat:restaurant', rid=r.id)

    if do == 'payment':
        months, amount = _int(p.get('months')), _decimal(p.get('amount'))
        currency = p.get('currency') if p.get('currency') in ('USD', 'SYP') else None
        method = p.get('method') if p.get('method') in Payment.Method.values else Payment.Method.CASH
        if not months or amount is None or not currency:
            messages.error(request, 'عبّي عدد الأشهر والمبلغ والعملة صح.')
            return back
        pay = sub.record_payment(months=months, amount=amount, currency=currency, method=method,
                                 note=p.get('note', '').strip()[:255], by=by)
        messages.success(request, f'انسجلت الدفعة. المطعم مغطّى لغاية {pay.period_end:%Y/%m/%d}.')
    elif do == 'void':
        pay = get_object_or_404(r.billing_payments, pk=p.get('payment'), voided=False)
        try:
            sub.void_payment(pay, by=by)
            messages.success(request, 'انلغت الدفعة ورجع تاريخ الاشتراك متل ما كان.')
        except ValueError as e:
            messages.error(request, str(e))
    elif do == 'trial':
        days = _int(p.get('days'), 1, 90)
        if not days:
            messages.error(request, 'عدد الأيام من 1 لـ 90.')
            return back
        sub.extend_trial(days, by=by)
        messages.success(request, f'انمددت التجربة لغاية {sub.trial_ends:%Y/%m/%d}.')
    elif do == 'plan':
        plan = get_object_or_404(Plan, pk=p.get('plan'))
        if plan != sub.plan:
            sub.change_plan(plan, by=by)
            messages.success(request, f'صارت الخطة «{plan.name}».')
    elif do == 'suspend':
        sub.suspend(p.get('reason', '').strip()[:255], by=by)
        messages.success(request, 'انوقف المطعم، وطلع كل الموظفين من الأجهزة.')
    elif do == 'resume':
        sub.resume(by=by)
        messages.success(request, 'رجع المطعم يشتغل.')
    elif do == 'notes':
        sub.notes = p.get('notes', '').strip()
        sub.save(update_fields=['notes'])
        messages.success(request, 'انحفظت الملاحظات.')
    else:
        raise Http404
    return back


@team_only
def restaurant_new(request):
    """Opens an account for a new customer: the restaurant, its first branch,
    its owner (an existing phone account or a new one) and a trial."""
    plans = Plan.objects.filter(is_active=True)
    p = request.POST
    if request.method == 'POST':
        errors = []
        name = p.get('name', '').strip()
        owner_name = p.get('owner_name', '').strip()
        password = p.get('password', '')
        days = _int(p.get('trial_days'), 0, 90)
        plan = plans.filter(pk=p.get('plan')).first()
        phone = None
        try:
            phone = normalize_phone(p.get('owner_phone', ''))
        except ValidationError as e:
            errors += e.messages
        if not name:
            errors.append('اكتب اسم المطعم.')
        if days is None:
            errors.append('أيام التجربة من 0 لـ 90.')
        if plan is None:
            errors.append('اختر الخطة.')
        user = phone and User.objects.filter(phone=phone).first()
        if phone and user is None:
            if not owner_name:
                errors.append('اكتب اسم صاحب المطعم.')
            try:
                validate_password(password)
            except ValidationError as e:
                errors += [f'كلمة المرور: {m}' for m in e.messages]
        if not errors:
            with transaction.atomic():
                if user is None:
                    user = User.objects.create_user(phone, password, name=owner_name)
                r = Restaurant(name=name, phone=p.get('phone', '').strip(), address=p.get('address', '').strip())
                r._skip_trial = True  # the trial below uses the chosen plan and days
                r.save()
                Subscription.start(r, plan=plan, trial_days=days)
                Branch.objects.create(restaurant=r, name='الفرع الرئيسي', address=r.address)
                Membership.objects.create(restaurant=r, user=user, display_name=user.name, role=Role.OWNER)
                Event.log(r, Event.Kind.NOTE, 'فتح الحساب من صفحة كاشو', request.user)
            messages.success(request, f'انفتح حساب «{r.name}». صاحب المطعم بيدخل برقم {user.phone}.')
            return redirect('plat:restaurant', rid=r.id)
        for e in errors:
            messages.error(request, e)
    return render(request, 'platform/new.html', _ctx('new', plans=plans, post=p if request.method == 'POST' else None))


# ---------- plans & payments ----------

@team_only
def plans(request):
    if request.method == 'POST':
        p = request.POST
        plan = get_object_or_404(Plan, pk=p['id']) if p.get('id') else Plan()
        price = _decimal(p.get('price_usd'))
        branches, devices = _int(p.get('max_branches'), 0, 999), _int(p.get('max_devices'), 0, 999)
        if not p.get('name', '').strip() or price is None or branches is None or devices is None:
            messages.error(request, 'عبّي الاسم والسعر وعدد الفروع والأجهزة (0 = بلا حد).')
        else:
            plan.name, plan.price_usd, plan.max_branches, plan.max_devices = p['name'].strip(), price, branches, devices
            plan.is_active = p.get('is_active') == 'on' if plan.pk else True
            if not plan.pk:
                plan.sort_order = (Plan.objects.aggregate(m=Max('sort_order'))['m'] or 0) + 1
            plan.save()
            messages.success(request, f'انحفظت خطة «{plan.name}».')
        return redirect('plat:plans')
    rows = Plan.objects.annotate(n=Count('subscriptions'))
    return render(request, 'platform/plans.html', _ctx('plans', plans=rows))


@team_only
def payments(request):
    month = request.GET.get('month') or today().strftime('%Y-%m')
    try:
        y, m = (int(x) for x in month.split('-'))
        start = today().replace(year=y, month=m, day=1)
    except ValueError:
        start = today().replace(day=1)
        month = start.strftime('%Y-%m')
    end = (start + timedelta(days=32)).replace(day=1)
    qs = Payment.objects.select_related('restaurant', 'recorded_by').filter(paid_on__gte=start, paid_on__lt=end)
    totals = {row['currency']: row['t'] for row in qs.filter(voided=False).values('currency').annotate(t=Sum('amount'))}
    return render(request, 'platform/payments.html', _ctx('payments', payments=qs, month=month, totals=totals))

