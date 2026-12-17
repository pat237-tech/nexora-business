# Nexora Business

Logiciel SaaS de gestion commerciale pour les entreprises camerounaises, édité par Nexora Technologies.
Projet indépendant : aucun lien avec le site, la base de données ou les paiements de Nexora Technologies.

**État : phase 1 NON TERMINÉE – action(s) requise(s).** La pile Docker démarre et les contrôles techniques sont
validés localement (voir [compte rendu](docs/compte-rendu-phase-1.md)). Restent à démontrer : la validation de
actionlint, l'exécution des workflows GitHub Actions sur une branche de test (dépôt distant à confirmer), et la mise
en service du journal signé (génération des clés par le responsable). Aucune fonction commerciale n'est livrée.

Le stockage verrouillé du journal repose sur **MinIO communautaire compilé depuis un tag publié, sans maintenance
amont** : voir [docs/stockage-audit-minio.md](docs/stockage-audit-minio.md) avant toute exploitation.

## Démarrage rapide

Voir [docs/installation.md](docs/installation.md). En résumé, avec Docker Desktop :

```powershell
Copy-Item .env.example .env        # puis remplacer chaque « changer-moi »
python scripts/verifier_env.py     # refuse les valeurs d'exemple
docker compose -p nexora-business up -d --build db redis mailpit minio minio-init backend frontend
```

La procédure complète (migrations, clé du journal, tests, parcours navigateur, PITR) est dans
[docs/installation.md](docs/installation.md). Ne lancez aucune commande non décrite dans ce document.

## Organisation

| Dossier | Contenu |
| --- | --- |
| `backend/` | API Django 6.1 + Django REST Framework, tests (`backend/tests`, séries 1 à 17) |
| `frontend/` | Application PWA React + TypeScript, tests unitaires et parcours navigateur |
| `infra/db/` | Image PostgreSQL 18 (pgAudit, pgBackRest), rôles et droits |
| `infra/backup/` | Scénario de sauvegarde et restauration PITR |
| `infra/minio/` | Initialisation du stockage verrouillé et politique de l'auditeur |
| `scripts/` | Contrôle du fichier `.env` |
| `docs/` | Architecture, sécurité, sauvegarde, journal, décisions, compte rendu |

## Documentation

- [Installation sur votre ordinateur](docs/installation.md)
- [Architecture](docs/architecture.md)
- [Note de sécurité](docs/securite.md)
- [Sauvegarde et restauration](docs/sauvegarde-restauration.md)
- [Journal des actions](docs/journal-des-actions.md)
- [Décisions d'architecture](docs/adr/)
- [Compte rendu de la phase 1](docs/compte-rendu-phase-1.md)

## Règles du projet

- Aucun déploiement automatique : l'intégration continue ne fait que tester.
- Aucun secret dans le dépôt : tout passe par `.env` (ignoré par Git).
- Chaque service ne reçoit que les identifiants dont il a besoin (voir `docker-compose.yml`).
- Aucune donnée réelle hors du Cameroun ; aucune donnée réelle dans les environnements de test.
