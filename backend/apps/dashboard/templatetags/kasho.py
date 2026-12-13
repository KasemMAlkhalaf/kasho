from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def money(v):
    """45000.00 → 45,000"""
    try:
        return f'{Decimal(v):,.0f}'
    except (InvalidOperation, TypeError, ValueError):
        return v


@register.filter
def usdfmt(v):
    try:
        d = Decimal(v)
    except (InvalidOperation, TypeError, ValueError):
        return v
    return f'{d:,.2f}'.rstrip('0').rstrip('.')


@register.filter
def signed(v):
    try:
        d = Decimal(v)
    except (InvalidOperation, TypeError, ValueError):
        return v
    return ('+' if d > 0 else '') + f'{d:,.0f}'


@register.filter
def absmoney(v):
    try:
        return f'{abs(Decimal(v)):,.0f}'
    except (InvalidOperation, TypeError, ValueError):
        return v


@register.filter
def pillclass(status):
    """Subscription status → pill colour."""
    return {'active': 'ok', 'trial': 'trial', 'overdue': 'warn', 'expired': 'bad', 'suspended': 'bad'}.get(status, '')


@register.filter
def qty(v):
    """1.500 → 1.5 · 2.000 → 2 (quantities of materials)."""
    try:
        d = Decimal(v)
    except (InvalidOperation, TypeError, ValueError):
        return v
    s = f'{d:,.3f}'.rstrip('0').rstrip('.')
    return s if s not in ('-0', '') else '0'


@register.filter
def sub(a, b):
    try:
        return Decimal(a) - Decimal(b)
    except (InvalidOperation, TypeError, ValueError):
        return a
