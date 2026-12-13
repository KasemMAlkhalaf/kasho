"""The customers' web app: one page that works from the restaurant's link
(/m/<slug>), a table's QR (/t/<qr>) and an order's tracking link (/o/<token>).
It installs on the phone's home screen (web manifest)."""
from django.http import JsonResponse
from django.shortcuts import render
from django.templatetags.static import static


def customer_page(request, mode, slug=None, qr=None, token=None):
    return render(request, 'online/customer.html', {'mode': mode, 'key': slug or qr or token})


def manifest(request):
    start = request.GET.get('start', '/')
    if not start.startswith(('/m/', '/t/')):
        start = '/'
    return JsonResponse({
        'name': 'كاشو · اطلب', 'short_name': 'اطلب', 'lang': 'ar', 'dir': 'rtl', 'start_url': start,
        'display': 'standalone', 'background_color': '#F2EFEA', 'theme_color': '#141416',
        'icons': [{'src': static('online/icon-192.png'), 'sizes': '192x192', 'type': 'image/png'},
                  {'src': static('online/icon-512.png'), 'sizes': '512x512', 'type': 'image/png'}],
    }, content_type='application/manifest+json')
