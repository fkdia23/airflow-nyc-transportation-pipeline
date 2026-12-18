#!/usr/bin/env bash
# Laisse le DAG collecter pendant N minutes et affiche toutes les 15 minutes le nombre de trajets
# chargés dans la base de résultats.
# Les sources rejouent 2019 en temps réel : une heure de trajets demande une heure de collecte.
# Usage : scripts/collect.sh [durée en minutes, 60 par défaut, 300 au plus]
set -euo pipefail
cd "$(dirname "$0")/.."

minutes=${1:-60}
if ! [[ "${minutes}" =~ ^[0-9]+$ ]] || [ "${minutes}" -lt 1 ] || [ "${minutes}" -gt 300 ]; then
  echo "Durée invalide : ${minutes}. Indiquez un nombre de minutes entre 1 et 300." >&2
  exit 1
fi

end=$(( $(date +%s) + minutes * 60 ))
echo "Collecte pendant ${minutes} minutes, jusqu'à $(date -u -d "@${end}" '+%H:%M UTC')."

while true; do
  remaining=$(( end - $(date +%s) ))
  [ "${remaining}" -le 0 ] && break
  sleep $(( remaining < 900 ? remaining : 900 ))

  counts=$(docker compose exec -T result_db psql -U nyc -d nyctransportation -tA -F ' ' \
    -c "SELECT (SELECT count(*) FROM citi_bike_rides), (SELECT count(*) FROM taxi_rides)" \
    2>/dev/null || echo "? ?")
  read -r citibike taxi <<< "${counts}"
  echo "$(date -u '+%H:%M UTC') : ${citibike} trajets Citi Bike et ${taxi} trajets taxi chargés"
done
