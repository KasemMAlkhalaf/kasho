import re

from django.core.exceptions import ValidationError

_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')


def normalize_phone(raw: str) -> str:
    """Syrian mobile numbers to +9639XXXXXXXX. Accepts 09…, 9…, 00963…, +963…,
    spaces, dashes and Arabic-Indic digits. Other numbers are kept as +digits."""
    if raw is None:
        raise ValidationError('رقم الهاتف مطلوب.')
    s = re.sub(r'[\s\-()]', '', str(raw).translate(_DIGITS))
    if s.startswith('00'):
        s = '+' + s[2:]
    if re.fullmatch(r'09\d{8}', s):
        return '+963' + s[1:]
    if re.fullmatch(r'9\d{8}', s):
        return '+963' + s
    if re.fullmatch(r'\+?963\d{9}', s):
        return '+' + s.lstrip('+')
    if re.fullmatch(r'\+\d{8,15}', s):
        return s
    raise ValidationError('رقم الهاتف غير صحيح.')
