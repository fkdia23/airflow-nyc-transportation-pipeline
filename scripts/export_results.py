#!/usr/bin/env python3
"""Exporte les trajets d'une collecte dans results/<début>_<fin>.json.

Le script interroge la base de résultats (service result_db) via `docker compose exec`, il ne
demande donc que Python 3 et Docker. Il regroupe les trajets par mode, trajet, jour et tranche
horaire, en gardant le nombre de trajets et la somme des durées : les fichiers de plusieurs
collectes peuvent ainsi être additionnés pour calculer des moyennes exactes
(voir scripts/build_site.py).

Une collecte est une exécution du DAG qui charge une période (voir scripts/collect.sh). Le fichier
porte les dates de 2019 de cette période, que scripts/next_period.py relit pour trouver la suivante.

Usage : export_results.py --start 2026-12-18T00:00:00 --end 2026-12-18T10:55:00 --dag-run 2026-12-18T10:55:12
"""
import argparse
import csv
import io
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"

# Trajets écartés : moins d'une minute ou plus de trois heures (erreurs de saisie, oublis de
# fin de course). La page Flask d'origine les garde ; ce filtre ne s'applique qu'à la page publiée.
MIN_SECONDS = 60
MAX_SECONDS = 3 * 60 * 60

# Mêmes tranches horaires que services/nyc_transportation_api/app.py
TIME_GROUP_SQL = """CASE
      WHEN extract(hour FROM stoptime) >= 8 AND extract(hour FROM stoptime) < 11 THEN '08-11'
      WHEN extract(hour FROM stoptime) >= 11 AND extract(hour FROM stoptime) < 16 THEN '11-16'
      WHEN extract(hour FROM stoptime) >= 16 AND extract(hour FROM stoptime) < 19 THEN '16-19'
      WHEN extract(hour FROM stoptime) >= 19 AND extract(hour FROM stoptime) < 22 THEN '19-22'
      ELSE '22-08' END"""

RIDES_SQL = """
  SELECT * FROM (
  SELECT 'citibike' AS mode, start_location_id, end_location_id, stoptime, tripduration,
         airflow_execution_date
  FROM citi_bike_rides
  UNION ALL
  SELECT 'taxi', start_location_id, end_location_id, stoptime, tripduration,
         airflow_execution_date
  FROM taxi_rides
  ) AS all_rides
"""

# Les sources rejouent les trajets de 2019 à la même date de l'année en cours : un mercredi
# 18 décembre 2019 devient un vendredi 18 décembre 2026. Le jour de la semaine est donc calculé
# sur la date d'origine, dont le trafic est celui observé. La page Flask utilise la date rejouée.
DATA_YEAR = 2019
WEEKDAY_SQL = (
    "date_part('dow', stoptime - make_interval("
    f"years => extract(year FROM stoptime)::int - {DATA_YEAR}))::int"
)

CELLS_SQL = f"""
WITH rides AS ({RIDES_SQL})
SELECT mode,
       start_location_id,
       end_location_id,
       {WEEKDAY_SQL} AS weekday,
       {TIME_GROUP_SQL} AS time_group,
       count(*) AS trips,
       sum(tripduration)::bigint AS total_seconds
FROM rides
WHERE start_location_id IS NOT NULL
  AND end_location_id IS NOT NULL
  AND start_location_id <> end_location_id
  AND tripduration BETWEEN {MIN_SECONDS} AND {MAX_SECONDS}
GROUP BY 1, 2, 3, 4, 5
ORDER BY 1, 2, 3, 4, 5
"""

SUMMARY_SQL = f"""
WITH rides AS ({RIDES_SQL})
SELECT mode, count(*) AS rides FROM rides GROUP BY mode
"""


def query(sql, dag_run):
    """Exécute une requête limitée aux trajets d'une exécution du DAG et renvoie des dictionnaires."""
    sql = sql.replace(RIDES_SQL, f"{RIDES_SQL}  WHERE airflow_execution_date = '{dag_run.isoformat()}'\n")
    command = [
        "docker", "compose", "exec", "-T", "result_db",
        "psql", "-U", "nyc", "-d", "nyctransportation", "-v", "ON_ERROR_STOP=1",
        "-c", f"COPY ({sql}) TO STDOUT WITH CSV HEADER",
    ]
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if completed.returncode != 0:
        sys.exit(f"La requête sur result_db a échoué :\n{completed.stderr}")
    return list(csv.DictReader(io.StringIO(completed.stdout)))


def detect_source():
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "github-actions"
    if os.environ.get("CODESPACES") == "true":
        return "codespaces"
    return "local"


def parse_arguments():
    parser = argparse.ArgumentParser(description="Exporte les trajets d'une collecte dans results/.")
    for name, description in (("--start", "début de la période, en dates rejouées"),
                              ("--end", "fin de la période, exclue"),
                              ("--dag-run", "date de l'exécution du DAG, en UTC")):
        parser.add_argument(name, type=datetime.fromisoformat, required=True, help=description)
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    collected = {row["mode"]: int(row["rides"]) for row in query(SUMMARY_SQL, arguments.dag_run)}
    if not collected:
        sys.exit("Cette exécution du DAG n'a chargé aucun trajet : voir son état dans Airflow (http://localhost:8080).")

    start, end = (moment.replace(year=DATA_YEAR) for moment in (arguments.start, arguments.end))

    rows = [
        [
            row["mode"],
            int(row["start_location_id"]),
            int(row["end_location_id"]),
            int(row["weekday"]),
            row["time_group"],
            int(row["trips"]),
            int(row["total_seconds"]),
        ]
        for row in query(CELLS_SQL, arguments.dag_run)
    ]

    modes = {
        mode: {"rides_collected": collected.get(mode, 0), "rides_kept": sum(r[5] for r in rows if r[0] == mode)}
        for mode in ("citibike", "taxi")
    }
    export = {
        "source": detect_source(),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "collected_at": f"{arguments.dag_run.isoformat()}Z",
        "filters": {"min_seconds": MIN_SECONDS, "max_seconds": MAX_SECONDS},
        "modes": modes,
        "columns": ["mode", "start_location_id", "end_location_id", "weekday", "time_group",
                    "trips", "total_seconds"],
        "rows": rows,
    }

    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{start:%Y-%m-%dT%H-%M}_{end:%Y-%m-%dT%H-%M}.json"
    path.write_text(json.dumps(export, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    print(f"Collecte exportée dans {path.relative_to(ROOT).as_posix()}")
    for mode, info in modes.items():
        print(f"  {mode:8} : {info['rides_collected']} trajets collectés, {info['rides_kept']} gardés")
    print(f"  {len(rows)} combinaisons mode, trajet, jour et tranche horaire")


if __name__ == "__main__":
    main()
