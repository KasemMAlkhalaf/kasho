# Kasho backend: one container (gunicorn + whitenoise). Used by the public
# demo (deploy/compose.yaml); also a starting point for a real install.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_DEBUG=0 \
    DATABASE_URL=sqlite:////data/db.sqlite3 KASHO_MEDIA_ROOT=/data/media
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn==23.0.0
COPY . .
RUN DJANGO_SECRET_KEY=build python manage.py collectstatic --noinput
# The cashier app's web build (demo only): pre-compressed, whitenoise serves the .gz.
RUN if [ -d webroot ]; then python -m whitenoise.compress -q webroot; fi
EXPOSE 8000
# The demo restaurant is created on first start only (seed_demo refuses to run twice).
CMD ["sh", "-c", "python manage.py migrate --noinput && (python manage.py seed_demo --sales 14 || true) && exec gunicorn config.wsgi -b 0.0.0.0:8000 -w 2 --timeout 60 --access-logfile -"]
