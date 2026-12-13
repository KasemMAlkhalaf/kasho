"""Item photos. Whatever is uploaded (a phone photo can be 5 MB) is turned
into one small JPEG, at most 800 px, so menus load quickly on slow
connections. The file name carries a hash, so a new photo is a new URL and
no device keeps showing the old one."""
import hashlib
from io import BytesIO

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD = 10 * 1024 * 1024
MAX_SIDE = 800


class BadImage(ValueError):
    pass


def set_item_image(item, upload):
    if upload.size > MAX_UPLOAD:
        raise BadImage('الصورة أكبر من 10 ميغا.')
    try:
        img = Image.open(upload)
        img = ImageOps.exif_transpose(img)  # phone photos come sideways otherwise
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise BadImage('هالملف مو صورة، جرّب JPG أو PNG.')
    if img.mode in ('RGBA', 'LA', 'P'):
        img = img.convert('RGBA')
        bg = Image.new('RGB', img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert('RGB')
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    out = BytesIO()
    img.save(out, 'JPEG', quality=82, optimize=True, progressive=True)
    data = out.getvalue()
    name = f'{item.restaurant_id}/{item.id}-{hashlib.sha256(data).hexdigest()[:10]}.jpg'
    clear_item_image(item, save=False)
    item.image.save(name, ContentFile(data), save=False)
    item.save(update_fields=['image', 'updated_at'])


def clear_item_image(item, save=True):
    if item.image:
        item.image.delete(save=False)
        item.image = None
    if save:
        item.save(update_fields=['image', 'updated_at'])
