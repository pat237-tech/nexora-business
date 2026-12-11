#!/usr/bin/env bash
# Contrôle des sauvegardes. Code de sortie non nul = alerte.
# Option : NEXORA_HEALTHCHECK_URL (Healthchecks.io gratuit) reçoit le résultat.
set -uo pipefail
problems=()
info=$(pgbackrest --stanza=nexora --repo=1 info --output=json 2>/dev/null)
now=$(date +%s)
last_full=$(echo "$info" | jq -r '[.[0].backup[]? | select(.type=="full") | .timestamp.stop] | max // empty')
last_any=$(echo "$info" | jq -r '[.[0].backup[]? | .timestamp.stop] | max // empty')
[[ -z "$last_full" ]] && problems+=("aucune sauvegarde complète")
[[ -n "$last_full" && $(( now - last_full )) -gt $(( 8 * 86400 )) ]] && problems+=("sauvegarde complète de plus de 8 jours")
[[ -n "$last_any" && $(( now - last_any )) -gt $(( 26 * 3600 )) ]] && problems+=("dernière sauvegarde de plus de 26 heures")
archiver=$(psql -h /var/run/postgresql -U "${POSTGRES_USER:-postgres}" -d postgres -tAc \
  "SELECT failed_count, coalesce(extract(epoch FROM now() - last_archived_time)::int, -1) FROM pg_stat_archiver")
failed=${archiver%%|*}; age=${archiver##*|}
[[ "${failed:-0}" -gt "${NEXORA_LAST_FAILED_COUNT:-0}" ]] && problems+=("échecs d'archivage WAL : $failed")
[[ "${age:--1}" -gt 120 ]] && problems+=("dernier WAL archivé il y a ${age} s")
if (( ${#problems[@]} )); then
  echo "ALERTE NEXORA SAUVEGARDE : ${problems[*]}"
  [[ -n "${NEXORA_HEALTHCHECK_URL:-}" ]] && curl -fsS -m 10 --data-raw "${problems[*]}" "${NEXORA_HEALTHCHECK_URL}/fail" >/dev/null || true
  exit 1
fi
echo "Sauvegardes conformes."
[[ -n "${NEXORA_HEALTHCHECK_URL:-}" ]] && curl -fsS -m 10 "${NEXORA_HEALTHCHECK_URL}" >/dev/null || true
