#!/bin/bash

set -eux

# Create database and read-only user expected by taxi_fileserver
psql -v ON_ERROR_STOP=1 <<-EOSQL
  CREATE DATABASE tlctriprecords;
  CREATE USER taxi WITH PASSWORD 'ridetlc';
EOSQL

# Create table
psql -v ON_ERROR_STOP=1 tlctriprecords <<-EOSQL
  CREATE TABLE IF NOT EXISTS triprecords (
    pickup_datetime    TIMESTAMP,
    dropoff_datetime   TIMESTAMP,
    pickup_locationid  INTEGER,
    dropoff_locationid INTEGER,
    trip_distance      FLOAT8
  );
EOSQL

# Load data
# taxi_fileserver only publishes the rides of today's date shifted back to 2019, so only the
# current month is needed. The previous and next months cover the first hour of a month and a
# collection that runs past midnight at the end of a month.
# TAXI_MONTHS overrides this choice, for example TAXI_MONTHS="01 02 03 11".
if [ -z "${TAXI_MONTHS:-}" ]; then
  current_month=$(date +%-m)
  TAXI_MONTHS=""
  for delta in -1 0 1; do
    month=$(( (current_month - 1 + delta + 12) % 12 + 1 ))
    TAXI_MONTHS="${TAXI_MONTHS} $(printf '%02d' "${month}")"
  done
fi

parquet=/tmp/tripdata.parquet
csv=/tmp/tripdata.csv

for month in ${TAXI_MONTHS}; do
  url="https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2019-${month}.parquet"
  wget -q "${url}" -O "${parquet}"

  # Keep about 1 ride out of 8 to limit disk usage, as citibike_db does
  /opt/duckdb/bin/python -c "
import duckdb
duckdb.sql('''
  COPY (
    SELECT
      tpep_pickup_datetime  AS pickup_datetime,
      tpep_dropoff_datetime AS dropoff_datetime,
      PULocationID          AS pickup_locationid,
      DOLocationID          AS dropoff_locationid,
      trip_distance
    FROM read_parquet('${parquet}') TABLESAMPLE 12.5 PERCENT (bernoulli, 42)
    WHERE trip_distance > 0
  ) TO '${csv}' (HEADER)
''')
"

  psql -v ON_ERROR_STOP=1 tlctriprecords <<-EOSQL
    COPY triprecords FROM '${csv}' DELIMITER ',' CSV HEADER;
EOSQL

  rm -f "${parquet}" "${csv}"
done

# Create indices and grant read access
psql -v ON_ERROR_STOP=1 tlctriprecords <<-EOSQL
  CREATE INDEX ON triprecords(pickup_datetime);
  CREATE INDEX ON triprecords(dropoff_datetime);
  CREATE INDEX ON triprecords(pickup_locationid);
  CREATE INDEX ON triprecords(dropoff_locationid);
  GRANT SELECT ON triprecords TO taxi;
EOSQL
