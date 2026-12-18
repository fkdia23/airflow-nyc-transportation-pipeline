#!/usr/bin/env python3
"""Assemble la page publiée sur GitHub Pages dans le dossier _site/.

- copie la page (site/) et les schémas de docs/ ;
- additionne les données initiales et toutes les collectes de results/*.json : pour chaque trajet,
  jour et tranche horaire, la moyenne de chaque mode est la somme des durées divisée par le nombre
  de trajets ;
- écrit _site/data/results.json, que la page charge. Seules les combinaisons observées à la fois
  en taxi et en Citi Bike y figurent, comme sur la page Flask d'origine.

Usage : python3 scripts/build_site.py, puis python3 -m http.server -d _site 8000 pour l'aperçu.
"""
import json
import pathlib
import shutil
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE_SRC = ROOT / "site"
RESULTS_DIR = ROOT / "results"
OUTPUT = ROOT / "_site"

TIME_GROUPS = ["08-11", "11-16", "16-19", "19-22", "22-08"]
DOCS_IMAGES = [
    "architecture-fonctionnelle.svg",
    "dag-nyc.svg",
    "stack-par-etape.svg",
    "couverture-zones.png",
]


def load_runs():
    runs = []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        runs.append(json.loads(path.read_text(encoding="utf-8")))
    return runs


def aggregate(runs):
    # (départ, arrivée, jour, tranche) -> [trajets vélo, secondes vélo, trajets taxi, secondes taxi]
    cells = {}
    for run in runs:
        columns = run["columns"]
        for values in run["rows"]:
            row = dict(zip(columns, values))
            key = (
                row["start_location_id"],
                row["end_location_id"],
                row["weekday"],
                TIME_GROUPS.index(row["time_group"]),
            )
            cell = cells.setdefault(key, [0, 0, 0, 0])
            offset = 0 if row["mode"] == "citibike" else 2
            cell[offset] += row["trips"]
            cell[offset + 1] += row["total_seconds"]

    compared = [list(key) + cell for key, cell in sorted(cells.items()) if cell[0] and cell[2]]
    return compared, {
        "citibike_only": sum(1 for cell in cells.values() if cell[0] and not cell[2]),
        "taxi_only": sum(1 for cell in cells.values() if cell[2] and not cell[0]),
    }


def run_summary(run):
    return {
        "run_id": run["run_id"],
        "source": run["source"],
        "first_dag_run": run["first_dag_run"],
        "last_dag_run": run["last_dag_run"],
        "exported_at": run["exported_at"],
        "rides": {mode: info["rides_kept"] for mode, info in run["modes"].items()},
        "dag_runs": max(info["dag_runs"] for info in run["modes"].values()),
    }


def initial_summary(run):
    return {"month": run["month"], "rides": {mode: info["rides_kept"] for mode, info in run["modes"].items()}}


def main():
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    shutil.copytree(SITE_SRC, OUTPUT)

    images = OUTPUT / "img"
    images.mkdir(exist_ok=True)
    for name in DOCS_IMAGES:
        shutil.copy2(ROOT / "docs" / name, images / name)

    runs = load_runs()
    compared, unmatched = aggregate(runs)
    # Les données initiales (scripts/build_initial_data.py) ne viennent pas d'une collecte d'Airflow
    initial = next((run for run in runs if run["source"] == "initial"), None)
    collections = [run for run in runs if run["source"] != "initial"]
    data = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "time_groups": TIME_GROUPS,
        "initial": initial_summary(initial) if initial else None,
        "runs": [run_summary(run) for run in collections],
        "unmatched": unmatched,
        "columns": ["start_location_id", "end_location_id", "weekday", "time_group",
                    "citibike_trips", "citibike_seconds", "taxi_trips", "taxi_seconds"],
        "cells": compared,
    }
    (OUTPUT / "data" / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )

    print(f"Site assemblé dans {OUTPUT.relative_to(ROOT)} : {len(collections)} collecte(s), "
          f"{'avec' if initial else 'sans'} données initiales, "
          f"{len(compared)} combinaisons comparées")


if __name__ == "__main__":
    main()
