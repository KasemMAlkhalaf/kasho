from django.urls import path

from . import online_views, payroll_views, stock_views, views

app_name = 'dash'
R = 'r/<int:rid>/'

urlpatterns = [
    path('', views.home, name='home'),
    path('login', views.login_view, name='login'),
    path('logout', views.logout_view, name='logout'),
    path(R, views.overview, name='overview'),
    path(R + 'orders', views.orders, name='orders'),
    path(R + 'shifts', views.shifts, name='shifts'),
    path(R + 'menu', views.menu, name='menu'),
    path(R + 'menu/categories/new', views.category_save, name='category_new'),
    path(R + 'menu/categories/<int:cid>', views.category_save, name='category_save'),
    path(R + 'menu/items/new', views.item_edit, name='item_new'),
    path(R + 'menu/items/<int:iid>', views.item_edit, name='item_edit'),
    path(R + 'menu/items/<int:iid>/toggle', views.item_toggle, name='item_toggle'),
    path(R + 'menu/items/<int:iid>/delete', views.item_delete, name='item_delete'),
    path(R + 'menu/groups/new', views.group_edit, name='group_new'),
    path(R + 'menu/groups/<int:gid>', views.group_edit, name='group_edit'),
    path(R + 'staff', views.staff, name='staff'),
    path(R + 'staff/new', views.staff_edit, name='staff_new'),
    path(R + 'staff/<int:mid>', views.staff_edit, name='staff_edit'),
    path(R + 'devices', views.devices, name='devices'),
    path(R + 'devices/<int:did>/deactivate', views.device_deactivate, name='device_deactivate'),
    path(R + 'settings', views.settings_view, name='settings'),
    path(R + 'online', online_views.online, name='online'),
    path(R + 'online/qr', online_views.online_qr, name='online_qr'),
    path(R + 'online/qr/<int:tid>/reset', online_views.online_qr_reset, name='online_qr_reset'),
    path(R + 'online/orders', online_views.online_orders, name='online_orders'),
    path(R + 'stock', stock_views.stock, name='stock'),
    path(R + 'stock/do', stock_views.stock_action, name='stock_action'),
    path(R + 'stock/materials', stock_views.materials, name='materials'),
    path(R + 'stock/recipes', stock_views.recipes, name='recipes'),
    path(R + 'stock/recipes/<int:iid>', stock_views.recipe_edit, name='recipe_edit'),
    path(R + 'stock/recipes/addons', stock_views.modifier_recipes, name='modifier_recipes'),
    path(R + 'stock/purchases', stock_views.purchases, name='purchases'),
    path(R + 'stock/purchases/new', stock_views.purchase_new, name='purchase_new'),
    path(R + 'stock/counts', stock_views.counts, name='counts'),
    path(R + 'stock/moves', stock_views.moves, name='moves'),
    path(R + 'payroll', payroll_views.payroll, name='payroll'),
    path(R + 'payroll/do', payroll_views.payroll_action, name='payroll_action'),
    path(R + 'attendance', payroll_views.attendance, name='attendance'),
    path(R + 'attendance/do', payroll_views.attendance_action, name='attendance_action'),
]
