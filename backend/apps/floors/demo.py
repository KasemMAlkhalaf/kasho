"""A made-up two-floor plan for the demo restaurant."""
import secrets

from .models import Floor, Table

T, R = Table.Shape.RECT, Table.Shape.ROUND


def demo_floors(branch):
    if branch.floors.exists():
        return
    ground = Floor.objects.create(branch=branch, name='الصالة الأرضية', sort_order=0)
    rows = [
        ('wall', '', 0, T, 0, 0, 1200, 16), ('wall', '', 0, T, 0, 0, 16, 800), ('wall', '', 0, T, 1184, 0, 16, 800),
        ('wall', '', 0, T, 0, 784, 520, 16), ('wall', '', 0, T, 680, 784, 520, 16),
        ('door', 'المدخل', 0, T, 520, 770, 160, 30),
        ('counter', 'الكاشير', 0, T, 880, 60, 260, 90),
        ('plant', '', 0, R, 40, 720, 50, 50), ('plant', '', 0, R, 1110, 720, 50, 50),
    ]
    for i, (x, y) in enumerate([(80, 80), (260, 80), (440, 80), (620, 80)], 1):
        rows.append(('table', str(i), 4, T, x, y, 120, 100))
    for i, (x, y) in enumerate([(100, 330), (330, 330), (560, 330)], 5):
        rows.append(('table', str(i), 2, R, x, y, 100, 100))
    rows += [('table', '8', 6, T, 820, 300, 220, 110), ('table', '9', 8, T, 820, 500, 300, 120),
             ('table', '10', 4, T, 100, 560, 140, 100), ('table', '11', 4, T, 330, 560, 140, 100)]
    _add(ground, rows)
    roof = Floor.objects.create(branch=branch, name='التراس (الطابق الأول)', sort_order=1)
    rows = [('wall', '', 0, T, 0, 0, 1200, 16), ('wall', '', 0, T, 0, 0, 16, 800), ('wall', '', 0, T, 1184, 0, 16, 800),
            ('door', 'الدرج', 0, T, 40, 30, 120, 30), ('plant', '', 0, R, 1100, 40, 60, 60), ('plant', '', 0, R, 1100, 700, 60, 60),
            ('plant', '', 0, R, 560, 380, 60, 60)]
    for i, (x, y) in enumerate([(120, 160), (360, 160), (720, 160), (960, 160), (120, 520), (360, 520), (720, 520)], 21):
        rows.append(('table', str(i), 4, R, x, y, 120, 120))
    rows.append(('table', '28', 10, T, 900, 480, 220, 220))
    _add(roof, rows)


def _add(floor, rows):
    Table.objects.bulk_create([Table(floor=floor, kind=k, name=n, seats=s, shape=sh, x=x, y=y, w=w, h=h,
                                     qr_token=secrets.token_urlsafe(12) if k == 'table' else None)
                               for k, n, s, sh, x, y, w, h in rows])
