#!/bin/sh
# Exporte d'un coup les trajets termines un jour donne, par exemple : get_day 2026-12-17
# Le DAG lit ce fichier lorsqu'il est lance avec la configuration {"day": "2026-12-17"}.
set -eu

day="$1"
year_offset=$(($(echo "${day}" | cut -c1-4)-${DATA_YEAR}))

PGPASSWORD=${POSTGRES_PASSWORD} psql \
-v ON_ERROR_STOP=1 \
-h ${POSTGRES_HOST} \
-d ${POSTGRES_DATABASE} \
-U ${POSTGRES_USERNAME} \
<<-EOSQL
  \copy (SELECT pickup_datetime + INTERVAL '${year_offset} YEARS' AS pickup_datetime, dropoff_datetime + INTERVAL '${year_offset} YEARS' AS dropoff_datetime, pickup_locationid, dropoff_locationid, trip_distance FROM triprecords WHERE dropoff_datetime >= DATE '${day}' - INTERVAL '${year_offset} YEARS' AND dropoff_datetime < DATE '${day}' + INTERVAL '1 DAY' - INTERVAL '${year_offset} YEARS') TO '/data/day-${day}.csv' WITH CSV HEADER;
EOSQL
