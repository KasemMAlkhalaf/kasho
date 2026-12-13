from django.contrib import admin

from .models import Event, Payment, Plan, Subscription


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ['name', 'price_usd', 'max_branches', 'max_devices', 'is_active', 'sort_order']


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ['restaurant', 'plan', 'trial_ends', 'paid_until', 'suspended']
    list_filter = ['plan', 'suspended']
    search_fields = ['restaurant__name']


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ['restaurant', 'amount', 'currency', 'months', 'paid_on', 'voided']
    list_filter = ['currency', 'voided']


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ['restaurant', 'kind', 'text', 'by', 'at']
    list_filter = ['kind']
