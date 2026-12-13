"""Demo warehouse for the fictional restaurant: materials, recipes, a first
purchase, and wages for the staff. Prices are made up."""
from decimal import Decimal as D

from . import services
from .models import Ingredient, ModifierRecipeLine, RecipeLine, Supplier

# name, unit, min stock, bought qty, price per unit
MATERIALS = [
    ('صدر دجاج', 'kg', 3, 15, 60000), ('لحمة غنم', 'kg', 2, 8, 140000), ('فروج كامل', 'pc', 4, 12, 55000),
    ('خبز', 'pc', 40, 200, 500), ('حمص حب', 'kg', 2, 10, 18000), ('طحينة', 'kg', 1, 5, 45000),
    ('باذنجان', 'kg', 2, 6, 8000), ('خضرة مشكلة', 'kg', 3, 10, 10000), ('برغل ناعم', 'kg', 1, 4, 12000),
    ('بطاطا', 'kg', 5, 20, 6000), ('ثوم', 'kg', 0.5, 2, 30000), ('مخلل', 'kg', 1, 4, 15000),
    ('برتقال', 'kg', 5, 20, 9000), ('ليمون', 'kg', 2, 8, 12000), ('بن', 'kg', 0.5, 2, 180000),
    ('شاي', 'kg', 0.3, 1, 90000), ('سكر', 'kg', 2, 10, 11000), ('زيت قلي', 'l', 3, 10, 22000),
]

RECIPES = {
    'شيش طاووق': [('صدر دجاج', 0.25), ('خبز', 2), ('ثوم', 0.01)],
    'كباب حلبي': [('لحمة غنم', 0.22), ('خبز', 2), ('خضرة مشكلة', 0.05)],
    'فروج مشوي': [('فروج كامل', 1), ('ثوم', 0.03), ('بطاطا', 0.2), ('خبز', 2)],
    'شاورما دجاج': [('صدر دجاج', 0.12), ('خبز', 1), ('ثوم', 0.01), ('مخلل', 0.02)],
    'شاورما لحمة': [('لحمة غنم', 0.1), ('خبز', 1), ('خضرة مشكلة', 0.03)],
    'فلافل': [('حمص حب', 0.08), ('خبز', 1), ('زيت قلي', 0.03), ('طحينة', 0.02)],
    'حمص': [('حمص حب', 0.12), ('طحينة', 0.04), ('ليمون', 0.02)],
    'متبل': [('باذنجان', 0.3), ('طحينة', 0.04)],
    'فتوش': [('خضرة مشكلة', 0.25), ('خبز', 1), ('ليمون', 0.02)],
    'تبولة': [('خضرة مشكلة', 0.2), ('برغل ناعم', 0.03), ('ليمون', 0.03)],
    'ليموناضة بالنعناع': [('ليمون', 0.15), ('سكر', 0.03)],
    'قهوة عربية': [('بن', 0.01)],
    'شاي': [('شاي', 0.004), ('سكر', 0.015)],
}
SIZED = {'عصير برتقال': {'وسط': 0.4, 'كبير': 0.6}}
ADDONS = {'ثوم زيادة': ('ثوم', 0.02), 'بطاطا': ('بطاطا', 0.15), 'مخلل': ('مخلل', 0.04)}
WAGES = {'سامر': ('monthly', 1800000), 'رامي': ('daily', 60000), 'أبو خالد': ('hourly', 9000)}


def demo_stock(branch):
    r = branch.restaurant
    if r.ingredients.exists():
        return
    ing = {n: Ingredient.objects.create(restaurant=r, name=n, unit=u, min_stock=D(str(m)))
           for n, u, m, _, _ in MATERIALS}
    for item in r.items.prefetch_related('sizes'):
        for n, q in RECIPES.get(item.name, []):
            RecipeLine.objects.create(item=item, ingredient=ing[n], qty=D(str(q)))
        for size in item.sizes.all():
            q = SIZED.get(item.name, {}).get(size.name)
            if q:
                RecipeLine.objects.create(item=item, size=size, ingredient=ing['برتقال'], qty=D(str(q)))
    from apps.menu.models import Modifier
    for m in Modifier.objects.filter(group__restaurant=r, name__in=ADDONS):
        n, q = ADDONS[m.name]
        ModifierRecipeLine.objects.create(modifier=m, ingredient=ing[n], qty=D(str(q)))
    sup = Supplier.objects.create(restaurant=r, name='سوق الهال - أبو أحمد', phone='0933111222')
    lines = [(ing[n], D(str(q)), D(str(p))) for n, _, _, q, p in MATERIALS]
    p = services.record_purchase(restaurant=r, branch=branch, supplier=sup, lines=lines, invoice_no='1')
    p.paid = (p.total * D('0.7')).quantize(D('1000'))
    p.save(update_fields=['paid'])

    from apps.payroll.models import PayProfile
    for m in r.memberships.filter(display_name__in=WAGES):
        t, rate = WAGES[m.display_name]
        PayProfile.objects.update_or_create(membership=m, defaults={'pay_type': t, 'rate': D(rate)})
