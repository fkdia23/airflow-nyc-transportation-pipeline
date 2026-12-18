#!/usr/bin/env bash
# Attend la fin des imports des bases taxi et Citi Bike, de 5 à 15 minutes au premier démarrage.
# Usage : scripts/wait_for_sources.sh [délai maximal en minutes, 60 par défaut]
set -euo pipefail
cd "$(dirname "$0")/.."

timeout_minutes=${1:-60}
deadline=$(( $(date +%s) + timeout_minutes * 60 ))

for service in taxi_db citibike_db; do
  echo "Attente de l'import de ${service}..."
  # Pendant l'import, l'image PostgreSQL n'accepte pas encore les connexions réseau
  until docker compose exec -T "${service}" pg_isready -q -h localhost -U postgres 2>/dev/null; do
    container=$(docker compose ps -aq "${service}")
    status=$(docker inspect -f '{{.State.Status}}' "${container}" 2>/dev/null || echo "absent")
    if [ "${status}" = "exited" ] || [ "${status}" = "absent" ]; then
      echo "${service} s'est arrêté pendant l'import (état : ${status}) :"
      docker compose logs --tail 50 "${service}" || true
      exit 1
    fi
    if [ "$(date +%s)" -ge "${deadline}" ]; then
      echo "Import de ${service} toujours en cours après ${timeout_minutes} minutes :"
      docker compose logs --tail 20 "${service}"
      exit 1
    fi
    sleep 5
  done
  echo "${service} est prêt."
done
