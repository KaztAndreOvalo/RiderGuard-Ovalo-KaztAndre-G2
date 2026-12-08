#!/usr/bin/env bash
# Build script for Render (Build Command: ./build.sh)
# Runs on every deploy with the service's environment variables available.
# Exit on error
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

# Demo data: test accounts for each role, sample reference rates and trips.
if [[ "$SEED_DEMO" == "true" ]]; then
  python manage.py seed_demo
fi

# Free instances have no shell: create a personal admin here (reads DJANGO_SUPERUSER_* variables).
# "|| true" lets later deploys skip an admin that already exists.
if [[ -n "$DJANGO_SUPERUSER_USERNAME" ]]; then
  python manage.py createsuperuser --noinput || true
fi
