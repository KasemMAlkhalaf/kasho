from django.contrib import admin

from .models import Category, Item, ItemSize, Modifier, ModifierGroup


class ItemSizeInline(admin.TabularInline):
    model = ItemSize
    extra = 0


class ModifierInline(admin.TabularInline):
    model = Modifier
    extra = 0


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'restaurant', 'sort_order', 'is_active']
    list_filter = ['restaurant']


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'restaurant', 'price', 'is_active', 'is_available']
    list_filter = ['restaurant', 'is_active']
    search_fields = ['name']
    inlines = [ItemSizeInline]


@admin.register(ModifierGroup)
class ModifierGroupAdmin(admin.ModelAdmin):
    list_display = ['name', 'restaurant', 'min_select', 'max_select']
    inlines = [ModifierInline]
