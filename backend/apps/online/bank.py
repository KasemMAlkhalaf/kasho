"""Teryaq Bank merchant API client. Each restaurant is a merchant there
with its own API key, so the money lands in the restaurant's merchant
wallet. Amounts: Kasho keeps SYP with 2 decimals, the bank wants integer
minor units of the same (old) pound, so 45,000.00 ل.س = 4,500,000 minor.

The HTTP call goes through `transport` so tests can put a fake bank there."""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from decimal import Decimal

from django.conf import settings


class BankError(Exception):
    """The bank refused or couldn't be reached. The message is Arabic, for people."""

    def __init__(self, message, status=None, code=None):
        super().__init__(message)
        self.status, self.code = status, code


def to_minor(amount):
    return int((Decimal(amount) * 100).quantize(Decimal('1')))


def from_minor(minor):
    return (Decimal(int(minor)) / 100).quantize(Decimal('0.01'))


def http_transport(method, url, headers, body):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=settings.TERYAQ_BANK_TIMEOUT) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'{}')
        except ValueError:
            return e.code, {}


transport = http_transport


def _send(api_key, method, path, body=None, idempotency_key=None):
    if not api_key:
        raise BankError('الدفع بترياق بنك مو مفعّل عند المطعم.')
    headers = {'Authorization': f'Bearer {api_key}', 'Accept': 'application/json', 'Content-Type': 'application/json'}
    if idempotency_key:
        headers['Idempotency-Key'] = idempotency_key
    url = settings.TERYAQ_BANK_URL.rstrip('/') + '/api/v1/merchant-api/' + path.lstrip('/')
    try:
        status, payload = transport(method, url, headers, body)
    except (OSError, urllib.error.URLError):
        raise BankError('ما قدرنا نوصل لترياق بنك. جرّب بعد شوي أو ادفع بالمطعم.', status=503)
    if status >= 300:
        err = (payload or {}).get('error') or {}
        if status == 401:
            raise BankError('مفتاح ترياق بنك تبع المطعم غلط أو انلغى.', status, err.get('code'))
        raise BankError(err.get('message') or 'رفض ترياق بنك العملية.', status, err.get('code'))
    return (payload or {}).get('data', payload)


def create_payment(api_key, *, amount, reference, description, idempotency_key, metadata=None):
    return _send(api_key, 'POST', 'payments', {
        'amount_minor': to_minor(amount),
        'reference': reference[:64],
        'description': description[:140],
        'expires_in_minutes': settings.TERYAQ_PAYMENT_TTL_MINUTES,
        'metadata': {k: str(v) for k, v in (metadata or {}).items()},  # the bank takes strings only
    }, idempotency_key)


def get_payment(api_key, intent_id):
    return _send(api_key, 'GET', f'payments/{intent_id}')


def cancel_payment(api_key, intent_id):
    return _send(api_key, 'POST', f'payments/{intent_id}/cancel', {})


def refund(api_key, intent_id, amount, reason, idempotency_key):
    return _send(api_key, 'POST', f'payments/{intent_id}/refunds',
                 {'amount_minor': to_minor(amount), 'reason': reason[:255]}, idempotency_key)


def verify_signature(header, body: bytes, secret, tolerance=300):
    """`Teryaq-Signature: t={unix},v1={hex}`, hex = HMAC-SHA256(secret, "{t}.{body}")."""
    if not header or not secret:
        return False
    try:
        parts = dict(p.split('=', 1) for p in header.split(','))
        t, sig = int(parts['t']), parts['v1']
    except (ValueError, KeyError):
        return False
    if abs(time.time() - t) > tolerance:
        return False
    want = hmac.new(secret.encode(), f'{t}.'.encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)


def sign(body: bytes, secret, t=None):
    """What the bank sends; used by the tests and the local fake bank."""
    t = int(t or time.time())
    return f't={t},v1=' + hmac.new(secret.encode(), f'{t}.'.encode() + body, hashlib.sha256).hexdigest()


def ping(api_key):
    """Checks the key works (lists nothing in particular)."""
    return _send(api_key, 'GET', 'payments?reference=kasho-check')
