"""Customer ordering in the owner's dashboard: switches, Teryaq Bank key,
the tables' QR codes to print, and the customer orders."""
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from rest_framework.exceptions import ValidationError

from apps.floors.models import Floor, Table
from apps.online import bank, services
from apps.online.models import BankPayment, CustomerOrder, OnlineSettings, settings_for
from apps.restaurants.models import Role

from .views import _ctx, _errors, restaurant_view

SWITCHES = ['app_enabled', 'pickup_enabled', 'delivery_enabled', 'qr_enabled', 'qr_approval', 'qr_bill',
            'pay_at_restaurant', 'teryaq_enabled']


def public_base(request):
    return (settings.KASHO_PUBLIC_URL or request.build_absolute_uri('/')).rstrip('/')


def _money(v):
    try:
        d = Decimal(str(v or '0').replace(',', '').strip())
        return d if d >= 0 else None
    except InvalidOperation:
        return None


def _pending(r):
    return CustomerOrder.objects.filter(restaurant=r, status=CustomerOrder.Status.PENDING).count()


@restaurant_view
def online(request):
    r = request.restaurant
    s = settings_for(r)
    owner = request.membership.role == Role.OWNER
    if request.method == 'POST':
        p = request.POST
        if p.get('do') == 'check':
            try:
                bank.ping(s.teryaq_api_key)
                messages.success(request, 'المفتاح شغال ✓ ترياق بنك ردّ.')
            except bank.BankError as e:
                messages.error(request, str(e))
            return redirect('dash:online', rid=r.id)
        slug = p.get('slug', '').strip().lower()
        fee, minimum = _money(p.get('delivery_fee')), _money(p.get('min_order'))
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{2,39}', slug):
            messages.error(request, 'الرابط: أحرف إنكليزية صغيرة وأرقام وشرطة، من 3 لـ 40.')
        elif OnlineSettings.objects.filter(slug=slug).exclude(pk=s.pk).exists():
            messages.error(request, 'هالرابط مأخوذ، اختار غيرو.')
        elif fee is None or minimum is None:
            messages.error(request, 'أجرة التوصيل وأقل طلب لازم يكونوا أرقام.')
        else:
            s.slug, s.delivery_fee, s.min_order = slug, fee, minimum
            s.message = p.get('message', '').strip()[:200]
            branch = r.branches.filter(pk=p.get('branch') or 0, is_active=True).first()
            s.branch = branch or s.branch
            for k in SWITCHES:
                if k == 'teryaq_enabled' and not owner:
                    continue
                setattr(s, k, p.get(k) == 'on')
            if owner:
                key, secret = p.get('teryaq_api_key', '').strip(), p.get('teryaq_webhook_secret', '').strip()
                if key and '•' not in key:
                    s.teryaq_api_key = key
                if secret and '•' not in secret:
                    s.teryaq_webhook_secret = secret
                if p.get('forget_key') == 'on':
                    s.teryaq_api_key = s.teryaq_webhook_secret = ''
            if s.teryaq_enabled and not s.teryaq_api_key:
                s.teryaq_enabled = False
                messages.error(request, 'حط مفتاح ترياق بنك أول لتشغّل الدفع فيه.')
            if not s.pay_at_restaurant and not s.teryaq_enabled:
                s.pay_at_restaurant = True
                messages.error(request, 'لازم يضل في طريقة دفع وحدة على الأقل، رجّعنا «الدفع بالمطعم».')
            s.save()
            messages.success(request, 'انحفظت الإعدادات.')
        return redirect('dash:online', rid=r.id)
    base = public_base(request)
    pending = _pending(r)
    return render(request, 'dashboard/online.html', _ctx(
        request, 'online', s=s, owner=owner, base=base, link=f'{base}/m/{s.slug}',
        webhook=f'{base}/api/online/teryaq/webhook/{r.id}', bank_url=settings.TERYAQ_BANK_URL,
        masked_key=(s.teryaq_api_key[:8] + '••••••') if s.teryaq_api_key else '',
        masked_secret='••••••' if s.teryaq_webhook_secret else '', pending_n=pending,
        tables=Table.objects.filter(floor__branch__restaurant=r, kind=Table.Kind.TABLE).count()))


@restaurant_view
def online_qr(request):
    r = request.restaurant
    s = settings_for(r)
    base = public_base(request)
    floors = []
    for f in Floor.objects.filter(branch__restaurant=r, branch__is_active=True).select_related('branch'):
        tables = []
        rows = sorted(f.tables.filter(kind=Table.Kind.TABLE),
                      key=lambda t: (0, int(t.name), '') if t.name.isdigit() else (1, 0, t.name))
        for t in rows:
            if not t.qr_token:
                t.save()  # an old table: give it its token
            tables.append((t, f'{base}/t/{t.qr_token}'))
        if tables:
            floors.append((f, tables))
    return render(request, 'dashboard/online_qr.html', _ctx(
        request, 'online', s=s, floors=floors, link=f'{base}/m/{s.slug}', pending_n=_pending(r)))


@restaurant_view
@require_POST
def online_qr_reset(request, tid):
    t = get_object_or_404(Table, pk=tid, floor__branch__restaurant=request.restaurant, kind=Table.Kind.TABLE)
    t.qr_token = None
    t.save()
    messages.success(request, f'تغيّر رمز طاولة {t.name}. اطبع الـ QR الجديد، القديم ما عاد يشتغل.')
    return redirect('dash:online_qr', rid=request.restaurant.id)


@restaurant_view
def online_orders(request):
    r = request.restaurant
    if request.method == 'POST':
        co = get_object_or_404(CustomerOrder, restaurant=r, pk=request.POST.get('id') or 0)
        try:
            if request.POST.get('do') == 'accept':
                co = services.accept(co, request.membership)
                messages.success(request, f'انقبل ودخل عالمطبخ: طلب #{co.order.number}.')
            else:
                services.reject(co, request.membership, request.POST.get('reason', ''))
                messages.success(request, 'انرفض الطلب، والزبون بيشوف السبب.')
        except ValidationError as e:
            for m in _errors(e):
                messages.error(request, m)
        return redirect('dash:online_orders', rid=r.id)
    qs = CustomerOrder.objects.filter(restaurant=r).select_related('table', 'order', 'branch', 'decided_by')
    pays = BankPayment.objects.filter(restaurant=r).select_related('customer_order', 'table')[:50]
    pending = list(qs.filter(status=CustomerOrder.Status.PENDING).order_by('created_at'))
    return render(request, 'dashboard/online_orders.html', _ctx(
        request, 'online', pending=pending, pending_n=len(pending),
        recent=qs.exclude(status=CustomerOrder.Status.PENDING)[:80], pays=pays))
