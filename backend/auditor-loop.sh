#!/usr/bin/env bash
# Service « auditor » (site B) : points de contrôle signés toutes les 15 minutes,
# vérification complète chaque heure, témoin quotidien envoyé à la direction.
set -uo pipefail
if [[ ! -f "$NEXORA_AUDIT_SIGNING_KEY_FILE" ]]; then
  echo "Clé de signature absente. Créez-la une fois, avec un identifiant NOUVEAU (jamais réutilisé) :"
  echo "  docker compose run --rm auditor python manage.py audit_keygen --kid <identifiant-nouveau> --split"
  echo "et conservez les 3 parts affichées dans 3 endroits distincts."
  # Attend la clé sans redémarrage manuel : dès que le fichier existe, le service démarre.
  until [[ -f "$NEXORA_AUDIT_SIGNING_KEY_FILE" ]]; do sleep 30; done
  echo "Clé de signature détectée : démarrage des points de contrôle."
fi
n=0; last_witness=""
while true; do
  python manage.py audit_checkpoint || echo "ALERTE NEXORA : point de contrôle en échec"
  if (( n % 4 == 0 )); then python manage.py audit_verify || echo "ALERTE NEXORA : anomalie dans le journal des actions"; fi
  if [[ "$(date +%H)" == "07" && "$last_witness" != "$(date +%F)" ]]; then
    python manage.py audit_witness >/dev/null && last_witness="$(date +%F)"
  fi
  n=$((n + 1)); sleep 900
done
