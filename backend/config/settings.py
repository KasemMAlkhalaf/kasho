"""Kasho backend settings. Everything secret or deployment-specific comes from
environment variables; the defaults are for local development only."""
import os
import sys
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ('1', 'true', 'yes')


DEBUG = env_bool('DJANGO_DEBUG', False)  # local runs set DJANGO_DEBUG=1
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError('DJANGO_SECRET_KEY must be set when DEBUG is off.')
    SECRET_KEY = 'dev-only-insecure-key-do-not-use-in-production'

ALLOWED_HOSTS = [h for h in os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h]
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',') if o]
# The web build of the app and the dashboards call the API from another origin.
# Tokens travel in the Authorization header, not cookies, so no credentials.
CORS_ALLOWED_ORIGINS = [o for o in os.environ.get('DJANGO_CORS_ORIGINS', '').split(',') if o]
CORS_ALLOW_ALL_ORIGINS = DEBUG and not CORS_ALLOWED_ORIGINS
CORS_URLS_REGEX = r'^/api/.*$'
CORS_ALLOW_HEADERS = ['authorization', 'content-type', 'x-device-key', 'accept']

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'corsheaders',
    'apps.accounts',
    'apps.restaurants',
    'apps.menu',
    'apps.orders',
    'apps.dashboard',
    'apps.billing',
    'apps.floors',
    'apps.inventory',
    'apps.payroll',
    'apps.online',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# PostgreSQL in production (DATABASE_URL); SQLite for quick local runs and tests.
DATABASES = {
    'default': dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=60
    )
}

AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'ar'
LANGUAGES = [('ar', 'العربية'), ('en', 'English')]
TIME_ZONE = 'Asia/Damascus'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'
                    if not DEBUG else 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
# Item photos. In production put MEDIA_ROOT on a volume; Django serves it when
# DEBUG is on or KASHO_SERVE_MEDIA=1 (fine for a small install), otherwise the web server must.
MEDIA_URL = '/media/'
MEDIA_ROOT = Path(os.environ.get('KASHO_MEDIA_ROOT', BASE_DIR / 'media'))
SERVE_MEDIA = DEBUG or env_bool('KASHO_SERVE_MEDIA', False)

# The cashier app's web build, served by this server at /pos/ (the public
# demo). Unset locally: the app runs from `flutter run` or its own server.
if os.environ.get('KASHO_WEBROOT'):
    WHITENOISE_ROOT = os.environ['KASHO_WEBROOT']
    WHITENOISE_INDEX_FILE = True
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

LOGIN_URL = '/dashboard/login'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14

# Subscriptions: free days for a new restaurant, and days it keeps working after cover ends.
KASHO_TRIAL_DAYS = int(os.environ.get('KASHO_TRIAL_DAYS', 14))
KASHO_GRACE_DAYS = int(os.environ.get('KASHO_GRACE_DAYS', 5))

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['apps.accounts.auth.ApiTokenAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_THROTTLE_RATES': {'login': '10/min', 'pin': '20/min', 'sync': '120/min',
                               'public': '120/min', 'public_order': '10/min'},
    'UNAUTHENTICATED_USER': None,
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

if len(sys.argv) > 1 and sys.argv[1] == 'test':
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']  # fast tests only

# Teryaq Bank (customers pay from their wallet). Each restaurant puts its own
# merchant key in the dashboard; this is only where the bank lives.
TERYAQ_BANK_URL = os.environ.get('TERYAQ_BANK_URL', 'http://localhost:8200')
TERYAQ_BANK_TIMEOUT = int(os.environ.get('TERYAQ_BANK_TIMEOUT', '8'))
TERYAQ_PAYMENT_TTL_MINUTES = int(os.environ.get('TERYAQ_PAYMENT_TTL_MINUTES', '15'))
# The public address of this server, for the webhook URL shown to owners and the table QR codes.
KASHO_PUBLIC_URL = os.environ.get('KASHO_PUBLIC_URL', '')
# Public demo: the login page shows the demo account.
KASHO_DEMO = env_bool('KASHO_DEMO', False)
