from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import ApiToken, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ['id']
    list_display = ['phone', 'name', 'is_active', 'is_staff', 'date_joined']
    search_fields = ['phone', 'name']
    list_filter = ['is_active', 'is_staff']
    fieldsets = [
        (None, {'fields': ['phone', 'name', 'password']}),
        ('الصلاحيات', {'fields': ['is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions']}),
    ]
    add_fieldsets = [(None, {'classes': ['wide'], 'fields': ['phone', 'name', 'password1', 'password2']})]


@admin.register(ApiToken)
class ApiTokenAdmin(admin.ModelAdmin):
    list_display = ['id', 'user', 'membership', 'device', 'created_at', 'expires_at', 'last_used_at']
    readonly_fields = ['key_hash']
    raw_id_fields = ['user', 'membership', 'device']
