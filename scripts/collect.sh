#!/usr/bin/env bash
# Collecte des trajets avec le DAG nyc_dag, puis les exporte dans results/.
#
#   scripts/collect.sh       toute la journée d'hier, en une seule exécution du DAG (une minute)
#   scripts/collect.sh 60    en temps réel pendant 60 minutes (300 au plus), un quart d'heure à la fois
#
# S'arrête en erreur si Airflow ne démarre pas ou ne charge rien.
set -euo pipefail
cd "$(dirname "$0")/.."

minutes=${1:-}
if [ -n "${minutes}" ] && { ! [[ "${minutes}" =~ ^[0-9]+$ ]] || [ "${minutes}" -lt 1 ] || [ "${minutes}" -gt 300 ]; }; then
  echo "Durée invalide : ${minutes}. Indiquez un nombre de minutes entre 1 et 300." >&2
  exit 1
fi

airflow_db() { docker compose exec -T postgres psql -U airflow -d airflow "$@"; }

wait_for_dag() {
  echo "Vérification d'Airflow..."
  for _ in $(seq 18); do
    [ "$(airflow_db -tA -c "SELECT count(*) FROM serialized_dag WHERE dag_id = 'nyc_dag'" 2>/dev/null || true)" = 1 ] && return
    sleep 10
  done
  echo "Airflow n'a pas chargé nyc_dag après 3 minutes. Journal du scheduler :" >&2
  docker compose logs --tail 30 scheduler >&2 || true
  exit 1
}

collect_day() {
  local day run state
  day=$(date -u -d yesterday '+%Y-%m-%d')
  run=$(date -u '+%Y-%m-%dT%H:%M:%S')
  echo "Collecte de la journée du ${day}, qui rejoue celle de 2019."

  docker compose exec -T taxi_fileserver get_day "${day}"
  docker compose exec -T scheduler airflow dags trigger nyc_dag \
    --exec-date "${run}+00:00" --conf "{\"day\": \"${day}\"}" > /dev/null

  for _ in $(seq 60); do
    state=$(airflow_db -tA -c "SELECT state FROM dag_run WHERE dag_id = 'nyc_dag' AND execution_date = '${run}+00:00'" || true)
    if [ "${state}" = success ]; then
      python3 scripts/export_results.py --day "${day}" --dag-run "${run}"
      return
    fi
    [ "${state}" = failed ] && break
    sleep 5
  done
  echo "La collecte n'a pas abouti (état : ${state:-inconnu}). Tâches du DAG :" >&2
  airflow_db -c "SELECT task_id, state FROM task_instance WHERE dag_id = 'nyc_dag' AND execution_date = '${run}+00:00'" >&2 || true
  exit 1
}

collect_live() {
  local start end remaining counts citibike taxi elapsed
  # La première exécution utile suit le prochain quart d'heure : 20 minutes au plus après les imports
  local first_rides_minutes=25
  start=$(date +%s)
  end=$(( start + minutes * 60 ))
  echo "Collecte en temps réel pendant ${minutes} min, jusqu'à $(date -u -d "@${end}" '+%H:%M UTC')."

  while true; do
    remaining=$(( end - $(date +%s) ))
    [ "${remaining}" -le 0 ] && break
    sleep $(( remaining < 300 ? remaining : 300 ))

    counts=$(docker compose exec -T result_db psql -U nyc -d nyctransportation -tA -F ' ' \
      -c "SELECT (SELECT count(*) FROM citi_bike_rides), (SELECT count(*) FROM taxi_rides)" \
      2>/dev/null || echo "? ?")
    read -r citibike taxi <<< "${counts}"
    echo "$(date -u '+%H:%M UTC') : ${citibike} trajets Citi Bike et ${taxi} trajets taxi chargés"

    elapsed=$(( ($(date +%s) - start) / 60 ))
    if [ "${citibike} ${taxi}" = "0 0" ] && [ "${elapsed}" -ge "${first_rides_minutes}" ]; then
      echo "Aucun trajet chargé après ${elapsed} minutes : les tâches du DAG échouent." >&2
      exit 1
    fi
  done
  python3 scripts/export_results.py
}

wait_for_dag
if [ -n "${minutes}" ]; then collect_live; else collect_day; fi
