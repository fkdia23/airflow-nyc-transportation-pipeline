#!/usr/bin/env bash
# Attend la fin des imports des bases taxi et Citi Bike, environ 15 minutes au premier démarrage.
# Usage : scripts/wait_for_sources.sh [délai maximal en minutes, 60 par défaut]
set -euo pipefail
cd "$(dirname "$0")/.."

timeout_minutes=${1:-60}
deadline=$(( $(date +%s) + timeout_minutes * 60 ))

for service in taxi_db citibike_db; do
  echo "Attente de l'import de ${service}..."
  # L'image officielle PostgreSQL écrit cette ligne une fois les scripts d'initialisation terminés
  until docker compose logs "${service}" 2>/dev/null | grep -q "PostgreSQL init process complete"; do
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
    sleep 30
  done
  echo "${service} est prêt."
done
