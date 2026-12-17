# Sauvegarde et restauration

## 1. Ce qui est prouvé, et où

Chaque élément est classé selon le lieu où il est vérifié. Un élément non vérifié à son niveau est marqué comme tel.

| Élément | Niveau | Statut |
| --- | --- | --- |
| Garde-fous du script PITR (chemins dangereux refusés, dossier non créé par le scénario jamais effacé) | Test automatisé (série 9), exécuté localement et en CI | **Vérifié** |
| Scénario PITR complet : archivage WAL vers deux dépôts, sauvegarde complète, réplique, erreur logique, bascule, restauration à un instant, restauration depuis la copie secondaire | **Exécuté le 2026-12-17** dans un conteneur jetable (PostgreSQL 18.7, pgBackRest 2.60.1) : résultat CONFORME, code 0. Procès-verbal : `docs/proces-verbaux/2026-12-17-pitr-conteneur-jetable.md`. Job CI `pitr` défini, non encore exécuté sur GitHub. | **Vérifié localement** ; limites décrites dans le procès-verbal (étape 9 : preuve faible) |
| Procès-verbal daté du 11/12/2026 | Exécution antérieure dans un espace de travail sur **PostgreSQL 16.15** | Historique, **ne vaut pas** preuve pour PostgreSQL 18 |
| Vérification des sauvegardes (âge, échecs d'archivage, retard) | `check-backups.sh` (service `backup`, toutes les heures) | Non testé automatiquement (voir section 6) |
| Copie « hors ligne » (dépôt 2) | Simulation locale : dossier `var/backup-offline` du même poste | **Non hors ligne** : même disque, même hôte |
| Stockage immuable des points de contrôle | MinIO communautaire compilé depuis un tag (voir `docs/stockage-audit-minio.md`), Object Lock COMPLIANCE, série 17 : 6/6 dans la stack Docker | **Vérifié** en recette locale ; MinIO n'a plus de maintenance amont : décision requise avant production |
| Sauvegarde externe (site distinct, hébergeur) | Non réalisée | **À faire** avant tout pilote |
| Procédure de restauration en production | Non réalisée (aucune infrastructure de production) | **À faire** |

**Règle** : ne jamais présenter un dépôt situé sur le même disque comme une sauvegarde hors ligne.

## 2. Mécanismes en place

| Mécanisme | Réglage | Fichier |
| --- | --- | --- |
| Archivage continu des WAL | `archive_command = pgbackrest archive-push`, `archive_timeout = 60` | `docker-compose.yml` (service `db`) |
| Dépôt 1 (site B simulé) | Volume `backup_siteb`, chiffré AES-256-CBC, 5 sauvegardes complètes | `infra/db/pgbackrest.conf` |
| Dépôt 2 (copie secondaire) | Dossier `var/backup-offline` de l'ordinateur ; à copier sur un disque externe **déconnecté** | idem |
| Planification | Complète le dimanche à 1 h (dépôts 1 et 2), différentielle les autres nuits, contrôle chaque heure | `infra/db/backup-scheduler.sh` |
| Contrôles | Âge des sauvegardes, échecs et retard d'archivage ; alerte vers Healthchecks.io si `NEXORA_HEALTHCHECK_URL` est renseigné | `infra/db/check-backups.sh` |
| Phrases de chiffrement | `BACKUP_CIPHER_PASS` dans `.env`, transmise à `db` et `backup` uniquement | `docker-compose.yml` |

**Phrase de chiffrement** : à noter hors de l'ordinateur **avant** la première sauvegarde. La modifier après la
première sauvegarde rend les dépôts illisibles.

## 3. Procédures

### Vérifier l'état (service `backup`)

```powershell
docker compose exec -u postgres db pgbackrest --stanza=nexora info
docker compose exec -u postgres db check-backups.sh
```

### Restaurer à un instant donné (PITR), sans toucher au service en marche

La restauration ne doit jamais écraser la base en service. Elle se fait dans un **répertoire distinct**, sur un port
distinct, puis les données sont contrôlées avant tout basculement.

1. Choisir l'instant cible, une minute avant l'erreur, au format `2026-12-11 09:40:17+01:00`.
2. Restaurer dans un répertoire neuf (le scénario `scenario-pitr.sh` montre la procédure complète) :
   ```bash
   pgbackrest --stanza=nexora --repo=1 --pg1-path=/var/lib/postgresql/restore \
     --type=time --target="2026-12-11 09:40:17+01:00" --target-action=promote restore
   ```
3. Démarrer ce serveur sur un port distinct, contrôler les données, puis lancer la vérification du journal.
4. Consigner l'opération (date, instant cible, auteur, résultat).
5. Basculer seulement après validation écrite.

Si le dépôt 1 est perdu : même procédure avec `--repo=2`, en utilisant la **phrase de chiffrement** et le disque de la
copie secondaire.

### Récupération après perte du serveur principal

1. Arrêter le service `backend` (pour qu'aucune écriture ne parte vers une base qui va être remplacée).
2. Restaurer la dernière sauvegarde complète et les WAL jusqu'à la fin (`pgbackrest restore`, sans `--type=time`).
3. Démarrer le serveur restauré, vérifier les données et `audit_verify`.
4. Réorienter `backend` vers le nouveau serveur seulement après validation.

### Clés nécessaires

Pour vérifier le journal après une restauration : la **clé publique** suffit (elle est dans le registre). Pour signer de
nouveaux points, la **clé privée** est nécessaire, et doit être reconstituée depuis 2 parts sur 3 (`audit_key_restore`).
Les parts doivent être conservées **hors de l'ordinateur qui héberge les sauvegardes**.

## 4. Alertes en cas d'échec

| Événement | Signal aujourd'hui | À faire |
| --- | --- | --- |
| `pgbackrest check` en échec | Message `ALERTE NEXORA` dans les journaux du service `backup` | Brancher l'alerte à une supervision (Healthchecks.io) |
| Sauvegarde différentielle ou complète en échec | Message `ALERTE NEXORA` | idem |
| Aucune sauvegarde complète depuis 8 jours, dernière sauvegarde de plus de 26 h | Message et envoi Healthchecks.io | idem |
| Échecs d'archivage WAL, retard d'archivage supérieur à 120 s | Message | idem |

**Limite** : aucune alerte n'est envoyée automatiquement par e-mail en phase 1.

## 5. Scénario de démonstration et CI

`infra/backup/scenario-pitr.sh` crée ses propres serveurs temporaires (ports 5441 à 5444, répertoire `SCENARIO_DIR`
marqué par `.nexora-scenario`) et vérifie, dans l'ordre : archivage vers les deux dépôts, sauvegardes complètes,
réplique continue, retard de la réplique, erreur logique propagée à la réplique, bascule, restauration PITR,
restauration depuis la copie secondaire avec la clé de secours, refus de suppression de la copie secondaire.
Il ne touche jamais à la base de travail, et refuse les chemins système ou de données réelles.

En CI, le job `pitr` installe PostgreSQL 18 et pgBackRest, exécute le scénario et exige la ligne « Résultat global :
CONFORME ». Le job échoue si pgBackRest ou PostgreSQL 18 manquent : il ne peut pas être ignoré silencieusement.

**Prérequis explicites** : le script vérifie avant toute action que `pgbackrest` est dans le PATH et que les binaires sont ceux de PostgreSQL **18**. Sinon il s'arrête avec le code **3** et le message « PRÉREQUIS ABSENT », sans rien créer ni modifier (testé localement : série 9). Une vérification qui échoue pendant le scénario est enregistrée comme échec ; aucune attente n'est illimitée.

## 6. Ce qui reste à faire pour une sauvegarde réelle

1. Un dépôt réellement hors site (autre bâtiment ou hébergeur), chiffré, avec une copie déconnectée.
2. Un test de restauration périodique, planifié, sur un serveur distinct, avec un procès-verbal daté.
3. Une vérification automatique de `check-backups.sh` dans la CI (aujourd'hui : exécution manuelle).
4. Une alerte par e-mail ou appel vers la direction en cas d'échec.
5. Une procédure de rotation et de vérification de la phrase de chiffrement.
