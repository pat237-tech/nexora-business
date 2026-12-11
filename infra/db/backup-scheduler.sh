#!/usr/bin/env bash
# Planificateur de sauvegardes (service « backup ») : complète le dimanche,
# différentielle chaque nuit, copie hors ligne chaque semaine, contrôle chaque heure.
set -uo pipefail
BR=(pgbackrest --stanza=nexora)
until pg_isready -h /var/run/postgresql -q; do sleep 2; done
"${BR[@]}" stanza-create || true
"${BR[@]}" check || echo "ALERTE NEXORA : pgbackrest check en échec"
count=$("${BR[@]}" --repo=1 info --output=json | jq '[.[0].backup[]?] | length')
[[ "${count:-0}" == "0" ]] && "${BR[@]}" --repo=1 --type=full backup
last_run=""
while true; do
  day=$(date +%u); hour=$(date +%H); stamp=$(date +%F-%H)
  if [[ "$hour" == "01" && "$last_run" != "$stamp" ]]; then
    if [[ "$day" == "7" ]]; then
      "${BR[@]}" --repo=1 --type=full backup && "${BR[@]}" --repo=2 --type=full backup || echo "ALERTE NEXORA : sauvegarde complète en échec"
    else
      "${BR[@]}" --repo=1 --type=diff backup || echo "ALERTE NEXORA : sauvegarde différentielle en échec"
    fi
    last_run="$stamp"
  fi
  /usr/local/bin/check-backups.sh || true
  sleep 3600
done
