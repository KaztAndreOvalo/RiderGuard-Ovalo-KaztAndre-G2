#!/usr/bin/env bash
# Build script for Render (Build Command: ./build.sh)
# Exit on error
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

# Free instances have no shell: create the admin here (reads DJANGO_SUPERUSER_* variables)
if [[ -n "$DJANGO_SUPERUSER_USERNAME" ]]; then
  python manage.py createsuperuser --noinput || true
fi
