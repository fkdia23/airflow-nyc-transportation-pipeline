#!/usr/bin/env bash
# Laisse le DAG collecter pendant N minutes et affiche toutes les 5 minutes le nombre de trajets
# chargés dans la base de résultats. S'arrête en erreur si Airflow ne démarre pas ou ne charge rien.
# Les sources rejouent 2019 en temps réel : une heure de trajets demande une heure de collecte.
# Usage : scripts/collect.sh [durée en minutes, 60 par défaut, 300 au plus]
set -euo pipefail
cd "$(dirname "$0")/.."

# La première exécution utile suit le prochain quart d'heure : 20 minutes au plus après les imports
FIRST_RIDES_MINUTES=25

minutes=${1:-60}
if ! [[ "${minutes}" =~ ^[0-9]+$ ]] || [ "${minutes}" -lt 1 ] || [ "${minutes}" -gt 300 ]; then
  echo "Durée invalide : ${minutes}. Indiquez un nombre de minutes entre 1 et 300." >&2
  exit 1
fi

echo "Vérification d'Airflow..."
for attempt in $(seq 18); do
  dags=$(docker compose exec -T scheduler airflow dags list 2>/dev/null || true)
  [[ "${dags}" == *nyc_dag* ]] && break
  if [ "${attempt}" -eq 18 ]; then
    echo "Airflow n'a pas chargé nyc_dag après 3 minutes. Journal du scheduler :" >&2
    docker compose logs --tail 30 scheduler >&2 || true
    exit 1
  fi
  sleep 10
done

start=$(date +%s)
end=$(( start + minutes * 60 ))
echo "Collecte pendant ${minutes} min, jusqu'à $(date -u -d "@${end}" '+%H:%M UTC')."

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
  if [ "${citibike} ${taxi}" = "0 0" ] && [ "${elapsed}" -ge "${FIRST_RIDES_MINUTES}" ]; then
    echo "Aucun trajet chargé après ${elapsed} minutes : les tâches du DAG échouent." >&2
    exit 1
  fi
done
