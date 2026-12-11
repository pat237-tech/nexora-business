# PostgreSQL 18 + pgAudit + pgBackRest pour Nexora Business.
FROM postgres:18
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-18-pgaudit pgbackrest jq curl \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /var/lib/pgbackrest /var/log/pgbackrest /var/spool/pgbackrest /var/lib/pgbackrest-offline \
 && chown -R postgres:postgres /var/lib/pgbackrest /var/log/pgbackrest /var/spool/pgbackrest /var/lib/pgbackrest-offline
# Contexte de construction : dossier infra/
COPY db/sql /nexora-sql
COPY db/init /docker-entrypoint-initdb.d
COPY db/pgbackrest.conf /etc/pgbackrest/pgbackrest.conf
COPY --chmod=755 db/backup-scheduler.sh db/check-backups.sh backup/scenario-pitr.sh /usr/local/bin/
