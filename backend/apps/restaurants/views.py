from django.db import transaction
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .access import RestaurantScopedMixin, UserTokenOnly
from .models import Branch, Device, Membership, Restaurant, Role
from .serializers import BranchSerializer, DeviceSerializer, MembershipSerializer, RestaurantSerializer


class MyRestaurantsView(generics.ListCreateAPIView):
    """GET: restaurants I work in. POST: open a new restaurant; I become its
    owner and it gets a first branch."""

    serializer_class = RestaurantSerializer
    permission_classes = [UserTokenOnly]

    def get_queryset(self):
        return Restaurant.objects.filter(
            memberships__user=self.request.user, memberships__is_active=True, is_active=True
        ).order_by('id')

    @transaction.atomic
    def perform_create(self, serializer):
        restaurant = serializer.save()
        Branch.objects.create(restaurant=restaurant, name='الفرع الرئيسي')
        Membership.objects.create(
            restaurant=restaurant, user=self.request.user, display_name=self.request.user.name, role=Role.OWNER
        )


class RestaurantDetailView(RestaurantScopedMixin, generics.RetrieveUpdateAPIView):
    serializer_class = RestaurantSerializer
    http_method_names = ['get', 'patch']

    def get_object(self):
        return self.restaurant


class BranchViewSet(RestaurantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                    mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Branches are deactivated, never deleted (orders will point at them)."""

    serializer_class = BranchSerializer
    http_method_names = ['get', 'post', 'patch']

    def get_queryset(self):
        return self.restaurant.branches.all()

    def perform_create(self, serializer):
        serializer.save(restaurant=self.restaurant)


class StaffViewSet(RestaurantScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                   mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Staff are deactivated, never deleted (their sales stay theirs)."""

    serializer_class = MembershipSerializer
    http_method_names = ['get', 'post', 'patch']

    def get_queryset(self):
        return self.restaurant.memberships.select_related('user').prefetch_related('branches')


class DeviceViewSet(RestaurantScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                    viewsets.GenericViewSet):
    serializer_class = DeviceSerializer

    def get_queryset(self):
        return self.restaurant.devices.select_related('branch')

    def create(self, request, *args, **kwargs):
        """Registers a device. The device key is shown once; the app keeps it."""
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        device, key = Device.register(
            branch=s.validated_data['branch'], name=s.validated_data['name'], created_by=self.membership
        )
        data = DeviceSerializer(device, context=self.get_serializer_context()).data
        data['device_key'] = key
        return Response(data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def deactivate(self, request, *args, **kwargs):
        device = self.get_object()
        device.is_active = False
        device.save(update_fields=['is_active'])
        device.tokens.all().delete()
        return Response(DeviceSerializer(device, context=self.get_serializer_context()).data)
