from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.restaurants.models import Restaurant

PRICE = dict(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])


class Category(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='categories')
    name = models.CharField('اسم القسم', max_length=80)
    sort_order = models.PositiveIntegerField('الترتيب', default=0)
    is_active = models.BooleanField('ظاهر', default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'قسم'
        verbose_name_plural = 'أقسام المنيو'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.name


class ModifierGroup(models.Model):
    """A set of add-ons or choices, e.g. "الإضافات" (0..3) or "درجة الاستواء" (exactly 1)."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='modifier_groups')
    name = models.CharField('اسم المجموعة', max_length=80)
    min_select = models.PositiveSmallIntegerField('أقل اختيار', default=0)
    max_select = models.PositiveSmallIntegerField('أكثر اختيار', default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'مجموعة إضافات'
        verbose_name_plural = 'مجموعات الإضافات'
        ordering = ['id']

    def __str__(self):
        return self.name


class Modifier(models.Model):
    group = models.ForeignKey(ModifierGroup, on_delete=models.CASCADE, related_name='modifiers')
    name = models.CharField('الاسم', max_length=80)
    price = models.DecimalField('السعر الإضافي', default=Decimal('0'), **PRICE)
    is_active = models.BooleanField('متوفر', default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.name


class Item(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='items')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='items')
    name = models.CharField('اسم الصنف', max_length=120)
    description = models.CharField('الوصف', max_length=255, blank=True)
    image = models.ImageField('الصورة', upload_to='items/', blank=True)
    price = models.DecimalField('السعر', help_text='يُستعمل إذا لم يكن للصنف أحجام', **PRICE)
    is_active = models.BooleanField('ظاهر', default=True)
    is_available = models.BooleanField('متوفر الآن', default=True)
    sort_order = models.PositiveIntegerField('الترتيب', default=0)
    modifier_groups = models.ManyToManyField(ModifierGroup, blank=True, related_name='items')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'صنف'
        verbose_name_plural = 'الأصناف'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.name


class ItemSize(models.Model):
    """Sizes or variants with their own price, e.g. صغير / وسط / كبير."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='sizes')
    name = models.CharField('الحجم', max_length=60)
    price = models.DecimalField('السعر', **PRICE)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f'{self.item.name} · {self.name}'


@receiver(post_delete, sender=Item)
def _drop_image_file(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)
