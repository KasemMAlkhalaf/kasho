"""Attendance and the monthly pay sheet."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import ZERO, Adjustment, Attendance, Payout, PayProfile, PayType

FORGOTTEN_AFTER = timedelta(hours=18)  # an open check-in older than this was a forgotten check-out
MAX_SHIFT_HOURS = Decimal('16')       # one record never counts for more than this


def month_bounds(month):
    """month = first day → (start, end) as aware datetimes, local time."""
    nxt = (month + timedelta(days=32)).replace(day=1)
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(month, time.min), tz),
            timezone.make_aware(datetime.combine(nxt, time.min), tz))


def profile(membership):
    return PayProfile.objects.filter(membership=membership).first() or PayProfile(membership=membership)


@transaction.atomic
def check_in_out(membership, device=None, at=None):
    """Toggles: checks in, or checks out of the open record. Returns (record, 'in'|'out')."""
    at = at or timezone.now()
    open_rec = (Attendance.objects.select_for_update()
                .filter(membership=membership, check_out__isnull=True).order_by('-check_in').first())
    if open_rec and at - open_rec.check_in < FORGOTTEN_AFTER:
        open_rec.check_out = at
        open_rec.save(update_fields=['check_out'])
        return open_rec, 'out'
    rec = Attendance.objects.create(restaurant_id=membership.restaurant_id, membership=membership,
                                    branch=device.branch if device else None, device=device, check_in=at)
    return rec, 'in'


def is_checked_in(membership):
    rec = Attendance.objects.filter(membership=membership, check_out__isnull=True).order_by('-check_in').first()
    return rec if rec and timezone.now() - rec.check_in < FORGOTTEN_AFTER else None


def sheet_row(membership, month):
    """What one employee earned in a month (or what they were paid, if done)."""
    paid = Payout.objects.filter(membership=membership, month=month).first()
    start, end = month_bounds(month)
    recs = list(Attendance.objects.filter(membership=membership, check_in__gte=start, check_in__lt=end))
    days = len({timezone.localtime(r.check_in).date() for r in recs})
    hours = sum((min(r.hours, MAX_SHIFT_HOURS) for r in recs if r.hours is not None), ZERO)
    open_count = sum(1 for r in recs if r.check_out is None and timezone.now() - r.check_in >= FORGOTTEN_AFTER)
    p = profile(membership)
    base = {
        PayType.MONTHLY: p.rate,
        PayType.DAILY: p.rate * days,
        PayType.HOURLY: (p.rate * hours).quantize(Decimal('1')),
    }.get(p.pay_type, ZERO)
    adj = {r['kind']: r['t'] for r in Adjustment.objects.filter(
        membership=membership, date__gte=month, date__lt=end.date()).values('kind').annotate(t=Sum('amount'))}
    bonuses, deductions, advances = (adj.get(k, ZERO) for k in ('bonus', 'deduction', 'advance'))
    row = {
        'm': membership, 'pay_type': p.pay_type, 'pay_label': PayType(p.pay_type).label, 'rate': p.rate,
        'days': days, 'hours': hours, 'base': base, 'bonuses': bonuses, 'deductions': deductions,
        'advances': advances, 'net': base + bonuses - deductions - advances, 'open': open_count, 'payout': paid,
    }
    if paid:  # what was handed over stays as it was
        row.update(pay_type=paid.pay_type, pay_label=PayType(paid.pay_type).label, rate=paid.rate, days=paid.days,
                   hours=paid.hours, base=paid.base, bonuses=paid.bonuses, deductions=paid.deductions,
                   advances=paid.advances, net=paid.net)
    return row


def sheet(restaurant, month):
    """Everyone with a wage, or who came in or got money that month."""
    start, end = month_bounds(month)
    ids = set(PayProfile.objects.filter(membership__restaurant=restaurant, membership__is_active=True)
              .exclude(pay_type=PayType.NONE).values_list('membership_id', flat=True))
    ids |= set(Attendance.objects.filter(restaurant=restaurant, check_in__gte=start, check_in__lt=end)
               .values_list('membership_id', flat=True))
    ids |= set(Adjustment.objects.filter(restaurant=restaurant, date__gte=month, date__lt=end.date())
               .values_list('membership_id', flat=True))
    ids |= set(Payout.objects.filter(restaurant=restaurant, month=month).values_list('membership_id', flat=True))
    members = restaurant.memberships.filter(id__in=ids).order_by('display_name')
    return [sheet_row(m, month) for m in members]


@transaction.atomic
def pay(membership, month, by=None):
    row = sheet_row(membership, month)
    if row['payout']:
        return row['payout']
    return Payout.objects.create(
        restaurant_id=membership.restaurant_id, membership=membership, month=month, pay_type=row['pay_type'],
        rate=row['rate'], days=row['days'], hours=row['hours'], base=row['base'], bonuses=row['bonuses'],
        deductions=row['deductions'], advances=row['advances'], net=row['net'], by=by)
