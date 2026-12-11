# Architecture — phase 1

## Vue d'ensemble

| Composant | Technologie | Rôle |
| --- | --- | --- |
| Application | React 19 + TypeScript 6.0, PWA (Vite 8) | Écrans ; jeton d'accès en mémoire seulement |
| API | Django 6.1.4, Django REST Framework 3.18.3 | Toutes les règles métier et de sécurité |
| Base | PostgreSQL 18, pgAudit | Données ; isolation RLS ; journal chaîné |
| Sauvegardes | pgBackRest | Archivage WAL continu, sauvegardes chiffrées, PITR |
| Site B (simulé en local) | MinIO (stockage verrouillé), service `auditor`, volume de sauvegardes | Points de contrôle signés, vérification, dépôt de sauvegardes |
| E-mails | Mailpit (local) | Mot de passe oublié, témoin quotidien |

## Isolation des entreprises

Deux barrières indépendantes :

1. **Application** : l'entreprise vient uniquement du jeton signé ; l'appartenance est revérifiée en base
   à chaque requête ; tout modèle métier hérite de `TenantScopedModel`, dont le gestionnaire refuse de
   fonctionner sans entreprise active (`nexora/core/models.py`, `nexora/core/api.py`).
2. **PostgreSQL** : `ENABLE` + `FORCE ROW LEVEL SECURITY` sur chaque table métier ; les politiques
   comparent `tenant_id` à `app.tenant_id`, posé avec `set_config(..., true)` (portée : la transaction)
   au début de chaque requête (`nexora/core/context.py`, `nexora/core/rls.py`).

Garde-fous complémentaires :
- toute requête SQL hors transaction sur les connexions applicatives est refusée (`nexora/core/guards.py`) ;
- clés étrangères composées `(tenant_id, id)` contre les liens entre entreprises ;
- les tables appartiennent à `nexora_owner` (sans connexion), filtré lui aussi grâce à `FORCE`.

## Rôles PostgreSQL

| Rôle | Connexion | Usage | Particularités |
| --- | --- | --- | --- |
| `nexora_owner` | non | Propriétaire des tables | Soumis à la RLS (`FORCE`) |
| `nexora_migrate` | oui | Migrations, lancées manuellement | Seul à pouvoir prendre `nexora_owner` |
| `nexora_app` | oui | API | Ni propriétaire, ni `BYPASSRLS` ; pas de `TRUNCATE`, `TRIGGER`, `REFERENCES` |
| `nexora_platform` | oui | Console Nexora | Lit seulement `tenants` ; modifie seulement le statut |
| `nexora_auditor` | oui | Vérificateur du journal | Lecture seule |

## Tables de la phase 1

| Table | Portée | Protection |
| --- | --- | --- |
| `tenants` | entreprise | RLS par identifiant ; droits par colonne (une entreprise ne peut pas changer son statut) |
| `establishments` | entreprise | RLS ; pas de suppression |
| `memberships` | entreprise | RLS (entreprise active ou utilisateur courant) ; clé composée vers l'établissement |
| `users` | globale | Pas de suppression ; accès uniquement par l'application |
| `audit_log`, `audit_chain_head` | entreprise ou plateforme | RLS ; ajout seul ; chaînage calculé par la base |

## Points d'API (phase 1)

| Méthode et chemin | Rôle |
| --- | --- |
| `POST /api/auth/register` | Crée l'entreprise, le premier établissement et le Propriétaire |
| `POST /api/auth/login`, `/totp/setup`, `/totp/confirm`, `/totp/verify` | Connexion en deux étapes |
| `POST /api/auth/token/refresh`, `/logout` | Session (cookie HttpOnly, rotation, détection du rejeu) |
| `GET /api/auth/me`, `POST /api/auth/switch-tenant` | Profil, changement d'entreprise |
| `POST /api/auth/password/forgot`, `/password/reset` | Mot de passe oublié |
| `GET/PATCH /api/tenant/`, `GET /api/tenant/establishments[/<id>]`, `GET /api/tenant/export` | Entreprise |
| `GET /api/audit/entries` | Journal (lecture seule, Propriétaire) |
| `GET /api/platform/tenants`, `POST .../suspend`, `.../reactivate` | Console Nexora |

Le schéma OpenAPI complet est servi sur `/api/schema`.
