from django.contrib import admin

from .models import Floor, Table


class TableInline(admin.TabularInline):
    model = Table
    extra = 0


@admin.register(Floor)
class FloorAdmin(admin.ModelAdmin):
    list_display = ['name', 'branch', 'sort_order']
    inlines = [TableInline]
