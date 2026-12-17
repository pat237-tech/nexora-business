#!/usr/bin/env bash
# =============================================================================
# Nexora Business — scénario de démonstration : réplication, sauvegardes
# indépendantes et restauration à un instant donné (PITR).
#
# Le scénario crée ses PROPRES serveurs PostgreSQL temporaires dans
# $SCENARIO_DIR : il ne touche jamais à la base de travail.
#   site A  : serveur principal           (port 5441)
#   site B  : réplique + dépôt pgBackRest  (port 5442)
#   copie hors ligne : second dépôt pgBackRest, chiffré
#   restaurations : ports 5443 et 5444
#
# À lancer avec un compte non administrateur (par exemple postgres) :
#   bash infra/backup/scenario-pitr.sh
# Variables utiles : SCENARIO_DIR, ACTIVITY_SECONDS (défaut 120), PGBIN.
# =============================================================================
set -euo pipefail
# Le scénario utilise ses propres clés et dépôts : on ignore toute configuration pgBackRest du conteneur.
for v in $(compgen -e | grep '^PGBACKREST_' || true); do unset "$v"; done

BASE="${SCENARIO_DIR:-/tmp/nexora-scenario}"
ACTIVITY_SECONDS="${ACTIVITY_SECONDS:-120}"

# ------------------------------------------------------------ garde-fous sur le dossier de travail
# Le scénario ne supprime que le dossier qu'il a lui-même créé (marqué par .nexora-scenario).
refuse() { echo "Refus : $*" >&2; exit 2; }
[[ "$BASE" == /* ]] || refuse "SCENARIO_DIR doit être un chemin absolu ($BASE)."
[[ "$BASE" =~ ^/[A-Za-z0-9_./-]+$ ]] || refuse "caractères non autorisés dans SCENARIO_DIR ($BASE)."
case "$BASE" in
  /|/bin*|/boot*|/dev*|/etc*|/lib*|/proc*|/root*|/sbin*|/sys*|/usr*|/home*|/var|/var/*|/tmp|/tmp/|/tmp/nexora-business*)
    refuse "dossier réservé au système ou aux données ($BASE)." ;;
esac
[[ "$BASE" != *"/lib/postgresql"* && "$BASE" != *"/pgbackrest"* ]] || refuse "dossier de données ou de sauvegarde réel ($BASE)."
depth=$(awk -F/ '{print NF-1}' <<<"$BASE")
(( depth >= 2 )) || refuse "profondeur insuffisante pour SCENARIO_DIR ($BASE)."
if [[ -e "$BASE" && ! -f "$BASE/.nexora-scenario" ]]; then
  refuse "$BASE existe et n'a pas été créé par ce scénario : rien n'est supprimé."
fi

# ------------------------------------------------------------ prérequis : échec explicite (code 3)
# Le scénario ne doit JAMAIS produire un résultat sur une autre version ni sans pgBackRest.
missing() { echo "PRÉREQUIS ABSENT : $* — scénario NON exécuté (code 3)." >&2; exit 3; }
command -v pgbackrest >/dev/null 2>&1 || missing "pgbackrest introuvable dans le PATH"
PGBIN="${PGBIN:-$(pg_config --bindir 2>/dev/null || true)}"
[[ -n "$PGBIN" && -x "$PGBIN/postgres" ]] || missing "binaires PostgreSQL introuvables (définir PGBIN)"
PG_MAJOR=$("$PGBIN/postgres" --version | grep -oE '[0-9]+' | head -1)
[[ "$PG_MAJOR" == "18" ]] || missing "PostgreSQL 18 requis, trouvé la version $PG_MAJOR"
echo "Prérequis OK : $("$PGBIN/postgres" --version), $(pgbackrest version)"

if [[ -f "$BASE/.nexora-scenario" ]]; then
  # Dossier précédent du scénario : seul ce dossier peut être effacé.
  for d in siteA/pg siteB/pg restore1 restore2; do
    "$PGBIN/pg_ctl" -D "$BASE/$d" stop -m fast >/dev/null 2>&1 || true
  done
fi
P_A=5441; P_B=5442; P_R1=5443; P_R2=5444
REPORT="$BASE/proces-verbal.md"
FAIL=0

if [[ "$(id -u)" == "0" ]]; then
  echo "Ce scénario doit être lancé avec un compte non administrateur (ex. : su postgres)." >&2
  exit 2
fi

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
psql_at() { "$PGBIN/psql" -X -q -h "$BASE" -p "$1" -U postgres -d scenario -tAc "$2"; }
ok() { log "OK  — $*"; echo "| $1 | OK | ${2:-} |" >> "$REPORT"; }
ko() { log "ÉCHEC — $*"; echo "| $1 | **ÉCHEC** | ${2:-} |" >> "$REPORT"; FAIL=1; }
now_ms() { date +%s%3N; }
stop_all() { for d in siteA/pg siteB/pg restore1 restore2; do "$PGBIN/pg_ctl" -D "$BASE/$d" stop -m fast >/dev/null 2>&1 || true; done; }
trap stop_all EXIT

stop_all
if [[ -f "$BASE/.nexora-scenario" ]]; then
  rm -rf -- "$BASE"  # dossier créé par un scénario précédent, vérifié plus haut
fi
mkdir -p "$BASE"/{siteA,siteB/repo,offline/repo,log,lock,spool}
touch "$BASE/.nexora-scenario"
chmod 700 "$BASE"

# Clé de chiffrement des sauvegardes : une copie est conservée hors ligne.
CIPHER="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
printf '%s' "$CIPHER" > "$BASE/offline/cle-de-secours.txt"
chmod 400 "$BASE/offline/cle-de-secours.txt"

write_conf() {  # $1 = fichier, $2 = phrase de chiffrement
  cat > "$1" <<EOF
[global]
repo1-path=$BASE/siteB/repo
repo1-cipher-type=aes-256-cbc
repo1-cipher-pass=$2
repo1-retention-full=2
repo2-path=$BASE/offline/repo
repo2-cipher-type=aes-256-cbc
repo2-cipher-pass=$2
repo2-retention-full=2
log-path=$BASE/log
lock-path=$BASE/lock
spool-path=$BASE/spool
start-fast=y
log-level-console=warn

[nexora]
pg1-path=$BASE/siteA/pg
pg1-port=$P_A
pg1-socket-path=$BASE
EOF
  chmod 600 "$1"
}
CONF="$BASE/pgbackrest.conf"
write_conf "$CONF" "$CIPHER"
BR=(pgbackrest --config="$CONF" --stanza=nexora)

cat > "$REPORT" <<EOF
# Procès-verbal — scénario réplication, sauvegardes et PITR

- Date : $(date -Iseconds)
- PostgreSQL : $("$PGBIN/postgres" --version)
- pgBackRest : $(pgbackrest version)
- Durée d'activité simulée : ${ACTIVITY_SECONDS} s

| Contrôle | Résultat | Mesure |
| --- | --- | --- |
EOF

# ---------------------------------------------------------------- 1. site A
log "1. Création du serveur principal (site A)"
"$PGBIN/initdb" -D "$BASE/siteA/pg" -U postgres -A trust -E UTF8 --locale=C.UTF-8 >/dev/null
cat >> "$BASE/siteA/pg/postgresql.conf" <<EOF
port = $P_A
listen_addresses = ''
unix_socket_directories = '$BASE'
wal_level = replica
max_wal_senders = 5
hot_standby = on
archive_mode = on
archive_command = 'pgbackrest --config=$CONF --stanza=nexora archive-push %p'
archive_timeout = 60
EOF
"$PGBIN/pg_ctl" -D "$BASE/siteA/pg" -l "$BASE/log/siteA.log" start -w >/dev/null
"$PGBIN/psql" -X -q -h "$BASE" -p $P_A -U postgres -c "CREATE DATABASE scenario" >/dev/null
psql_at $P_A "CREATE TABLE ventes (id bigserial PRIMARY KEY, entreprise text NOT NULL, ref text NOT NULL,
              created_at timestamptz NOT NULL DEFAULT clock_timestamp())"
psql_at $P_A "INSERT INTO ventes (entreprise, ref) SELECT e, e || '-init-' || g FROM unnest(array['A','B']) e, generate_series(1, 50) g"

"${BR[@]}" stanza-create >/dev/null
if "${BR[@]}" check >/dev/null 2>&1; then ok "Archivage WAL vers les deux dépôts" "pgbackrest check"; else ko "Archivage WAL vers les deux dépôts" "pgbackrest check en échec"; fi

# ------------------------------------------------- 2. sauvegardes de base
log "2. Sauvegardes complètes vers le site B et vers la copie hors ligne"
t0=$(now_ms); "${BR[@]}" --repo=1 --type=full backup; t1=$(now_ms)
"${BR[@]}" --repo=2 --type=full backup
ok "Sauvegarde complète chiffrée (dépôt site B)" "$(( t1 - t0 )) ms"
ok "Sauvegarde complète chiffrée (copie hors ligne)" "dépôt 2"

# ------------------------------------------------------- 3. réplique site B
log "3. Réplique continue sur le site B"
"$PGBIN/pg_basebackup" -h "$BASE" -p $P_A -U postgres -D "$BASE/siteB/pg" -R -X stream >/dev/null
sed -i "s/^port = $P_A/port = $P_B/; /^archive_mode/d; /^archive_command/d" "$BASE/siteB/pg/postgresql.conf"
echo "port = $P_B" >> "$BASE/siteB/pg/postgresql.conf"
"$PGBIN/pg_ctl" -D "$BASE/siteB/pg" -l "$BASE/log/siteB.log" start -w >/dev/null

# ---------------------------------------------------------- 4. activité
log "4. Activité continue pendant ${ACTIVITY_SECONDS} s (une vente par seconde)"
for i in $(seq 1 "$ACTIVITY_SECONDS"); do
  e=$([[ $((i % 2)) -eq 0 ]] && echo A || echo B)
  psql_at $P_A "INSERT INTO ventes (entreprise, ref) VALUES ('$e', '$e-vente-$i')"
  sleep 1
done
lag=$(psql_at $P_B "SELECT coalesce(round(extract(epoch FROM now() - pg_last_xact_replay_timestamp()))::int, 0)")
if (( lag < 60 )); then ok "Retard de la réplique inférieur à 60 s" "${lag} s"; else ko "Retard de la réplique" "${lag} s"; fi

# -------------------------------------------------------- 5. erreur logique
log "5. Erreur logique : suppression de toutes les ventes de l'entreprise A"
COUNT_A_BEFORE=$(psql_at $P_A "SELECT count(*) FROM ventes WHERE entreprise = 'A'")
COUNT_B_AT_T=$(psql_at $P_A "SELECT count(*) FROM ventes WHERE entreprise = 'B'")
T=$(psql_at $P_A "SELECT to_char(clock_timestamp(), 'YYYY-MM-DD HH24:MI:SS.MSTZH:TZM')")
sleep 2
psql_at $P_A "DELETE FROM ventes WHERE entreprise = 'A'"
sleep 3
on_replica=$(psql_at $P_B "SELECT count(*) FROM ventes WHERE entreprise = 'A'")
if [[ "$on_replica" == "0" ]]; then
  ok "La réplique a recopié la suppression : la réplication n'est pas une sauvegarde" "A sur réplique : 0 / $COUNT_A_BEFORE"
else
  ko "Propagation de la suppression sur la réplique" "$on_replica"
fi
psql_at $P_A "INSERT INTO ventes (entreprise, ref) VALUES ('B', 'B-apres-erreur')"
psql_at $P_A "SELECT pg_switch_wal()" >/dev/null
"${BR[@]}" check >/dev/null

# ------------------------------------------------------------- 6. bascule
log "6. Perte brutale du site A et bascule sur la réplique"
LAST_ON_A=$(psql_at $P_A "SELECT max(id) FROM ventes")
sleep 1
"$PGBIN/pg_ctl" -D "$BASE/siteA/pg" stop -m immediate >/dev/null
t0=$(now_ms)
"$PGBIN/pg_ctl" -D "$BASE/siteB/pg" promote -w >/dev/null
promo_tries=0
until [[ "$(psql_at $P_B "SELECT pg_is_in_recovery()")" == "f" ]]; do
  promo_tries=$((promo_tries + 1))
  if (( promo_tries > 300 )); then ko "Bascule : la réplique ne sort pas de la récupération" "délai dépassé"; break; fi
  sleep 0.2
done
t1=$(now_ms)
LAST_ON_B=$(psql_at $P_B "SELECT max(id) FROM ventes")
ok "Bascule sur la réplique (promotion)" "$(( t1 - t0 )) ms"
if (( LAST_ON_B >= LAST_ON_A )); then ok "Aucune écriture validée perdue à la bascule" "dernière vente $LAST_ON_B / $LAST_ON_A";
else ko "Écritures perdues à la bascule" "$(( LAST_ON_A - LAST_ON_B ))"; fi
"$PGBIN/pg_ctl" -D "$BASE/siteB/pg" stop -m fast >/dev/null

# --------------------------------------------------------------- 7. PITR
restore_to() {  # $1 = dossier, $2 = port, $3 = dépôt, $4 = fichier de configuration
  mkdir -p "$1" && chmod 700 "$1"
  pgbackrest --config="$4" --stanza=nexora --repo="$3" --pg1-path="$1" --type=time --target="$T" \
    --target-action=promote --archive-mode=off restore
  sed -i "s/^port = .*/port = $2/" "$1/postgresql.conf"
  "$PGBIN/pg_ctl" -D "$1" -l "$BASE/log/$(basename "$1").log" start -w -t 600 >/dev/null
  local tries=0
  until [[ "$(psql_at "$2" "SELECT pg_is_in_recovery()" 2>/dev/null)" == "f" ]]; do
    tries=$((tries + 1))
    if (( tries > 1200 )); then echo "Délai dépassé : le serveur restauré ne sort pas de la récupération." >&2; return 1; fi
    sleep 0.5
  done
}

log "7. Restauration PITR depuis le dépôt du site B, à l'instant précédant l'erreur ($T)"
t0=$(now_ms); restore_to "$BASE/restore1" $P_R1 1 "$CONF"; t1=$(now_ms)
A_R1=$(psql_at $P_R1 "SELECT count(*) FROM ventes WHERE entreprise = 'A'")
B_R1=$(psql_at $P_R1 "SELECT count(*) FROM ventes WHERE entreprise = 'B'")
ok "Durée de la restauration PITR (dépôt site B)" "$(( (t1 - t0) / 1000 )) s"
if [[ "$A_R1" == "$COUNT_A_BEFORE" ]]; then ok "Ventes de A retrouvées" "$A_R1 / $COUNT_A_BEFORE"; else ko "Ventes de A" "$A_R1 / $COUNT_A_BEFORE"; fi
if [[ "$B_R1" == "$COUNT_B_AT_T" ]]; then ok "Ventes de B intactes à l'instant T" "$B_R1"; else ko "Ventes de B" "$B_R1 / $COUNT_B_AT_T"; fi
"$PGBIN/pg_ctl" -D "$BASE/restore1" stop -m fast >/dev/null

# ------------------------------------- 8. indépendance des sauvegardes
log "8. Perte du dépôt du site B : restauration depuis la copie hors ligne, avec la clé de secours"
rm -rf "$BASE/siteB/repo"
CONF2="$BASE/pgbackrest-secours.conf"
write_conf "$CONF2" "$(cat "$BASE/offline/cle-de-secours.txt")"
t0=$(now_ms); restore_to "$BASE/restore2" $P_R2 2 "$CONF2"; t1=$(now_ms)
A_R2=$(psql_at $P_R2 "SELECT count(*) FROM ventes WHERE entreprise = 'A'")
if [[ "$A_R2" == "$COUNT_A_BEFORE" ]]; then
  ok "Restauration depuis la copie hors ligne, clé de secours" "$(( (t1 - t0) / 1000 )) s, A = $A_R2"
else
  ko "Restauration depuis la copie hors ligne" "A = $A_R2"
fi
"$PGBIN/pg_ctl" -D "$BASE/restore2" stop -m fast >/dev/null

log "9. Tentative de suppression de la copie hors ligne"
chmod -R a-w "$BASE/offline/repo"
if rm -rf "$BASE/offline/repo/backup" 2>/dev/null && [[ ! -e "$BASE/offline/repo/backup" ]]; then
  ko "Suppression de la copie hors ligne" "suppression possible"
else
  ok "Suppression de la copie hors ligne refusée" "permissions en lecture seule (en production : disque déconnecté ou stockage verrouillé)"
fi
chmod -R u+w "$BASE/offline/repo"

{
  echo
  echo "Instant cible de la restauration : $T"
  echo "Résultat global : $([[ $FAIL == 0 ]] && echo 'CONFORME' || echo 'NON CONFORME')"
} >> "$REPORT"
log "Procès-verbal : $REPORT"
cat "$REPORT"
exit $FAIL
