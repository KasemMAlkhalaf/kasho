from django.db import transaction
from rest_framework import serializers

from .models import Category, Item, ItemSize, Modifier, ModifierGroup


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'sort_order', 'is_active', 'updated_at']
        read_only_fields = ['id', 'updated_at']


class ModifierSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = Modifier
        fields = ['id', 'name', 'price', 'is_active', 'sort_order']


class ModifierGroupSerializer(serializers.ModelSerializer):
    """A group with its options, edited together. Options sent with an `id`
    are updated, without one are added, and missing ones are removed."""

    modifiers = ModifierSerializer(many=True, required=False)

    class Meta:
        model = ModifierGroup
        fields = ['id', 'name', 'min_select', 'max_select', 'modifiers', 'updated_at']
        read_only_fields = ['id', 'updated_at']

    def validate(self, attrs):
        lo = attrs.get('min_select', getattr(self.instance, 'min_select', 0))
        hi = attrs.get('max_select', getattr(self.instance, 'max_select', 1))
        if hi < 1 or lo > hi:
            raise serializers.ValidationError('أقل اختيار يجب ألا يتجاوز أكثر اختيار، وأكثر اختيار 1 على الأقل.')
        return attrs

    @transaction.atomic
    def create(self, validated):
        mods = validated.pop('modifiers', [])
        group = ModifierGroup.objects.create(restaurant=self.context['restaurant'], **validated)
        for i, m in enumerate(mods):
            m.pop('id', None)
            m.setdefault('sort_order', i)
            Modifier.objects.create(group=group, **m)
        return group

    @transaction.atomic
    def update(self, group, validated):
        mods = validated.pop('modifiers', None)
        for k, v in validated.items():
            setattr(group, k, v)
        group.save()
        if mods is not None:
            existing = {m.id: m for m in group.modifiers.all()}
            keep = set()
            for i, data in enumerate(mods):
                mid = data.pop('id', None)
                data.setdefault('sort_order', i)
                if mid in existing:
                    obj = existing[mid]
                    for k, v in data.items():
                        setattr(obj, k, v)
                    obj.save()
                    keep.add(mid)
                else:
                    keep.add(Modifier.objects.create(group=group, **data).id)
            group.modifiers.exclude(id__in=keep).delete()
        return group


class ItemSizeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ItemSize
        fields = ['id', 'name', 'price', 'sort_order']
        read_only_fields = ['id']


class ItemSerializer(serializers.ModelSerializer):
    """An item with its sizes (replaced as a whole when sent)."""

    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.none())
    modifier_groups = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=ModifierGroup.objects.none()
    )
    sizes = ItemSizeSerializer(many=True, required=False)

    class Meta:
        model = Item
        fields = [
            'id', 'category', 'name', 'description', 'image', 'price', 'is_active', 'is_available', 'sort_order',
            'modifier_groups', 'sizes', 'updated_at',
        ]
        read_only_fields = ['id', 'image', 'updated_at']  # photos go through /items/<id>/image

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        restaurant = self.context.get('restaurant')
        if restaurant is not None:
            self.fields['category'].queryset = restaurant.categories.all()
            self.fields['modifier_groups'].child_relation.queryset = restaurant.modifier_groups.all()

    def validate_sizes(self, sizes):
        names = [s['name'].strip() for s in sizes]
        if len(names) != len(set(names)):
            raise serializers.ValidationError('أسماء الأحجام يجب أن تكون مختلفة.')
        return sizes

    @transaction.atomic
    def create(self, validated):
        sizes = validated.pop('sizes', [])
        groups = validated.pop('modifier_groups', [])
        item = Item.objects.create(restaurant=self.context['restaurant'], **validated)
        item.modifier_groups.set(groups)
        for i, s in enumerate(sizes):
            s.setdefault('sort_order', i)
            ItemSize.objects.create(item=item, **s)
        return item

    @transaction.atomic
    def update(self, item, validated):
        sizes = validated.pop('sizes', None)
        groups = validated.pop('modifier_groups', None)
        for k, v in validated.items():
            setattr(item, k, v)
        item.save()
        if groups is not None:
            item.modifier_groups.set(groups)
        if sizes is not None:
            # Keep a size's id when its name stays, so offline devices'
            # cached menus (and their queued orders) still match.
            existing = {s.name: s for s in item.sizes.all()}
            keep = []
            for i, data in enumerate(sizes):
                data.setdefault('sort_order', i)
                obj = existing.get(data['name'].strip())
                if obj:
                    obj.price, obj.sort_order = data['price'], data['sort_order']
                    obj.save()
                else:
                    obj = ItemSize.objects.create(item=item, **data)
                keep.append(obj.id)
            item.sizes.exclude(id__in=keep).delete()
        return item
