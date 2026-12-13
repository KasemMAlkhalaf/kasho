from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve
from django.views.generic import RedirectView
from rest_framework.routers import SimpleRouter

from apps.accounts.views import LoginView, LogoutView, MeView, PinLoginView
from apps.floors import views as floors
from apps.online import pages as online_pages
from apps.online import views as online
from apps.payroll.views import AttendanceView
from apps.orders.sync import DeviceStatusView, SyncOrdersView
from apps.orders.views import OrderViewSet, ShiftViewSet
from apps.menu.views import CategoryViewSet, ItemViewSet, MenuView, ModifierGroupViewSet
from apps.restaurants.views import (
    BranchViewSet, DeviceViewSet, MyRestaurantsView, RestaurantDetailView, StaffViewSet,
)

admin.site.site_header = 'كاشو · الإدارة'
admin.site.site_title = 'كاشو'

router = SimpleRouter(trailing_slash=False)
router.register('branches', BranchViewSet, basename='branch')
router.register('staff', StaffViewSet, basename='staff')
router.register('devices', DeviceViewSet, basename='device')
router.register('categories', CategoryViewSet, basename='category')
router.register('items', ItemViewSet, basename='item')
router.register('modifier-groups', ModifierGroupViewSet, basename='modifier-group')
router.register('orders', OrderViewSet, basename='order')
router.register('shifts', ShiftViewSet, basename='shift')

R = 'api/restaurants/<int:restaurant_pk>'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('dashboard/', include('apps.dashboard.urls')),
    path('platform/', include('apps.billing.urls')),
    path('', RedirectView.as_view(url='/dashboard/', permanent=False)),
    path('api/auth/login', LoginView.as_view(), name='login'),
    path('api/auth/pin', PinLoginView.as_view(), name='pin-login'),
    path('api/auth/logout', LogoutView.as_view(), name='logout'),
    path('api/me', MeView.as_view(), name='me'),
    path('api/device/status', DeviceStatusView.as_view(), name='device-status'),
    path('api/device/sync/orders', SyncOrdersView.as_view(), name='sync-orders'),
    path('api/device/attendance', AttendanceView.as_view(), name='attendance'),
    path('api/restaurants', MyRestaurantsView.as_view(), name='my-restaurants'),
    path(R, RestaurantDetailView.as_view(), name='restaurant-detail'),
    path(f'{R}/menu', MenuView.as_view(), name='menu'),
    path(f'{R}/floors', floors.FloorsView.as_view(), name='floors'),
    path(f'{R}/floors/<int:pk>', floors.FloorView.as_view(), name='floor'),
    path(f'{R}/floors/<int:pk>/layout', floors.LayoutView.as_view(), name='floor-layout'),
    path(f'{R}/tables/status', floors.TableStatusView.as_view(), name='table-status'),
    path(f'{R}/tables/<int:pk>', floors.TableView.as_view(), name='table'),
    path(f'{R}/tables/<int:pk>/pay', floors.TablePayView.as_view(), name='table-pay'),
    path(f'{R}/tables/<int:pk>/move', floors.TableMoveView.as_view(), name='table-move'),
    path(f'{R}/customer-orders', online.CustomerOrders.as_view(), name='customer-orders'),
    path(f'{R}/customer-orders/<int:pk>/<str:action>', online.CustomerOrderDecide.as_view(), name='customer-order-decide'),
    path(f'{R}/orders/<int:pk>/teryaq', online.TeryaqStart.as_view(), {'what': 'orders'}, name='order-teryaq'),
    path(f'{R}/tables/<int:pk>/teryaq', online.TeryaqStart.as_view(), {'what': 'tables'}, name='table-teryaq'),
    path(f'{R}/teryaq/<str:intent>', online.TeryaqState.as_view(), name='teryaq-state'),
    path(f'{R}/teryaq/<str:intent>/cancel', online.TeryaqState.as_view(), name='teryaq-cancel'),
    path(f'{R}/', include(router.urls)),
    # customers
    path('api/public/r/<slug:slug>', online.RestaurantPage.as_view(), name='public-restaurant'),
    path('api/public/r/<slug:slug>/orders', online.PlaceOrder.as_view(), name='public-place'),
    path('api/public/t/<str:qr>', online.TablePage.as_view(), name='public-table'),
    path('api/public/t/<str:qr>/orders', online.PlaceOrder.as_view(), name='public-table-place'),
    path('api/public/t/<str:qr>/bill/pay', online.TableBillPay.as_view(), name='public-bill-pay'),
    path('api/public/t/<str:qr>/bill/pay/<str:intent>', online.TableBillPayState.as_view(), name='public-bill-state'),
    path('api/public/orders/<str:token>', online.TrackOrder.as_view(), name='public-track'),
    path('api/public/orders/<str:token>/pay', online.RetryPay.as_view(), name='public-retry-pay'),
    path('api/public/qr.svg', online.qr_svg, name='public-qr'),
    path('api/online/teryaq/webhook/<int:restaurant_id>', online.Webhook.as_view(), name='teryaq-webhook'),
    path('m/<slug:slug>', online_pages.customer_page, {'mode': 'restaurant'}, name='customer-restaurant'),
    path('t/<str:qr>', online_pages.customer_page, {'mode': 'table'}, name='customer-table'),
    path('o/<str:token>', online_pages.customer_page, {'mode': 'order'}, name='customer-order'),
    path('customer.webmanifest', online_pages.manifest, name='customer-manifest'),
]

if settings.SERVE_MEDIA:
    def media(request, path):
        return serve(request, path, document_root=settings.MEDIA_ROOT)  # read per request, not at import

    urlpatterns += [re_path(r'^media/(?P<path>.*)$', media)]
