# Sauvegarde et restauration

## Ce qui est en place

| Mécanisme | Réglage | Fichier |
| --- | --- | --- |
| Archivage continu des WAL | `archive_command = pgbackrest archive-push`, `archive_timeout = 60` | `docker-compose.yml` |
| Dépôt 1 (site B) | Volume `backup_siteb`, chiffré AES-256, 5 sauvegardes complètes conservées | `infra/db/pgbackrest.conf` |
| Dépôt 2 (copie hors ligne) | Dossier `var/backup-offline` de votre ordinateur, à copier sur disque externe | idem |
| Planification | Complète le dimanche à 1 h (dépôts 1 et 2), différentielle les autres nuits, contrôle chaque heure | `infra/db/backup-scheduler.sh` |
| Contrôles | Âge des sauvegardes, échecs et retard d'archivage ; alerte facultative vers Healthchecks.io | `infra/db/check-backups.sh` |

La phrase de chiffrement est dans `.env` (`BACKUP_CIPHER_PASS`) et doit aussi être conservée hors de l'ordinateur.

## Commandes utiles

```powershell
docker compose exec -u postgres db pgbackrest --stanza=nexora info              # état des sauvegardes
docker compose exec -u postgres db pgbackrest --stanza=nexora --repo=1 --type=full backup
docker compose exec -u postgres db check-backups.sh                            # contrôle immédiat
```

## Restaurer à un instant donné (PITR)

À faire sur un serveur **séparé** ou après arrêt du service ; jamais à l'aveugle sur la base en service.

1. Arrêter l'application : `docker compose stop backend auditor frontend`.
2. Choisir l'instant cible, une minute avant l'erreur, au format `2026-12-11 09:40:17+01:00`.
3. Restaurer :
   ```bash
   pgbackrest --stanza=nexora --repo=1 --type=time --target="2026-12-11 09:40:17+01:00" \
     --target-action=promote --delta restore
   ```
4. Redémarrer PostgreSQL, contrôler les données, puis lancer `python manage.py audit_verify`.
5. Consigner l'opération (date, cible, auteur, résultat).

Si le dépôt 1 est perdu, utiliser `--repo=2` (copie hors ligne).

## Scénario de démonstration (série 9)

`infra/backup/scenario-pitr.sh` crée ses propres serveurs temporaires et vérifie, dans l'ordre :
archivage vers les deux dépôts, sauvegardes complètes, réplique continue, retard de réplique, erreur
logique propagée à la réplique, bascule, restauration PITR, restauration depuis la copie hors ligne
avec la clé de secours, refus de suppression de la copie hors ligne. Il produit un procès-verbal.

Procès-verbal de la phase 1 : [proces-verbaux/2026-12-11-scenario-pitr-espace-de-travail.md](proces-verbaux/2026-12-11-scenario-pitr-espace-de-travail.md).
