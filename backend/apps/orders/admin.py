from django.contrib import admin

from .models import Order, OrderLine, Payment, Shift


class LineInline(admin.TabularInline):
    model = OrderLine
    extra = 0
    readonly_fields = ['item', 'name', 'size_name', 'modifiers', 'unit_price', 'qty', 'line_total', 'note']


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    readonly_fields = ['method', 'currency', 'amount', 'rate', 'amount_syp', 'shift', 'created_by', 'created_at']


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ['number', 'business_date', 'restaurant', 'branch', 'type', 'status', 'total', 'created_at']
    list_filter = ['status', 'type', 'business_date']
    inlines = [LineInline, PaymentInline]


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ['id', 'restaurant', 'branch', 'opened_by', 'opened_at', 'closed_at']
