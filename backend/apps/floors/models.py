"""The building plan of each branch: floors (الطوابق), and on each floor the
tables and the fixed things that help staff recognise the room (walls, the
counter, doors, plants). Positions are in plan units on a 1200×800 floor;
the app scales them to the screen."""
import secrets

from django.db import models

from apps.restaurants.models import Branch

PLAN_W, PLAN_H = 1200, 800


class Floor(models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='floors')
    name = models.CharField('اسم الطابق', max_length=60)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'طابق'
        verbose_name_plural = 'الطوابق'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f'{self.branch} · {self.name}'


class Table(models.Model):
    class Kind(models.TextChoices):
        TABLE = 'table', 'طاولة'
        WALL = 'wall', 'حيط'
        COUNTER = 'counter', 'كاونتر'
        DOOR = 'door', 'باب'
        PLANT = 'plant', 'زرع'

    class Shape(models.TextChoices):
        RECT = 'rect', 'مربعة'
        ROUND = 'round', 'مدوّرة'

    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name='tables')
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TABLE)
    name = models.CharField('الاسم', max_length=20, blank=True)
    seats = models.PositiveSmallIntegerField('عدد الكراسي', default=4)
    shape = models.CharField(max_length=10, choices=Shape.choices, default=Shape.RECT)
    x = models.IntegerField(default=0)
    y = models.IntegerField(default=0)
    w = models.PositiveIntegerField(default=100)
    h = models.PositiveIntegerField(default=100)
    qr_token = models.CharField(max_length=24, unique=True, null=True, blank=True, editable=False,
                                help_text="In the table's QR link; hard to guess, so nobody orders to a table from home")

    class Meta:
        verbose_name = 'طاولة'
        verbose_name_plural = 'الطاولات'
        ordering = ['id']

    def __str__(self):
        return self.name or self.get_kind_display()

    def save(self, *args, **kwargs):
        if self.kind == self.Kind.TABLE and not self.qr_token:
            self.qr_token = secrets.token_urlsafe(12)
        super().save(*args, **kwargs)

    @property
    def is_table(self):
        return self.kind == self.Kind.TABLE
