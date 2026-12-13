from django.urls import path

from . import views

app_name = 'plat'

urlpatterns = [
    path('', views.home, name='home'),
    path('restaurants', views.restaurants, name='restaurants'),
    path('restaurants/new', views.restaurant_new, name='new'),
    path('restaurants/<int:rid>', views.restaurant, name='restaurant'),
    path('restaurants/<int:rid>/do', views.restaurant_action, name='restaurant_action'),
    path('plans', views.plans, name='plans'),
    path('payments', views.payments, name='payments'),
]
