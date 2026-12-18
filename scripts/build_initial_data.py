#!/usr/bin/env python3
"""Prépare results/initial-2019-11.json, les données initiales de la page publiée.

Les sources du projet rejouent les trajets de 2019 en temps réel : une heure de trajets demande une
heure de collecte. Ce script lit directement un mois complet des mêmes fichiers, pour que la page
affiche des résultats dès sa mise en ligne. Les collectes d'Airflow s'y ajoutent ensuite.

Il applique les règles du pipeline, sans passer par Airflow :
- le même échantillon que services/citibike_db et services/taxi_db, environ un trajet sur huit ;
- les mêmes zones de taxi pour les stations Citi Bike que dags/nyc_dag.py ;
- la même requête de regroupement que scripts/export_results.py.

Novembre 2019 ne sera rejoué qu'en novembre 2027 : d'ici là, aucun trajet n'est compté deux fois.
Le résultat est enregistré dans le dépôt, le script n'est donc à relancer que pour le modifier.

Usage : pip install duckdb pyshp pyproj shapely, puis python3 scripts/build_initial_data.py
"""
import csv
import json
import pathlib
import tempfile
from datetime import datetime, timezone

from build_map_data import fetch, list_members, load_zones, read_rows
from export_results import CELLS_SQL, MAX_SECONDS, MIN_SECONDS, RESULTS_DIR, ROOT, WEEKDAY_SQL

MONTH = "2019-11"
FIRST_DAY, END = "2019-11-01", "2019-12-01"
TAXI_URL = f"https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{MONTH}.parquet"

RIDE_COLUMNS = "tripduration, starttime, start_location_id, stoptime, end_location_id"


def zone_finder(zones):
    """Renvoie une fonction (latitude, longitude) -> identifiant de la zone de taxi, ou ""."""
    import shapely
    from pyproj import Transformer

    tree = shapely.STRtree([zone[3] for zone in zones])
    to_feet = Transformer.from_crs("EPSG:4326", "EPSG:2263", always_xy=True)
    known = {}

    def find(lat, lon):
        if (lat, lon) not in known:
            matches = ()
            if lat and lon:
                matches = tree.query(shapely.Point(*to_feet.transform(float(lon), float(lat))), predicate="within")
            known[lat, lon] = zones[int(matches[0])][0] if len(matches) else ""
        return known[lat, lon]

    return find


def write_citibike(path, zones):
    find = zone_finder(zones)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(RIDE_COLUMNS.split(", "))
        for member in list_members():
            if MONTH.replace("-", "") in member[0]:
                for row in read_rows(member):
                    writer.writerow([row[0], row[1], find(row[5], row[6]), row[2], find(row[9], row[10])])


def main():
    import duckdb

    print(f"Lecture des trajets de {MONTH}...")
    zones = load_zones()
    database = duckdb.connect()
    with tempfile.TemporaryDirectory() as folder:
        citibike_csv = pathlib.Path(folder) / "citibike.csv"
        taxi_parquet = pathlib.Path(folder) / "taxi.parquet"
        write_citibike(citibike_csv, zones)
        taxi_parquet.write_bytes(fetch(TAXI_URL))

        # Tables de même forme que services/result_db/create_tables.sql
        database.execute(f"""
            CREATE TABLE citi_bike_rides AS
            SELECT {RIDE_COLUMNS}, NULL::TIMESTAMP AS airflow_execution_date
            FROM read_csv('{citibike_csv.as_posix()}', header = true, columns = {{
                'tripduration': 'INTEGER', 'starttime': 'TIMESTAMP', 'start_location_id': 'INTEGER',
                'stoptime': 'TIMESTAMP', 'end_location_id': 'INTEGER'}})
            WHERE stoptime >= '{FIRST_DAY}' AND stoptime < '{END}'""")
        # Même échantillon que services/taxi_db/postgres-init.sh
        database.execute(f"""
            CREATE TABLE taxi_rides AS
            SELECT date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) AS tripduration,
                   tpep_pickup_datetime AS starttime, PULocationID AS start_location_id,
                   tpep_dropoff_datetime AS stoptime, DOLocationID AS end_location_id,
                   NULL::TIMESTAMP AS airflow_execution_date
            FROM read_parquet('{taxi_parquet.as_posix()}') TABLESAMPLE 12.5 PERCENT (bernoulli, 42)
            WHERE trip_distance > 0
              AND tpep_dropoff_datetime >= '{FIRST_DAY}' AND tpep_dropoff_datetime < '{END}'""")

    # Les dates sont déjà celles de 2019 : le jour de la semaine se lit directement
    cells = database.execute(CELLS_SQL.replace(WEEKDAY_SQL, "date_part('dow', stoptime)::int")).fetchall()
    # Les trajets en taxi vers une zone sans station ne pourront jamais être comparés
    covered = {zone for row in cells if row[0] == "citibike" for zone in row[1:3]}
    rows = [list(row) for row in cells if row[1] in covered and row[2] in covered]

    modes = {}
    for mode, table in (("citibike", "citi_bike_rides"), ("taxi", "taxi_rides")):
        modes[mode] = {
            "rides_collected": database.execute(f"SELECT count(*) FROM {table}").fetchone()[0],
            "rides_kept": sum(row[5] for row in rows if row[0] == mode),
        }

    export = {
        "source": "initial",
        "start": f"{FIRST_DAY}T00:00:00",
        "end": f"{END}T00:00:00",
        "collected_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "filters": {"min_seconds": MIN_SECONDS, "max_seconds": MAX_SECONDS},
        "modes": modes,
        "columns": ["mode", "start_location_id", "end_location_id", "weekday", "time_group",
                    "trips", "total_seconds"],
        "rows": rows,
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"initial-{MONTH}.json"
    path.write_text(json.dumps(export, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    print(f"Données initiales enregistrées dans {path.relative_to(ROOT).as_posix()}")
    for mode, info in modes.items():
        print(f"  {mode:8} : {info['rides_collected']} trajets lus, {info['rides_kept']} gardés")
    print(f"  {len(rows)} combinaisons mode, trajet, jour et tranche horaire, entre {len(covered)} zones")


if __name__ == "__main__":
    main()
