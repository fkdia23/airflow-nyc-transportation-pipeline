#!/usr/bin/env python3
"""Exporte les trajets collectés par le pipeline dans results/<collecte>.json.

Le script interroge la base de résultats (service result_db) via `docker compose exec`, il ne
demande donc que Python 3 et Docker. Il regroupe les trajets par mode, trajet, jour et tranche
horaire, en gardant le nombre de trajets et la somme des durées : les fichiers de plusieurs
collectes peuvent ainsi être additionnés pour calculer des moyennes exactes
(voir scripts/build_site.py).

Une collecte correspond à une base de résultats : son identifiant est la date de la première
exécution du DAG. Relancer l'export pendant la même collecte remplace donc le même fichier, sans
compter deux fois les trajets.
"""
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
  SELECT 'citibike' AS mode, start_location_id, end_location_id, stoptime, tripduration,
         airflow_execution_date
  FROM citi_bike_rides
  UNION ALL
  SELECT 'taxi', start_location_id, end_location_id, stoptime, tripduration,
         airflow_execution_date
  FROM taxi_rides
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

# Horodatages stockés sans fuseau, en UTC, et formatés ici en ISO 8601
ISO = """'YYYY-MM-DD"T"HH24:MI:SS"Z"'"""

SUMMARY_SQL = f"""
WITH rides AS ({RIDES_SQL})
SELECT mode,
       count(*) AS rides,
       to_char(min(stoptime), {ISO}) AS first_stoptime,
       to_char(max(stoptime), {ISO}) AS last_stoptime,
       to_char(min(airflow_execution_date), {ISO}) AS first_dag_run,
       to_char(max(airflow_execution_date), {ISO}) AS last_dag_run,
       count(DISTINCT airflow_execution_date) AS dag_runs
FROM rides
GROUP BY mode
"""


def query(sql):
    """Exécute une requête dans result_db et renvoie les lignes sous forme de dictionnaires."""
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


def main():
    summary = {row["mode"]: row for row in query(SUMMARY_SQL)}
    if not summary:
        sys.exit(
            "Aucun trajet dans result_db : le DAG n'a encore rien chargé. "
            "Vérifiez son état dans Airflow (http://localhost:8080)."
        )

    # Chaînes ISO 8601 de même format : l'ordre alphabétique est l'ordre chronologique
    first_dag_run = min(row["first_dag_run"] for row in summary.values())
    last_dag_run = max(row["last_dag_run"] for row in summary.values())
    run_id = first_dag_run[:16].replace(":", "-") + "Z"  # 2026-12-18T14-05Z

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
        for row in query(CELLS_SQL)
    ]

    modes = {}
    for mode in ("citibike", "taxi"):
        info = summary.get(mode)
        modes[mode] = {
            "rides_collected": int(info["rides"]) if info else 0,
            "rides_kept": sum(r[5] for r in rows if r[0] == mode),
            "dag_runs": int(info["dag_runs"]) if info else 0,
            "first_stoptime": info["first_stoptime"] if info else None,
            "last_stoptime": info["last_stoptime"] if info else None,
        }

    export = {
        "run_id": run_id,
        "source": detect_source(),
        "exported_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "first_dag_run": first_dag_run,
        "last_dag_run": last_dag_run,
        "filters": {"min_seconds": MIN_SECONDS, "max_seconds": MAX_SECONDS},
        "modes": modes,
        "columns": ["mode", "start_location_id", "end_location_id", "weekday", "time_group",
                    "trips", "total_seconds"],
        "rows": rows,
    }

    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{run_id}.json"
    path.write_text(json.dumps(export, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    print(f"Collecte {run_id} exportée dans {path.relative_to(ROOT)}")
    for mode, info in modes.items():
        print(f"  {mode:8} : {info['rides_collected']} trajets collectés, {info['rides_kept']} gardés, "
              f"{info['dag_runs']} exécutions du DAG")
    print(f"  {len(rows)} combinaisons mode, trajet, jour et tranche horaire")


if __name__ == "__main__":
    main()
