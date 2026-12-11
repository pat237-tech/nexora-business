# Nexora Business

Logiciel SaaS de gestion commerciale pour les entreprises camerounaises, édité par Nexora Technologies.
Projet indépendant : aucun lien avec le site, la base de données ou les paiements de Nexora Technologies.

**État : phase 1 terminée** — socle sécurisé (multi-entreprises, isolation RLS, authentification à deux facteurs,
journal des actions inaltérable, sauvegardes et restauration PITR). Aucune fonction commerciale encore.

## Démarrage rapide

Voir [docs/installation.md](docs/installation.md). En résumé, avec Docker Desktop :

```bash
cp .env.example .env        # puis remplacer chaque « changer-moi »
docker compose up -d --build
```

Puis ouvrir http://localhost:5173.

## Organisation

| Dossier | Contenu |
| --- | --- |
| `backend/` | API Django 6.1 + Django REST Framework, tests (`backend/tests`) |
| `frontend/` | Application PWA React + TypeScript |
| `infra/db/` | Image PostgreSQL 18 (pgAudit, pgBackRest), rôles et droits |
| `infra/backup/` | Scénario de sauvegarde et restauration PITR |
| `docs/` | Architecture, sécurité, sauvegarde, journal, décisions, comptes rendus |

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
- Aucune donnée réelle hors du Cameroun ; aucune donnée réelle dans les environnements de test.
