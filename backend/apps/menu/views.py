from django.db.models import Max, Prefetch
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.restaurants.access import RestaurantScopedMixin

from .images import BadImage, clear_item_image, set_item_image
from .models import Category, Item, Modifier, ModifierGroup
from .serializers import CategorySerializer, ItemSerializer, ModifierGroupSerializer


class CategoryViewSet(RestaurantScopedMixin, viewsets.ModelViewSet):
    serializer_class = CategorySerializer

    def get_queryset(self):
        return self.restaurant.categories.all()

    def perform_create(self, serializer):
        serializer.save(restaurant=self.restaurant)

    def destroy(self, request, *args, **kwargs):
        category = self.get_object()
        if category.items.exists():
            return Response({'detail': 'لا يمكن حذف قسم فيه أصناف. انقل الأصناف أو أخفِ القسم.'}, status=400)
        return super().destroy(request, *args, **kwargs)


class ModifierGroupViewSet(RestaurantScopedMixin, viewsets.ModelViewSet):
    serializer_class = ModifierGroupSerializer

    def get_queryset(self):
        return self.restaurant.modifier_groups.prefetch_related('modifiers')


class ItemViewSet(RestaurantScopedMixin, viewsets.ModelViewSet):
    """Items can be deleted while there are no orders; later phases will
    switch this to hiding (is_active=false) once orders reference items."""

    serializer_class = ItemSerializer

    def get_queryset(self):
        qs = self.restaurant.items.prefetch_related('sizes', 'modifier_groups')
        category = self.request.query_params.get('category')
        return qs.filter(category_id=category) if category else qs

    @action(detail=True, methods=['post', 'delete'], parser_classes=[MultiPartParser, FormParser])
    def image(self, request, *args, **kwargs):
        """POST multipart `image` sets the photo (shrunk to a small JPEG); DELETE removes it."""
        item = self.get_object()
        if request.method == 'DELETE':
            clear_item_image(item)
        else:
            upload = request.FILES.get('image')
            if upload is None:
                raise ValidationError({'image': 'اختار صورة.'})
            try:
                set_item_image(item, upload)
            except BadImage as e:
                raise ValidationError({'image': str(e)})
        return Response(ItemSerializer(item, context=self.get_serializer_context()).data)


def menu_payload(r, request):
    """The whole active menu of restaurant `r`. Used by the devices (to keep
    offline) and by the customers' page."""
    stamps = [
        Category.objects.filter(restaurant=r).aggregate(m=Max('updated_at'))['m'],
        Item.objects.filter(restaurant=r).aggregate(m=Max('updated_at'))['m'],
        ModifierGroup.objects.filter(restaurant=r).aggregate(m=Max('updated_at'))['m'],
    ]
    stamps = [s for s in stamps if s]
    version = max(stamps).isoformat() if stamps else None

    items = Item.objects.filter(restaurant=r, is_active=True).prefetch_related('sizes', 'modifier_groups')
    categories = r.categories.filter(is_active=True).prefetch_related(Prefetch('items', queryset=items))
    groups = r.modifier_groups.prefetch_related(
        Prefetch('modifiers', queryset=Modifier.objects.filter(is_active=True))
    )
    ctx = {'restaurant': r, 'request': request}
    return {
        'restaurant': {'id': r.id, 'name': r.name, 'currency': r.currency, 'usd_rate': str(r.usd_rate)},
        'version': version,
        'categories': [
            {**CategorySerializer(c, context=ctx).data,
             'items': ItemSerializer(c.items.all(), many=True, context=ctx).data}
            for c in categories
        ],
        'modifier_groups': ModifierGroupSerializer(groups, many=True, context=ctx).data,
    }


class MenuView(RestaurantScopedMixin, APIView):
    """The whole active menu in one response, for the devices to keep
    offline. `version` changes whenever anything in the menu changes."""

    def get(self, request, restaurant_pk):
        return Response(menu_payload(self.restaurant, request))
