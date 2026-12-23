#!/bin/sh
# Production container entrypoint for the Django backend.
set -eu

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec "$@"
