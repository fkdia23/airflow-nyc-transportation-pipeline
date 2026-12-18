#!/usr/bin/env bash
# Collecte avec Airflow tous les trajets terminés depuis la dernière collecte, puis les exporte dans
# results/. Une seule exécution du DAG nyc_dag suffit : moins d'une minute, quelle que soit la période.
# S'arrête en erreur si Airflow ne démarre pas ou si une tâche échoue.
# Usage : scripts/collect.sh
set -euo pipefail
cd "$(dirname "$0")/.."

airflow_db() { docker compose exec -T postgres psql -U airflow -d airflow "$@"; }

# tr : Python ajoute un retour chariot sous Windows
period=$(python3 scripts/next_period.py | tr -d '\r')
if [ -z "${period}" ]; then
  echo "Rien de nouveau depuis la dernière collecte."
  exit 0
fi
read -r start end <<< "${period}"

echo "Vérification d'Airflow..."
for attempt in $(seq 18); do
  [ "$(airflow_db -tA -c "SELECT count(*) FROM serialized_dag WHERE dag_id = 'nyc_dag'" 2>/dev/null || true)" = 1 ] && break
  if [ "${attempt}" -eq 18 ]; then
    echo "Airflow n'a pas chargé nyc_dag après 3 minutes. Journal du scheduler :" >&2
    docker compose logs --tail 30 scheduler >&2 || true
    exit 1
  fi
  sleep 10
done

run=$(date -u '+%Y-%m-%dT%H:%M:%S')
echo "Collecte des trajets terminés du ${start} au ${end} (UTC), qui rejouent ceux de 2019."
docker compose exec -T taxi_fileserver get_period "${start}" "${end}"
docker compose exec -T scheduler airflow dags trigger nyc_dag \
  --exec-date "${run}+00:00" --conf "{\"start\": \"${start}\", \"end\": \"${end}\"}" > /dev/null

for _ in $(seq 120); do
  state=$(airflow_db -tA -c "SELECT state FROM dag_run WHERE dag_id = 'nyc_dag' AND execution_date = '${run}+00:00'" || true)
  if [ "${state}" = success ]; then
    python3 scripts/export_results.py --start "${start}" --end "${end}" --dag-run "${run}"
    exit 0
  fi
  [ "${state}" = failed ] && break
  sleep 5
done
echo "La collecte n'a pas abouti (état : ${state:-inconnu}). Tâches du DAG :" >&2
airflow_db -c "SELECT task_id, state FROM task_instance WHERE dag_id = 'nyc_dag' AND execution_date = '${run}+00:00'" >&2 || true
exit 1
