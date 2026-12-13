"""Numbers for the owner's dashboard. Everything counts paid orders by
working day (business_date), so a sale at 1 a.m. belongs to the night before."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import ExtractHour
from django.utils import timezone

from apps.orders.models import Order, OrderLine, Payment, business_date

ZERO = Decimal('0')


def parse_range(params, days=14):
    """?from=YYYY-MM-DD&to=YYYY-MM-DD, default the last `days` working days."""
    today = business_date()

    def d(key, default):
        try:
            return date.fromisoformat(params.get(key, ''))
        except ValueError:
            return default

    end = min(d('to', today), today)
    start = d('from', end - timedelta(days=days - 1))
    if start > end:
        start = end
    if (end - start).days > 366:
        start = end - timedelta(days=366)
    return start, end


class Report:
    def __init__(self, restaurant, start, end, branch_id=None):
        self.restaurant, self.start, self.end, self.branch_id = restaurant, start, end, branch_id
        qs = restaurant.orders.filter(business_date__range=(start, end))
        if branch_id:
            qs = qs.filter(branch_id=branch_id)
        self.all = qs
        self.paid = qs.filter(status=Order.Status.PAID)

    def kpis(self):
        a = self.paid.aggregate(sales=Sum('total'), orders=Count('id'), discount=Sum('discount'))
        sales, orders = a['sales'] or ZERO, a['orders']
        days = (self.end - self.start).days + 1
        return {
            'sales': sales,
            'orders': orders,
            'avg_ticket': (sales / orders) if orders else ZERO,
            'discount': a['discount'] or ZERO,
            'cancelled': self.all.filter(status=Order.Status.CANCELLED).count(),
            'open': self.all.filter(status=Order.Status.OPEN).count(),
            'per_day': sales / days,
            'days': days,
        }

    def daily(self):
        rows = {r['business_date']: r for r in
                self.paid.values('business_date').annotate(sales=Sum('total'), orders=Count('id'))}
        out, d = [], self.start
        while d <= self.end:
            r = rows.get(d, {})
            out.append({'date': d.isoformat(), 'short': f'{d.day}/{d.month}', 'sales': float(r.get('sales') or 0),
                        'orders': r.get('orders', 0)})
            d += timedelta(days=1)
        return out

    def hourly(self):
        tz = timezone.get_current_timezone()
        rows = {r['h']: r for r in self.paid.annotate(h=ExtractHour('created_at', tzinfo=tz))
                .values('h').annotate(sales=Sum('total'), orders=Count('id'))}
        return [{'hour': f'{h:02d}:00', 'short': str(h), 'sales': float(rows.get(h, {}).get('sales') or 0), 'orders': rows.get(h, {}).get('orders', 0)}
                for h in range(24)]

    def top_items(self, limit=10):
        rows = (OrderLine.objects.filter(order__in=self.paid).values('name')
                .annotate(qty=Sum('qty'), amount=Sum('line_total')).order_by('-qty', '-amount')[:limit])
        rows = list(rows)
        top = max((r['qty'] for r in rows), default=0) or 1
        return [{'name': r['name'], 'qty': r['qty'], 'amount': float(r['amount']), 'pct': round(100 * r['qty'] / top)}
                for r in rows]

    def payments(self):
        rows = (Payment.objects.filter(order__in=self.paid).values('method', 'currency')
                .annotate(amount=Sum('amount'), amount_syp=Sum('amount_syp')))
        change = self.paid.aggregate(c=Sum('change_due'))['c'] or ZERO
        by = {(r['method'], r['currency']): r for r in rows}
        get = lambda m, c, k='amount': (by.get((m, c)) or {}).get(k) or ZERO  # noqa: E731
        return {
            'cash_syp': get('cash', 'SYP'),
            'cash_usd': get('cash', 'USD'),
            'cash_usd_syp': get('cash', 'USD', 'amount_syp'),
            'card': get('card', 'SYP'),
            'teryaq': get('teryaq', 'SYP'),
            'change': change,
        }

    def by_branch(self):
        return list(self.paid.values('branch__name').annotate(sales=Sum('total'), orders=Count('id')).order_by('-sales'))

    def by_staff(self):
        return list(self.paid.values('created_by__display_name').annotate(sales=Sum('total'), orders=Count('id'))
                    .order_by('-sales'))

    def by_type(self):
        labels = dict(Order.Type.choices)
        return [{'type': labels.get(r['type'], r['type']), 'sales': r['sales'], 'orders': r['orders']}
                for r in self.paid.values('type').annotate(sales=Sum('total'), orders=Count('id')).order_by('-sales')]


def compare_today(restaurant, branch_id=None):
    """Today so far vs the same hour range yesterday isn't knowable from
    business_date alone, so compare full yesterday as the reference."""
    today = business_date()
    qs = restaurant.orders.filter(status=Order.Status.PAID)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    t = qs.filter(business_date=today).aggregate(s=Sum('total'), n=Count('id'))
    y = qs.filter(business_date=today - timedelta(days=1)).aggregate(s=Sum('total'), n=Count('id'))
    return {'today_sales': t['s'] or ZERO, 'today_orders': t['n'], 'yesterday_sales': y['s'] or ZERO,
            'yesterday_orders': y['n']}

