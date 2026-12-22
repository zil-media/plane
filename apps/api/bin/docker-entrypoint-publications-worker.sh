#!/bin/bash
set -e

python manage.py wait_for_db
# Wait for migrations
python manage.py wait_for_migrations
# Only the sends to Metricool (PUBLICATIONS_QUEUE, the same value the API and the workers get): two at
# a time, since each one may be converting a video.
exec celery -A plane worker -l info -Q "${PUBLICATIONS_QUEUE:?set PUBLICATIONS_QUEUE}" -c 2 -n publications@%h
