#!/bin/sh
# Exporte les trajets termines pendant une periode, debut inclus et fin exclue :
#   get_period 2026-12-18T00:00:00 2026-12-18T10:55:00
# Le DAG lit ce fichier lorsqu'il est lance avec la configuration {"start": ..., "end": ...}.
set -eu

start="$1"
end="$2"
year_offset=$(($(echo "${start}" | cut -c1-4)-${DATA_YEAR}))
output_filename="period-$(echo "${start}-${end}" | tr -d ':').csv"

PGPASSWORD=${POSTGRES_PASSWORD} psql \
-v ON_ERROR_STOP=1 \
-h ${POSTGRES_HOST} \
-d ${POSTGRES_DATABASE} \
-U ${POSTGRES_USERNAME} \
<<-EOSQL
  \copy (SELECT pickup_datetime + INTERVAL '${year_offset} YEARS' AS pickup_datetime, dropoff_datetime + INTERVAL '${year_offset} YEARS' AS dropoff_datetime, pickup_locationid, dropoff_locationid, trip_distance FROM triprecords WHERE dropoff_datetime >= TIMESTAMP '${start}' - INTERVAL '${year_offset} YEARS' AND dropoff_datetime < TIMESTAMP '${end}' - INTERVAL '${year_offset} YEARS') TO '/data/${output_filename}' WITH CSV HEADER;
EOSQL
