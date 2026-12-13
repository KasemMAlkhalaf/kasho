from django.contrib import admin

from .models import Branch, Device, Membership, Restaurant


class BranchInline(admin.TabularInline):
    model = Branch
    extra = 0


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'phone', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name', 'phone']
    inlines = [BranchInline]


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ['id', 'display_name', 'role', 'restaurant', 'user', 'is_active']
    list_filter = ['role', 'is_active']
    search_fields = ['display_name', 'restaurant__name', 'user__phone']
    exclude = ['pin_hash']
    raw_id_fields = ['user']


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'restaurant', 'branch', 'is_active', 'last_seen_at']
    list_filter = ['is_active']
    exclude = ['key_hash']
