#!/usr/bin/env python3
"""Assemble la page publiée sur GitHub Pages dans le dossier _site/.

- copie la page (site/) et les schémas de docs/ ;
- additionne les données initiales et toutes les collectes de results/*.json : pour chaque trajet,
  jour et tranche horaire, la moyenne de chaque mode est la somme des durées divisée par le nombre
  de trajets ;
- écrit _site/data/results.json, que la page charge. Seules les combinaisons observées à la fois
  en taxi et en Citi Bike y figurent, comme sur la page Flask d'origine ;
- écrit _site/data/version.json, que la page relit chaque minute pour se mettre à jour seule.

Usage : python3 scripts/build_site.py, puis python3 -m http.server -d _site 8000 pour l'aperçu.
"""
import hashlib
import json
import pathlib
import re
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
    """Renvoie les données initiales, ou None, et les collectes, de la plus ancienne à la plus récente."""
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in RESULTS_DIR.glob("*.json")]
    initial = next((run for run in runs if run["source"] == "initial"), None)
    return initial, sorted((run for run in runs if run is not initial), key=lambda run: run["collected_at"])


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
        **{key: run[key] for key in ("source", "start", "end", "collected_at")},
        "rides": {mode: info["rides_kept"] for mode, info in run["modes"].items()},
    }


def add_version(page, version):
    """Ajoute ?v=<version> aux scripts et au style : le navigateur ne garde pas ceux d'avant."""
    html = page.read_text(encoding="utf-8")
    html = re.sub(r'(src|href)="(\w+\.(?:js|css))"', rf'\1="\2?v={version}"', html)
    page.write_text(html, encoding="utf-8")


def main():
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    shutil.copytree(SITE_SRC, OUTPUT)

    images = OUTPUT / "img"
    images.mkdir(exist_ok=True)
    for name in DOCS_IMAGES:
        shutil.copy2(ROOT / "docs" / name, images / name)

    # Les données initiales (scripts/build_initial_data.py) ne viennent pas d'une collecte d'Airflow
    initial, collections = load_runs()
    compared, unmatched = aggregate(collections + ([initial] if initial else []))
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    data = {
        "generated_at": generated_at,
        "time_groups": TIME_GROUPS,
        "initial": run_summary(initial) if initial else None,
        "runs": [run_summary(run) for run in collections],
        "unmatched": unmatched,
        "columns": ["start_location_id", "end_location_id", "weekday", "time_group",
                    "citibike_trips", "citibike_seconds", "taxi_trips", "taxi_seconds"],
        "cells": compared,
    }
    (OUTPUT / "data" / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    (OUTPUT / "data" / "version.json").write_text(json.dumps({"generated_at": generated_at}) + "\n", encoding="utf-8")

    code = b"".join(path.read_bytes() for path in sorted(OUTPUT.glob("*.*s")))
    for page in OUTPUT.glob("*.html"):
        add_version(page, hashlib.sha256(code).hexdigest()[:8])

    print(f"Site assemblé dans {OUTPUT.relative_to(ROOT)} : {len(collections)} collecte(s), "
          f"{'avec' if initial else 'sans'} données initiales, "
          f"{len(compared)} combinaisons comparées")


if __name__ == "__main__":
    main()
