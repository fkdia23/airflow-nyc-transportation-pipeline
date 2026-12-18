#!/usr/bin/env python3
"""Affiche le début et la fin de la prochaine période à collecter, ou rien s'il n'y a rien de nouveau.

Chaque fichier de results/ indique la période de 2019 qu'il couvre. La prochaine commence où la
dernière s'arrête et va jusqu'à maintenant : aucun trajet n'est oublié ni compté deux fois, même si
une collecte échoue ou prend du retard.

Les sources rejouent 2019 à la même date de l'année en cours : les dates affichées sont rejouées.
"""
import json
import pathlib
from datetime import datetime, timedelta, timezone

RESULTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "results"
DATA_YEAR = 2019
# taxi_db importe le mois précédent, le mois en cours et le suivant
MAX_PERIOD = timedelta(days=28)


def next_period(now, covered):
    """Renvoie (début, fin) en dates de 2019, ou None. covered : périodes déjà collectées."""
    if (now.month, now.day) == (2, 29):  # absent de 2019
        now = now.replace(day=28, hour=23, minute=59)
    end = now.replace(year=DATA_YEAR, second=0, microsecond=0)
    ends = [period_end for period_start, period_end in covered if period_start <= end]
    start = max(ends) if ends else end.replace(hour=0, minute=0)
    start = max(start, end - MAX_PERIOD)
    return (start, end) if start < end else None


def main():
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in RESULTS_DIR.glob("*.json")]
    covered = [(datetime.fromisoformat(run["start"]), datetime.fromisoformat(run["end"])) for run in runs]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    period = next_period(now, covered)
    if period:
        print(*(moment.replace(year=now.year).isoformat() for moment in period))


if __name__ == "__main__":
    main()
