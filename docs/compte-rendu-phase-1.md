# Compte rendu — Phase 1 (état vérifié au 2026-12-17)

**Conclusion : PHASE 1 NON TERMINÉE – ACTION(S) REQUISE(S).**

Les contrôles techniques locaux sont validés (pile Docker, MinIO, série 17, suite backend, PITR). Trois critères
obligatoires restent ouverts et exigent une action humaine : la validation actionlint, l'exécution des workflows GitHub
Actions (aucun dépôt GitHub configuré sur ce poste), et la génération de la clé du journal signé (parts de secours à
conserver par des personnes distinctes). Détail dans la section 6.

Chaque affirmation indique si elle a été **exécutée** (et avec quel résultat), ou seulement **lue**.

## 1. Architecture finale

| Composant | Réalisation | Vérification |
| --- | --- | --- |
| API | Django 6.1 + DRF, image `backend/Dockerfile` (cibles `runtime` et `dev`), Python 3.13.18 épinglé par digest | Exécuté |
| Base | PostgreSQL 18.7 (`infra/db/Dockerfile`, image épinglée par digest), rôles séparés, RLS | Exécuté (série 4, 13 ; permissions par rôle) |
| Migrations | Service `migrate` ponctuel, rôle de migration seul, code 0 | Exécuté |
| Cache / limites | Redis 7.4 (digest épinglé) | Démarré |
| E-mails de test | Mailpit v1.35.1 (digest épinglé) | Healthy |
| Sauvegardes | pgBackRest 2.60.1 (service `backup`), dépôt chiffré + copie « hors ligne » simulée sur le même disque | Exécuté (section 4) |
| Stockage du journal | MinIO communautaire compilé depuis un tag publié, sans maintenance amont (voir `docs/stockage-audit-minio.md`) | Exécuté (série 17) |
| Initialisation MinIO | `minio-init` : bucket verrouillé, identité auditeur à politique minimale | Code 0, relance idempotente |
| Journal signé | Service `auditor` : identité PostgreSQL `nexora_auditor` et identité MinIO auditeur | **En attente de la clé** (section 6) |
| Frontend | PWA React/TypeScript (Vite, polling activé en local) | Lint, tsc, build, Vitest OK |

Séparation des identifiants (vérifiée par la série 16 et par le contenu de `docker-compose.yml`) : `backend` ne reçoit ni
superutilisateur PostgreSQL, ni rôle de migration, ni racine MinIO, ni identité auditeur. La racine MinIO va à `minio`
et `minio-init`. L'identité auditeur va à `minio-init`, `auditor` et au seul service `tests` (profil `test`, série 17).

## 2. État des services (contrôlé le 2026-12-17)

| Service | État | Remarque |
| --- | --- | --- |
| `db` | Up, healthy (PostgreSQL 18.7) | Volume `nexora-business_pgdata` conservé |
| `redis` | Up | |
| `mailpit` | Up, healthy | |
| `migrate` | Exited 0 | Ponctuel, comme prévu |
| `backend` | Up | Santé de l'API vérifiée en phase précédente |
| `frontend` | Up | Lint, tsc, build et Vitest vérifiés |
| `backup` | Up | Archivage WAL et sauvegarde complète vérifiés |
| `minio` | Up, healthy | Healthcheck `curl /minio/health/live` |
| `minio-init` | Exited 0 | Relancé : sortie 0, aucune erreur |
| `auditor` | Up, **opérationnel** : points signés avec la clé `k2026-12-r1`, `audit_verify` : « Journal intègre », code 0 | Clé créée par le responsable (3 parts conservées séparément, parts non communiquées) |

Volumes Docker conservés : `pgdata`, `pgsocket`, `backup_siteb`, `minio_siteb`, `audit_keys_siteb`, `frontend_modules`.
Aucun volume supprimé, aucun `prune`, aucun `down -v`.

## 3. Résultats d'exécution

| Contrôle | Résultat |
| --- | --- |
| Suite backend complète, dans Docker, MinIO réel inclus (`-m "not pgbouncer and not backup"`) | **241 réussis, 0 échec** (2 désélectionnés) |
| Série 17 (MinIO réel) | **7 réussis, 0 échec** (détail section 5) |
| Série 16 (configuration) | 27 réussis |
| Séries 8, 14 (journal, procédure de clé) | Réussies dans la suite complète |
| Séries 12 et 18 (TOTP, codes de secours, réglage du compte) | Réussies dans la suite complète |
| Ruff (lint et format), backend et scripts | Réussi (89 fichiers) |
| Migrations : `makemigrations --check` | Aucune modification manquante (vérifié précédemment, aucune migration ajoutée depuis) |
| Frontend : lint, `tsc -b`, Vitest (3/3), `vite build` | **Tous réussis** (codes 0, exécutés dans le conteneur `frontend`) |
| Parcours navigateur E2E | 10 exécutions consécutives réussies avant la modification du stockage ; **non relancé** depuis (le frontend et l'authentification n'ont pas changé) |
| PgBouncer | **Non exécuté** : absent de la pile locale (job CI prévu) |
| Test de sauvegarde unitaire `test_09` (marqueur `backup`) | Non exécuté dans le conteneur de test (pgBackRest absent de l'image de test) ; couvert par la démonstration PITR |

Historique : la suite a compté 240 réussis avant la correction du marqueur de suppression (section 5), puis 241 après.

## 4. Sauvegarde et restauration PITR

**Exécutée le 2026-12-17**, dans un conteneur jetable sans réseau (PostgreSQL 18.7, pgBackRest 2.60.1). Résultat :
**CONFORME**, code 0. Procès-verbal : `docs/proces-verbaux/2026-12-17-pitr-conteneur-jetable.md`.

Mesures réelles : sauvegarde complète chiffrée en 9,5 s ; retard de réplique de 1 s ; bascule en 303 ms sans perte
(221/221 ventes) ; restauration PITR à 14:32:50 en 9 s (110/110 ventes de A retrouvées, 110 de B intactes) ; restauration
depuis la copie hors ligne avec clé de secours en 7 s.

Limites : la « suppression refusée » de la copie hors ligne repose sur des permissions en lecture seule (preuve faible,
non équivalente à un support déconnecté) ; un seul hôte ; activité simulée de 120 s.

Le scénario n'a pas été exécuté dans les volumes de travail : il crée ses propres serveurs temporaires.

## 5. Stockage du journal : MinIO communautaire et série 17

- Tag : `RELEASE.2025-10-15T17-29-55Z`, commit `9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a` (vérifié à la construction).
- Client `mc` : tag `RELEASE.2025-08-13T08-35-41Z`, commit `7394ce0dd2a80935aded936b09fa12cbb3cb8096` (vérifié).
- Méthode : compilation Go (`CGO_ENABLED=0`, `-trimpath`), sans modification du code. Image `infra/minio/Dockerfile`.
- Licence : **AGPL-3.0**.
- **Statut de maintenance : aucun.** Le dépôt amont est archivé, aucun correctif de sécurité n'est attendu.

Série 17, exécutée dans la stack Docker : `test_bucket_has_object_lock_and_versioning`,
`test_auditor_writes_a_checkpoint_once_through_the_application_store`,
`test_a_raw_overwrite_creates_a_visible_second_version`, `test_auditor_cannot_delete_checkpoints`,
`test_auditor_cannot_reconfigure_the_bucket`, `test_even_root_cannot_delete_a_locked_version`,
`test_root_delete_marker_hides_nothing_silently`. **7/7 réussis.**

**Faille trouvée et corrigée pendant cette vérification.** Le vérificateur ne lisait que les objets courants : un marqueur
de suppression posé par la racine faisait disparaître un point de contrôle sans alerte. Le stockage S3 lit désormais les
marqueurs (`deleted_keys`) et le vérificateur signale `checkpoint_deleted`. **Limite** : cette détection a un test au niveau
du stockage, mais pas de test automatisé du vérificateur complet.

Alternatives écartées (détail dans `docs/stockage-audit-minio.md`) : SeaweedFS (l'identité « écriture » peut supprimer),
MinIO AIStor (licence commerciale), RustFS (non vérifié).

## 6. Actions restantes

| # | Action | Responsable | Pourquoi bloquant |
| --- | --- | --- | --- |
| A | ~~Générer la clé du journal~~ **Fait le 2026-12-18** : clé `k2026-12-r1`, 3 parts conservées à 3 endroits distincts par le responsable | Patrick | Clos |
| B | ~~Exécuter actionlint~~ **Fait le 2026-12-18** : actionlint 1.7.7 (image officielle) relancé après correction ; sortie vide, code 0 | Patrick | Clos |
| C | Indiquer l'URL du dépôt GitHub Nexora Business et autoriser un push sur la branche `validation/phase-1-2026-12-17` | Patrick | Le remote `origin` pointe vers `/home/claude/nexora-business`, absent de ce poste ; aucun dépôt GitHub n'est configuré. L'owner n'est pas déterminable sans lui |
| D | Décider du sort des éléments hors dépôt : `nexora-tools\quarantine-split-path-2026-12-17\`, `nexora-tools\backup-dotenv.before-throttle` (**contient des secrets**), `nexora-tools\seaweed-spike\`, `nexora-tools\pinned-minio\` | Patrick | Conservés intacts ; aucune suppression sans accord |
| E | Décider du `.wslconfig` (mémoire) | Patrick | Hors critères de clôture ; nécessite un arrêt de WSL |
| F | Validation juridique de la licence AGPL-3.0 et décision sur le maintien de MinIO communautaire | Patrick, avec un juriste | Voir section 7 |

## 7. Risques résiduels et classification

**Techniquement validé** : séparation des identifiants par service ; moindre privilège PostgreSQL ; TOTP, codes de secours
et verrous ; stockage verrouillé (série 17, 7/7) ; PITR réelle sur PostgreSQL 18.7 ; suite backend 241/0 ; frontend.

**Adapté à la recette locale** : MinIO communautaire sans maintenance amont ; secrets dans `.env` local ; copie « hors
ligne » sur le même disque ; limites de débit assouplies en local seulement (valeurs de production inchangées, garde-fou
testé) ; secrets de CI ajoutés dans le workflow (valeurs factices, services jetables sur les runners).

**À décider avant exploitation commerciale** : remplacement ou support externe de MinIO ; coffre de secrets pour
`.env` ; sauvegarde réellement externe (autre site, support déconnecté) ; procédure de restauration en production ; choix
de la politique de conservation (3650 jours configurés).

**À valider juridiquement** : AGPL-3.0 (usage interne non modifié : pas de publication de code ; un service modifié proposé
au réseau à des tiers impose la publication des modifications).

**Non bloquant pour la clôture technique, à traiter ensuite** : vérificateur de bout en bout pour `checkpoint_deleted` ;
rotation de la clé de test `k2026-12` (à ne plus utiliser) ; 4 avis modérés `npm audit` dans des outils de build de
développement (aucune correction non disruptive) ; caractères mal décodés dans les commentaires de `scenario-pitr.sh`
(cosmétique).

## 8. Critères de clôture

| Critère | État |
| --- | --- |
| A. Pile complète démarrée, santé vérifiée, journal signé opérationnel | **Atteint** (auditeur opérationnel depuis la clé `k2026-12-r1`) |
| B. Sécurité : identifiants séparés, permissions MinIO et PostgreSQL | **Atteint** (séries 13, 16, 17) |
| C. Tests : suite backend, frontend, série 17, TOTP | **Atteint localement** ; PgBouncer et test de sauvegarde unitaire non exécutés |
| D. Sauvegardes : restauration réelle et PITR | **Atteint localement** (section 4) |
| E. CI GitHub verte avec actionlint | actionlint **validé** (code 0 après correction) ; CI GitHub **non atteinte** (action C) |
| F. Documentation alignée sur l'architecture réelle | **Atteint** (ce document, `securite.md`, `sauvegarde-restauration.md`, `installation.md`, `stockage-audit-minio.md`, ADR 0008, README) |

## 9. Procédure de démarrage

Voir `docs/installation.md`. Résumé : `.env` vérifié par `scripts/verifier_env.py` ; `docker compose -p nexora-business up -d --build db redis mailpit minio minio-init` ;
`migrate` (code 0) ; `backend frontend backup` ; clé du journal par Patrick (action A) puis `auditor` ; tests dans le
conteneur `tests` avec `-m "not pgbouncer and not backup"`.

## 10. Branche et dépôt

- Branche locale `validation/phase-1-2026-12-17`, commit `c21f314` (et ce compte rendu dans le commit suivant).
- `main` inchangé (`d042b68`). Branche de sauvegarde `backup/avant-correction-phase1` conservée.
- Aucun push, aucune fusion, aucun déploiement, aucune publication.
- Fichiers hors dépôt intacts (section 6, action D). Aucun secret affiché ni copié dans le dépôt.

## 11. Mise à jour du 2026-12-18 : isolation des tests MinIO

- **Bucket et identité de test séparés** : `nexora-test-checkpoints`, identité `nexora-test`, politique dédiée
  (`infra/minio/test-policy.json`). Secrets de test générés par le générateur cryptographique du système, écrits dans
  `.env` (ignoré par Git), jamais affichés.
- **Permissions mesurées** (sondes sans écriture) : l'identité auditeur lit la production et ne voit pas le bucket de
  test ; l'identité de test voit le bucket de test et ne voit pas la production. Politique auditeur inchangée
  (identique sémantiquement à la référence).
- **Série 16** : 29 réussis. **Série 17** : 10 réussis, dont 3 nouveaux tests d'isolation.
- **Suite complète** : 246 réussis, 0 échec (`-m "not pgbouncer and not backup"`).
- **Journal** : `audit_verify` « Journal intègre », code 0. Compteurs du bucket de production inchangés (44 objets,
  53 versions).
- **actionlint 1.7.7** : sortie vide, code 0.
- **Rétention de test** : 1 jour, mode COMPLIANCE conservé (`stockage-audit-minio.md`, sections 7 et 8).
- **Limite toujours ouverte** : la racine MinIO, nécessaire à la série 17, a une portée globale sur le serveur. Une
  isolation complète demande un serveur MinIO distinct pour les tests.
- **Toujours ouvert pour la clôture** : exécution des workflows GitHub (aucun dépôt distant validé ; action C).
  La Phase 1 n'est **pas** déclarée terminée.
## 12. Mise à jour du 2026-12-18 (2) : isolation MinIO

- Détail, preuves positives et négatives, limites : `docs/stockage-audit-minio.md`, section 10.
- Résultats : suite backend 247 réussis, 2 non exécutés (identité privilégiée de test absente, décision requise) ;
  série 16 : 30 réussis ; série 17 : 10 réussis, 2 non exécutés ; falsification du journal détectée (séries 8 et 14) ;
  `audit_verify` : intègre ; sauvegardes : intactes et vérifiées ; actionlint : voir section 11.
- **Phase 1 non terminée** : une preuve obligatoire manque (identité privilégiée de test), et la CI GitHub n'est pas exécutée.
## 13. Validation GitHub Actions (2026-12-21)

- Dépôt : `https://github.com/pat237-tech/nexora-business` (dépôt au format SHA-256). Branche : `validation/phase-1-2026-12-17`.
- Commit validé : `f629c74252f146d5b0a2b5e66cebb9814d676435e61cce44beee3c0b79c94de4`. Run : `50826940790`.
- Résultats, job par job : qualité backend, tests backend (PostgreSQL 18, PgBouncer, MinIO, RLS), sauvegarde et PITR,
  frontend (lint, tests, build, audit), parcours navigateur (E2E), Docker Compose (configuration, images, tests de pile) :
  **6 réussis sur 6**.
- Corrections nécessaires pour y parvenir (aucun test supprimé, aucune exclusion ajoutée) :
  - `actions/checkout@v4` remplacé par `@v7` : v4 initialise un dépôt SHA-1, donc ne peut pas lire un dépôt SHA-256 ; v7
    détecte le format automatiquement (vérifié dans le code de v7.0.1).
  - Scénario PITR : exécuté sous le compte `postgres` (le scénario crée une base dont le seul rôle est `postgres`), depuis
    une copie dans `/tmp` ; le dossier de travail ne se trouve plus sous `/home` (protégé par le garde-fou).
  - Pile : le service `backup` démarre juste après `db` et son dépôt pgBackRest est vérifié avant les migrations ; le
    dossier `var/backup-offline` est préparé avant le démarrage. Sans ce dépôt, l'archivage WAL de `db` tuait l'archiveur
    (`archive command was terminated by signal 3`) et PostgreSQL entrait en récupération.
- Limites de ce constat : l'ordre de démarrage et la préparation du dossier ont été corrigés ensemble ; le dossier n'a pas
  été reproduit isolément, et l'effet individuel de chaque correction n'a pas été isolé.
- Avertissements non bloquants : actions `upload-artifact@v4`, `setup-python@v5`, `setup-node@v4` s'exécutent sous Node 24
  (avertissement de dépréciation de Node 20) ; à mettre à jour plus tard.

## 14. Verdict de clôture

Les critères techniques obligatoires sont satisfaits : pile démarrée, sécurité et séparation des identités vérifiées,
suite backend et frontend vertes, PITR démontrée, actionlint validé, CI GitHub verte sur le commit final.

Restent des décisions humaines, hors contrôles automatisés : validation par le responsable du compromis TOTP et de la
politique de sauvegarde externe (section 8 du compte rendu), et choix de publier les secrets de CI dans les secrets GitHub
et d'épingler les images du workflow (voir les risques résiduels).