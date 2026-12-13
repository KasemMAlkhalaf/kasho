"""Attendance (owners and managers) and the monthly pay sheet (owners only:
it shows everyone's wage)."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.payroll import services
from apps.payroll.models import Adjustment, Attendance, Payout
from apps.restaurants.models import Role

from .views import _ctx, restaurant_view


def owner_only(fn):
    @wraps(fn)
    def inner(request, *args, **kwargs):
        if request.membership.role != Role.OWNER:
            raise Http404
        return fn(request, *args, **kwargs)
    return inner


def _month(request):
    v = request.GET.get('month') or request.POST.get('month') or ''
    try:
        return datetime.strptime(v, '%Y-%m').date()
    except ValueError:
        return timezone.localdate().replace(day=1)


def _back(request, name, month):
    return redirect(f'/dashboard/r/{request.restaurant.id}/{name}?month={month:%Y-%m}')


def _dt(v):
    """<input type=datetime-local> → aware datetime, or None."""
    try:
        return timezone.make_aware(datetime.strptime(v, '%Y-%m-%dT%H:%M'))
    except (ValueError, TypeError):
        return None


@restaurant_view
@owner_only
def payroll(request):
    r = request.restaurant
    month = _month(request)
    rows = services.sheet(r, month)
    totals = {k: sum((x[k] for x in rows), Decimal('0')) for k in ('base', 'bonuses', 'deductions', 'advances', 'net')}
    paid = sum((x['net'] for x in rows if x['payout']), Decimal('0'))
    _, end = services.month_bounds(month)
    adjustments = (r.pay_adjustments.filter(date__gte=month, date__lt=end.date())
                   .select_related('membership', 'by'))
    return render(request, 'dashboard/payroll.html', _ctx(
        request, 'payroll', tab='payroll', month=month, rows=rows, totals=totals, paid=paid,
        adjustments=adjustments, kinds=Adjustment.Kind.choices,
        people=r.memberships.filter(is_active=True).order_by('display_name'), today=timezone.localdate()))


@restaurant_view
@owner_only
@require_POST
def payroll_action(request):
    r = request.restaurant
    month = _month(request)
    p = request.POST
    do = p.get('do')
    m = get_object_or_404(r.memberships, pk=p.get('membership')) if p.get('membership') else None
    if do == 'pay' and m:
        out = services.pay(m, month, by=request.user)
        messages.success(request, f'انسجل راتب {m.display_name}: {out.net:,.0f} ل.س.')
    elif do == 'unpay' and m:
        Payout.objects.filter(membership=m, month=month).delete()
        messages.success(request, f'انلغى دفع راتب {m.display_name}، رجعت الأرقام تنحسب من جديد.')
    elif do == 'adjust' and m:
        try:
            amount = Decimal(p.get('amount', '').replace(',', ''))
        except InvalidOperation:
            amount = None
        date = p.get('date') or str(timezone.localdate())
        if not amount or amount <= 0 or p.get('kind') not in Adjustment.Kind.values:
            messages.error(request, 'اكتب المبلغ واختار النوع.')
        elif Payout.objects.filter(membership=m, month=datetime.strptime(date[:7], '%Y-%m').date()).exists():
            messages.error(request, f'راتب {m.display_name} لهالشهر مدفوع. ألغِ الدفع أول.')
        else:
            a = Adjustment.objects.create(restaurant=r, membership=m, kind=p['kind'], amount=amount, date=date,
                                          note=p.get('note', '').strip(), by=request.user)
            messages.success(request, f'انسجلت {a.get_kind_display()} لـ {m.display_name}.')
    elif do == 'delete_adjust':
        a = get_object_or_404(r.pay_adjustments, pk=p.get('adjustment'))
        if Payout.objects.filter(membership=a.membership, month=a.date.replace(day=1)).exists():
            messages.error(request, 'راتب هالشهر مدفوع. ألغِ الدفع أول.')
        else:
            a.delete()
            messages.success(request, 'انحذفت.')
    return _back(request, 'payroll', month)


@restaurant_view
def attendance(request):
    r = request.restaurant
    month = _month(request)
    start, end = services.month_bounds(month)
    qs = r.attendance.filter(check_in__gte=start, check_in__lt=end).select_related('membership', 'branch', 'edited_by')
    who = request.GET.get('m')
    if who and who.isdigit():
        qs = qs.filter(membership_id=who)
    now = timezone.now()
    records = list(qs)
    for a in records:
        a.forgot = a.check_out is None and now - a.check_in >= services.FORGOTTEN_AFTER
    now_in = [a for a in r.attendance.filter(check_out__isnull=True).select_related('membership')
              if now - a.check_in < services.FORGOTTEN_AFTER]
    return render(request, 'dashboard/attendance.html', _ctx(
        request, 'payroll', tab='attendance', month=month, records=records, now_in=now_in, who=who,
        people=r.memberships.filter(is_active=True).order_by('display_name')))


@restaurant_view
@require_POST
def attendance_action(request):
    r = request.restaurant
    month = _month(request)
    p = request.POST
    if p.get('do') == 'add':
        m = get_object_or_404(r.memberships, pk=p.get('membership'))
        cin, cout = _dt(p.get('check_in')), _dt(p.get('check_out'))
        if not cin or (cout and cout <= cin):
            messages.error(request, 'وقت الحضور لازم يكون قبل الانصراف.')
        else:
            Attendance.objects.create(restaurant=r, membership=m, check_in=cin, check_out=cout,
                                      note=p.get('note', '').strip() or 'إدخال يدوي', edited_by=request.user)
            messages.success(request, f'انضاف دوام لـ {m.display_name}.')
    else:
        a = get_object_or_404(r.attendance, pk=p.get('id'))
        if p.get('do') == 'delete':
            a.delete()
            messages.success(request, 'انحذف السجل.')
        else:
            cin, cout = _dt(p.get('check_in')), _dt(p.get('check_out'))
            if not cin or (cout and cout <= cin):
                messages.error(request, 'وقت الحضور لازم يكون قبل الانصراف.')
            else:
                a.check_in, a.check_out, a.note, a.edited_by = cin, cout, p.get('note', '').strip(), request.user
                a.save()
                messages.success(request, 'انحفظ التعديل.')
    who = p.get('m')
    return redirect(f'/dashboard/r/{r.id}/attendance?month={month:%Y-%m}' + (f'&m={who}' if who else ''))

