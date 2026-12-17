# Architecture — Phase 1

## Vue d'ensemble

| Composant | Technologie | Rôle |
| --- | --- | --- |
| Application | React 19 + TypeScript 6, PWA (Vite 8) | Écrans ; jeton d'accès en mémoire seulement |
| API | Django 6.1.4, Django REST Framework 3.18.3 | Règles métier et de sécurité |
| Base | PostgreSQL 18, pgAudit | Données ; isolation RLS ; journal chaîné |
| Cache et limites | Redis (Docker) ; cache local en tests | Compteurs de limitation |
| Sauvegardes | pgBackRest | Archivage WAL continu, sauvegardes chiffrées, PITR |
| Site B (simulé en local) | MinIO (stockage verrouillé), service `auditor` | Points de contrôle signés, vérification |
| E-mails | Mailpit (local) | Mot de passe oublié, témoin quotidien |

## Services Docker et identifiants reçus

Voir [docker-compose.yml](../docker-compose.yml). Chaque service ne reçoit que les identifiants dont il a besoin.

| Service | Rôle | Identifiants reçus | Cycle de vie |
| --- | --- | --- | --- |
| `db` | PostgreSQL 18 + pgAudit + pgBackRest | superutilisateur (initialisation), mots de passe des rôles | permanent |
| `migrate` | Migrations | rôle `nexora_migrate` | ponctuel : termine avec le code 0 |
| `backend` | API et console | rôles `nexora_app`, `nexora_platform` | permanent, démarre après `migrate` |
| `backup` | Planification des sauvegardes | aucun mot de passe de base (socket local) ; phrases pgBackRest | permanent |
| `auditor` | Points de contrôle, vérification | rôle `nexora_auditor` ; identité MinIO auditeur | permanent |
| `minio` | Stockage verrouillé | racine MinIO | permanent |
| `minio-init` | Création du bucket verrouillé et de l'identité auditeur | racine MinIO, identité auditeur | ponctuel |
| `tests` (profil `test`) | Tests d'intégration | superutilisateur (création de `nexora_test` uniquement), tous les rôles | à la demande |
| `redis`, `mailpit`, `frontend` | Cache, e-mails, interface | aucun | permanent |

## Isolation des entreprises

Deux barrières indépendantes :

1. **Application** : l'entreprise vient uniquement du jeton signé ; l'appartenance est revérifiée en base à chaque
   requête ; tout modèle métier hérite de `TenantScopedModel`, dont le gestionnaire refuse de fonctionner sans
   entreprise active (`nexora/core/models.py`, `nexora/core/api.py`).
2. **PostgreSQL** : `ENABLE` + `FORCE ROW LEVEL SECURITY` sur chaque table ayant `tenant_id` ; les politiques comparent
   `tenant_id` à `app.tenant_id`, posé avec `set_config(..., true)` (portée : la transaction) au début de chaque
   requête (`nexora/core/context.py`, `nexora/core/rls.py`).

Garde-fous complémentaires :
- toute requête SQL hors transaction sur les connexions applicatives est refusée, sauf les lectures techniques exactes
  (`nexora/core/guards.py`) ;
- clés étrangères composées `(tenant_id, id)` contre les liens entre entreprises ;
- les tables appartiennent à `nexora_owner` (sans connexion), filtré lui aussi grâce à `FORCE`.

## Rôles PostgreSQL et droits

| Rôle | Connexion | Usage | Droits (détail : série 13) |
| --- | --- | --- | --- |
| `nexora_owner` | non | Propriétaire des tables | Filtré par RLS (`FORCE`) ; aucun droit par défaut pour les autres rôles |
| `nexora_migrate` | oui | Migrations (service `migrate`) | Prend `nexora_owner` (`options role=`) |
| `nexora_app` | oui | API | Droits explicites par table (voir ci-dessous) |
| `nexora_platform` | oui | Console Nexora | Métadonnées de `tenants` ; statut en écriture ; journal (ajout, lecture) |
| `nexora_auditor` | oui | Vérificateur | Lecture : `audit_log`, `audit_chain_head`, `tenants` (id, statut, date) |

Droits de `nexora_app` (migration `accounts/0004_least_privilege.py`) :

| Table | Droits | Protection |
| --- | --- | --- |
| `users` | SELECT, INSERT, UPDATE | déclencheur `users_guard` : `is_platform_admin` non modifiable par l'application |
| `tenants` | SELECT, INSERT ; UPDATE de `name`, `niu`, `sectors`, `updated_at` | statut et compteurs non modifiables |
| `establishments` | SELECT, INSERT, UPDATE | RLS ; pas de suppression |
| `memberships` | SELECT, INSERT ; UPDATE de `default_establishment_id` | RLS : ajout seulement pour une entreprise vide ; modification de sa propre ligne |
| `audit_log` | SELECT, INSERT | déclencheurs : ni modification, ni suppression |
| `otp_totp_totpdevice` | SELECT, INSERT, UPDATE, DELETE | RLS par utilisateur |
| `mfa_recovery_code` | SELECT, INSERT, UPDATE, DELETE | RLS par utilisateur |
| `token_blacklist_outstandingtoken` | SELECT, INSERT | RLS par utilisateur ; pas de modification |
| `token_blacklist_blacklistedtoken` | SELECT, INSERT | RLS via le jeton parent |
| `django_migrations`, `auth_permission`, `django_content_type` | SELECT | lecture seule |
| autres (`auth_group*`, `security_*`, `audit_chain_head`) | aucun | — |

## Tables de la phase 1

| Table | Portée | Protection |
| --- | --- | --- |
| `tenants` | entreprise | RLS ; droits par colonne |
| `establishments` | entreprise | RLS ; pas de suppression |
| `memberships` | entreprise | RLS ; clé composée vers l'établissement ; pas d'élévation de rôle |
| `users` | globale | déclencheur sur `is_platform_admin` ; pas de suppression |
| `otp_totp_totpdevice`, `mfa_recovery_code` | utilisateur | RLS par utilisateur |
| `token_blacklist_*` | utilisateur | RLS par utilisateur |
| `audit_log`, `audit_chain_head` | entreprise ou plateforme | RLS ; ajout seul ; chaînage calculé par la base |
| `security_ddl_log`, `security_session_log` | sécurité | propriétaire `postgres` ; journalisation (aucun droit applicatif) |

## Flux d'authentification

1. `POST /api/auth/login` : mot de passe. Verrou par couple (compte, IP). Réponse : `mfa_required` et un jeton
   d'étape signé (5 min).
2. `POST /api/auth/totp/verify` (ou `/totp/confirm` à la première configuration) : code TOTP **ou** code de secours.
   Verrou TOTP par compte et limite par IP. Réponse : jeton d'accès (15 min) et cookie de renouvellement.
3. `POST /api/auth/token/refresh` : rotation ; jeton déjà utilisé = fermeture de toutes les sessions.
4. `POST /api/auth/totp/recovery-codes` : régénération, exige un code TOTP actuel.

## Journal et site B

- Chaque écriture ajoute une entrée chaînée par la base (numéro, horodatage, empreinte SHA-256).
- Le service `auditor` crée un point de contrôle signé (Ed25519) toutes les 15 min dans le bucket MinIO verrouillé,
  et vérifie la chaîne toutes les heures (voir [journal-des-actions.md](journal-des-actions.md)).

## Points d'API (phase 1)

| Méthode et chemin | Rôle |
| --- | --- |
| `POST /api/auth/register` | Crée l'entreprise, le premier établissement et le Propriétaire |
| `POST /api/auth/login`, `/totp/setup`, `/totp/confirm`, `/totp/verify` | Connexion en deux étapes |
| `POST /api/auth/totp/recovery-codes` | Régénère les codes de secours (code TOTP requis) |
| `POST /api/auth/token/refresh`, `/logout` | Session (cookie HttpOnly, rotation, détection du rejeu) |
| `GET /api/auth/me`, `POST /api/auth/switch-tenant`, `PUT /api/auth/me/default-establishment` | Profil, entreprise active, établissement par défaut |
| `POST /api/auth/password/forgot`, `/password/reset` | Mot de passe oublié |
| `GET/PATCH /api/tenant/`, `GET /api/tenant/establishments[/<id>]`, `GET /api/tenant/export` | Entreprise |
| `GET /api/audit/entries` | Journal (lecture seule, Propriétaire) |
| `GET /api/platform/tenants`, `POST .../suspend`, `.../reactivate` | Console Nexora |

Le schéma OpenAPI complet est servi sur `/api/schema`.
