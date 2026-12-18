# Stockage verrouillé du journal d'audit : MinIO communautaire compilé

Ce document décrit le stockage réellement installé et testé. Il ne présente **pas** MinIO comme un produit maintenu
par son éditeur : voir la section « Statut de maintenance ».

## 1. Choix et critères

Le journal d'audit est écrit dans un stockage où un point de contrôle, une fois déposé, ne peut être ni supprimé ni
remplacé, même par l'administrateur du stockage. Les critères obligatoires sont ceux de la série 17
(`backend/tests/test_17_object_store_minio.py`), exécutée sans modification :

1. Verrouillage d'objets en mode COMPLIANCE et versioning activés sur le bucket.
2. Écriture unique d'un point de contrôle (refus d'écraser un objet existant).
3. Une écriture brute crée une seconde version visible (modification détectable).
4. L'identité auditeur ne peut pas supprimer de point de contrôle.
5. L'identité auditeur ne peut pas reconfigurer le bucket.
6. Même le compte racine ne peut pas supprimer une version verrouillée.
7. Un marqueur de suppression posé par la racine est détecté par le stockage (`deleted_keys`), et la version verrouillée
   subsiste. Ce critère a été ajouté après une faille détectée (voir section 3).

Alternatives évaluées :

| Solution | Résultat | Décision |
| --- | --- | --- |
| SeaweedFS 4.58 (Apache-2.0) | Protège les versions verrouillées, mais l'identité « écriture » inclut la suppression : une suppression sans version crée un marqueur de suppression accepté. Critère 4 non satisfait. | Écartée |
| RustFS 1.0.7 (Apache-2.0) | Documentation WORM introuvable (404) ; aucun test réel. | Non retenue, non vérifiée |
| MinIO AIStor | Licence commerciale, édition gratuite limitée au mono-nœud, tarifs non publiés. | Non retenue (décision commerciale) |
| **MinIO communautaire compilé depuis un tag publié** | Série 17 : 6/6 réussis, tests inchangés. | **Retenue pour la recette locale**, avec les limites de la section 5 |

## 2. Version installée

| Élément | Valeur |
| --- | --- |
| Dépôt amont | https://github.com/minio/minio (archivé) |
| Tag | `RELEASE.2025-10-15T17-29-55Z` |
| Commit vérifié au build | `9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a` (contrôle explicite dans le Dockerfile) |
| Client `mc` | https://github.com/minio/mc (archivé), tag `RELEASE.2025-08-13T08-35-41Z`, commit `7394ce0dd2a80935aded936b09fa12cbb3cb8096` (vérifié) |
| Méthode | Compilation depuis les sources : `CGO_ENABLED=0 go build -trimpath -ldflags "-s -w"`, sans modification du code |
| Compilateur | `golang:1.24.13-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac` (go.mod exige Go 1.24.0) |
| Image d'exécution | `debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e`, utilisateur non root (uid 10002) |
| Image locale | `nexora-business-minio:RELEASE.2025-10-15T17-29-55Z`, identifiant `e687c410e154` |
| Fichier | `infra/minio/Dockerfile` (cibles `minio`) |

Limite de traçabilité : le binaire compilé avec `-ldflags "-s -w"` n'embarque pas la chaîne de version habituelle
(`minio --version` affiche `DEVELOPMENT.GOGET`). La provenance repose donc sur le commit vérifié pendant la construction
de l'image, pas sur la sortie de `--version`.

Pourquoi compiler : les images `minio/minio` et `minio/mc` ne sont plus publiées sur Docker Hub, et `dl.min.io` répond
`410 Gone`. Ces références avaient été retirées des workflows.

## 3. Résultats de vérification

| Contrôle | Résultat | Date |
| --- | --- | --- |
| Série 17 dans la stack Docker (`tests` → `minio:9000`), avant correction de la suppression par marqueur | 6 réussis, 0 échec | 2026-12-17 |
| Série 17 après ajout du test de marqueur de suppression (7 tests) | **7 réussis, 0 échec** (avec la série 14 et la série 16 : 55 réussis) | 2026-12-17 |
| Série 17 sur le même binaire compilé, hors Docker (MinIO sur 127.0.0.1:9300) | 6 réussis, 0 échec | antérieur à la stack Docker (sans le test ajouté) |

**Faille trouvée et corrigée pendant cette vérification.** Le vérificateur ne listait que les objets courants, donc un
marqueur de suppression posé par la racine faisait disparaître un point de contrôle sans alerte. Correction : le stockage
S3 lit désormais les marqueurs (`deleted_keys`), et le vérificateur signale `checkpoint_deleted`. Limite : cette
détection n'a pas de test automatisé de bout en bout (vérificateur complet) ; elle est couverte au niveau du stockage.
| Initialisation `minio-init` (bucket, identité, politique, vérifications) | Code 0, relance sans erreur | 2026-12-17 |
| Suite backend complète dans Docker (MinIO réel inclus) | 240 réussis, 0 échec | 2026-12-17 |

Série 17, noms exacts : `test_bucket_has_object_lock_and_versioning`,
`test_auditor_writes_a_checkpoint_once_through_the_application_store`,
`test_a_raw_overwrite_creates_a_visible_second_version`, `test_auditor_cannot_delete_checkpoints`,
`test_auditor_cannot_reconfigure_the_bucket`, `test_even_root_cannot_delete_a_locked_version`,
`test_root_delete_marker_hides_nothing_silently` (ajouté ensuite).

Identités : la racine (`MINIO_ROOT_*`) ne va qu'à `minio` et `minio-init`. Depuis le 2026-12-18, le service `tests` ne reçoit plus aucun identifiant racine (section 10).
L'identité auditeur (`MINIO_AUDITOR_*`) va à `minio-init` et `auditor` uniquement. Depuis le 2026-12-18, les tests utilisent l'identité `nexora-test` (section 7). La politique
`infra/minio/auditor-policy.json` ne contient ni `s3:DeleteObject` ni modification de bucket.

## 4. Statut de maintenance

- Le dépôt amont `minio/minio` est **archivé**. La dernière version publiée est celle de la section 2.
- **Aucun correctif de sécurité amont n'est attendu.** Toute faille découverte après cette date n'aura pas de correctif
  publié par l'éditeur. Il faut la traiter par une mise à niveau vers une autre solution, par une mesure de compensation
  ou par un arrêt du service.
- Ce choix est donc adapté à la **recette locale** et à la validation technique de la phase 1. Il ne constitue pas une
  solution de production pérenne.

## 5. Risques et décisions

| Catégorie | Constat | Statut |
| --- | --- | --- |
| Technique, validé | Critères 1 à 6 de la série 17 satisfaits sur un MinIO réel, dans la stack Docker | Validé |
| Technique, à traiter avant production | Pas de correctifs amont ; provenance limitée au commit vérifié ; `--version` non informatif | Décision requise avant exploitation (migration ou support externe) |
| Juridique | Licence AGPL-3.0. Usage interne non modifié : pas d'obligation de publication du code. Si le service est proposé à des tiers par le réseau avec une version modifiée, l'AGPL impose de publier ces modifications. | **Validation juridique requise** |
| Exploitation | Clés racine et auditeur dans `.env` (local) ; à déplacer vers un coffre de secrets en production | Décision requise avant exploitation |
| Exploitation | Le compte racine MinIO est utilisé par `minio` et `minio-init` seulement | Accepté en recette ; hors production |
| Reproductibilité | Image construite à partir de tags, pas d'image publiée et signée | Accepté ; à figer par un registre interne |

## 6. Procédure

```
docker compose build minio
docker compose up -d minio minio-init
docker compose --profile test run --rm tests pytest -q tests/test_17_object_store_minio.py
```

Le bucket `nexora-audit-checkpoints` est créé avec verrouillage d'objets (Object Lock) et versioning. Les points de
contrôle sont déposés par `auditor` avec l'identité `MINIO_AUDITOR_*`.

## 7. Isolation production / tests (2026-12-18)

| Élément | Production | Tests |
| --- | --- | --- |
| Bucket | `nexora-audit-checkpoints` | `nexora-test-checkpoints` (variable `NEXORA_MINIO_TEST_BUCKET`) |
| Identité | `nexora-auditor` (access key dans `MINIO_AUDITOR_ACCESS_KEY`) | `nexora-test` (access key dans `MINIO_TEST_ACCESS_KEY`) |
| Politique | `infra/minio/auditor-policy.json` (inchangée) | `infra/minio/test-policy.json` (même forme, bucket de test uniquement) |
| Verrouillage | Object Lock, mode COMPLIANCE | Object Lock, mode COMPLIANCE (identique) |
| Rétention des objets | 3650 jours (`NEXORA_AUDIT_S3_RETENTION_DAYS`) | 1 jour (`NEXORA_MINIO_TEST_RETENTION_DAYS`) |
| Écrit par | service `auditor`, toutes les 15 min | série 17 uniquement |
| Secrets | `.env` : `MINIO_AUDITOR_*` | `.env` : `MINIO_TEST_*` (générés, distincts) |
| Reçoivent le secret | `minio-init`, `auditor` | `minio-init`, `tests` (profil test) |

**Permissions, mesurées le 2026-12-18** (sondes sans écriture : un condensat faux donne `BadDigest` si l'écriture
est autorisée, `AccessDenied` si elle est refusée ; rien n'est écrit dans les deux cas) :

| Identité → bucket | Lecture | Écriture |
| --- | --- | --- |
| auditeur → production | OK | autorisée (`BadDigest`) |
| auditeur → test | refusée | refusée |
| test → test | OK | autorisée (`BadDigest`) |
| test → production | refusée | refusée |

La politique auditeur est **sémantiquement identique** à celle d'avant l'introduction du bucket de test (comparée
action par action, empreinte de référence conservée hors dépôt). Les compteurs du bucket de production sont restés à
44 objets et 53 versions pendant les tests.

**Limite résiduelle : la racine MinIO est partagée entre production et stockage de test sur le même serveur.** Le service `tests` ne la reçoit plus. Les deux tests qui exigent une identité privilégiée de test ne sont donc pas exécutés (section 10). Une isolation complète au niveau du serveur reste une décision à prendre (serveur distinct).

## 8. Rétention du bucket de test

- **Pourquoi 1 jour et non 30.** Le verrouillage COMPLIANCE est conservé : la série prouve toujours qu'une version
  verrouillée ne peut être supprimée, même par la racine, pendant la durée du test. Une rétention plus courte suffit
  pour cette preuve, et limite l'accumulation.
- **Accumulation résiduelle.** Chaque exécution ajoute quelques objets (4 courants et 7 versions à ce jour). Après
  expiration, ils restent dans le bucket : aucune règle d'expiration n'est configurée, et aucun objet n'a été supprimé.
- **Nettoyage (non implémenté).** Une suppression des objets de test expirés, réalisée par la racine sur le seul bucket
  de test, est possible après expiration. Elle n'est pas automatisée : elle demande une décision explicite.
- **Objets historiques de production.** Les objets de test écrits avant cette séparation (préfixe `tests/`, verrouillés
  30 jours) restent dans `nexora-audit-checkpoints` jusqu'à leur expiration. Ils n'affectent pas la vérification du
  journal, qui ne lit que son propre préfixe. Aucun objet n'a été supprimé.

## 9. Différences à retenir entre production et tests

1. Les tests n'utilisent **jamais** l'identité auditeur, ni son bucket.
2. La rétention est plus courte en test : ne pas en déduire qu'un stockage de production peut l'être.
3. La racine MinIO est partagée entre production et stockage de test sur le même serveur ; les tests ne la détiennent plus. Point à traiter avant toute
   exploitation.
4. Les secrets de test ne doivent jamais être réutilisés en production ; ils sont générés localement et ne figurent pas
   dans le dépôt.
## 10. Architecture définitive et preuves (2026-12-18)

### 10.1 Architecture

Un seul serveur MinIO (`minio`), deux espaces de stockage séparés par bucket et par identité :

| Espace | Bucket | Identité | Politique | Écrit par |
| --- | --- | --- | --- | --- |
| Production (journal) | `nexora-audit-checkpoints` | `nexora-auditor-…` | `nexora-auditor` (lecture, écriture, pas de suppression) | `auditor` |
| Tests | `nexora-test-checkpoints` | `nexora-test-…` | `nexora-test` (même forme, ce seul bucket) | série 17 |

Les deux buckets ont le verrouillage d'objets activé et le versioning actif (vérifié par l'API S3 le 2026-12-18).

Qui détient quoi :

| Identifiant | Services | Accès à la production | Accès aux tests |
| --- | --- | --- | --- |
| Racine MinIO | `minio`, `minio-init` | oui (administration) | oui (administration) |
| Identité auditeur | `auditor`, `minio-init` | oui (écriture, lecture) | **non** |
| Identité de test | `minio-init`, `tests` | **non** | oui (écriture, lecture) |

Le service `tests` ne reçoit **aucun identifiant racine** et **aucun identifiant auditeur**. Il est vérifié par la série 16
(`test_tests_service_receives_no_minio_root_credentials`, `test_minio_auditor_identity_is_limited_to_auditor_and_init`).

### 10.2 Preuves positives et négatives (exécutées)

Sondes en ligne de commande, avec l'identité de test (`mc`) :

| Contrôle | Résultat obtenu |
| --- | --- |
| P1 lire le bucket de test | OK |
| P2 écrire un objet dans le bucket de test | OK |
| N1 lire le bucket de production | refusé : « Access Denied » |
| N2 rendre le bucket de test public (`anonymous set download`) | refusé : « Access Denied » |
| N3 suspendre le versioning du bucket de test | refusé : « Access Denied » |
| N4 créer une politique IAM | refusé : « Access Denied » |
| N5 s'attacher la politique `readwrite` | refusé (code 1) ; la politique de l'identité de test reste `nexora-test` seule |
| N6 lister les utilisateurs (administration) | refusé : « Access Denied » |
| N7 créer un utilisateur (administration) | refusé (code 1) |

Après ces sondes, aucune politique ni aucun utilisateur sonde n'existe sur le serveur.

Sondes d'écriture (SDK, condensat volontairement faux : `BadDigest` si l'écriture est autorisée, `AccessDenied` sinon ;
rien n'est écrit dans les deux cas) :

| Identité → bucket | Lecture | Écriture |
| --- | --- | --- |
| auditeur → production | OK | autorisée (`BadDigest`) |
| auditeur → test | refusée | refusée |
| test → test | OK | autorisée (`BadDigest`) |
| test → production | refusée | refusée |

MinIO vérifie l'autorisation avant le condensat : un `AccessDenied` sur le bucket de test pour l'auditeur n'est donc pas
un artefact de la sonde.

### 10.3 Tests automatisés

- **Suite backend complète, Docker** : 247 réussis, 2 non exécutés (`-m "not pgbouncer and not backup"`).
- **Série 16** : 30 tests, tous réussis (dont 2 nouveaux : absence de racine dans `tests`, bucket et politique de test).
- **Série 17** : 12 tests, 10 réussis, 2 non exécutés. Les 10 réussis incluent :
  - écriture unique et refus d'écraser, réécriture visible, suppression refusée à l'auditeur, reconfiguration refusée ;
  - lecture et écriture de l'identité de test sur son bucket ;
  - refus de lecture et d'écriture sur la production pour l'identité de test ;
  - refus de modifier la politique du bucket et la configuration de verrouillage ;
  - refus de lire la politique du bucket de production.
- **Non exécutés, avec motif** (`SKIPPED`, motif affiché) : `test_privileged_identity_cannot_delete_a_locked_version` et
  `test_privileged_delete_marker_hides_nothing_silently`. Ils prouvent qu'une identité à droits étendus ne supprime pas une
  version verrouillée, et exigent une identité privilégiée de test (`NEXORA_MINIO_TEST_PRIVILEGED_*`). Aucune n'a été
  créée. **C'est une preuve obligatoire manquante.**

### 10.4 Journal d'audit et falsification

- `audit_verify` sur le journal de production : « Journal intègre », code 0. Aucune entrée modifiée.
- Détection d'une modification frauduleuse : les tests existants (série 8 et série 14), exécutés sur la base de test
  jetable avec le vrai stockage et le vrai vérificateur, réussissent :
  - `test_single_modified_entry_is_detected` : une entrée modifiée sans recalcul est signalée (`hash_mismatch`,
    `db_differs_from_checkpoint`) ;
  - `test_fifty_entries_rewritten_with_recomputed_chain_is_detected` : cinquante entrées réécrites avec une chaîne recalculée
    sont signalées par la comparaison externe ;
  - `test_tampered_content_without_resigning_is_a_signature_failure`.
  Aucune altération n'a été faite sur la base de production.

### 10.5 Sauvegardes et stack

- pgBackRest : `status: ok`, trois jeux présents et inchangés (`20261217-100521F` sur repo1, `20261218-141920F` sur
  repo1, `20261218-141928F` sur repo2). `pgbackrest verify` : code 0.
- Backend, frontend (HTTP 200), Redis (PONG), Mailpit, PostgreSQL, MinIO, auditeur, sauvegarde : tous démarrés.
- Script de redémarrage : vérifié en simulation uniquement (aucun démarrage).

### 10.6 Limites restantes

1. **Identité privilégiée de test absente** : deux tests obligatoires ne sont pas exécutés (section 10.3). Décision requise :
   autoriser la génération d'une troisième identité de test, à droits S3 étendus sur le seul bucket de test et sans droits
   d'administration, ou accepter l'absence de cette preuve.
2. **Racine partagée au niveau serveur** : `minio` et `minio-init` détiennent la racine, qui a une portée globale. Les tests
   ne la détiennent plus, mais une isolation complète demanderait un serveur distinct (décision).
3. **Accumulation dans le bucket de test** : à ce jour, 15 objets et 23 versions. Aucune expiration n'est configurée.
   Le nettoyage est une décision à prendre.
4. **Objets de test historiques** dans le bucket de production (préfixe `tests/`, verrouillés 30 jours) : conservés, aucun
   objet supprimé.
5. **Traçabilité** : la clé d'accès de test (identifiant, pas le secret) est apparue dans une sortie de journal
   d'initialisation pendant ce travail.
6. **CI** : le job `backend-tests` échouera sur les deux tests non exécutés, car sa règle interdit les tests ignorés. Ce
   comportement est voulu. Le workflow n'a pas été exécuté sur GitHub.
## 11. Identité privilégiée de test : état définitif (2026-12-18)

Ce qui précède est mis à jour par cette section : la section 10 décrivait l'état avant l'ajout de l'identité privilégiée.

### 11.1 Trois identités, trois périmètres

| Identité | Bucket | Permissions | Administration | Reçoit le secret |
| --- | --- | --- | --- | --- |
| `nexora-auditor-…` | production | lecture, écriture, pas de suppression (`nexora-auditor`) | non | `minio-init`, `auditor` |
| `nexora-test-…` | test | lecture, écriture (`nexora-test`) | non | `minio-init`, `tests` |
| `nexora-test-privileged-…` | test seul | objets étendus : écriture, lecture, suppression de version, contournement de rétention gouvernance ; **aucune** action de configuration de bucket (politique, versioning, verrouillage, suppression du bucket) | non | `minio-init`, `tests` |

Racine MinIO : `minio` et `minio-init` seulement. Le service `tests` ne reçoit aucun identifiant racine ni auditeur.
Politiques présentes sur le serveur : celles de MinIO fournies d'origine, et les trois politiques du projet. Chaque
identité ne porte que sa politique (vérifié par `mc admin user info`).

### 11.2 Les deux tests COMPLIANCE

| Test | Résultat |
| --- | --- |
| `test_privileged_identity_cannot_delete_a_locked_version` | **réussi** : suppression de la version verrouillée refusée |
| `test_privileged_delete_marker_hides_nothing_silently` | **réussi** : marqueur de suppression posé, version verrouillée toujours présente, marqueur détecté par le stockage |

Contrôle de cause (exécuté, pas seulement déclaré) : la même identité **supprime une version non verrouillée** (contrôle
positif, test `test_privileged_control_deletes_an_unlocked_version`). Le refus sur la version verrouillée tient donc au
verrouillage, pas à un manque de droits. Le message renvoyé par MinIO est :

> `InvalidRequest: Object is WORM protected and cannot be overwritten`

Le contournement `BypassGovernanceRetention` est aussi refusé avec ce message : en mode COMPLIANCE, il ne fonctionne pas.

### 11.3 Sondes de l'identité privilégiée (exécutées)

| Contrôle | Résultat |
| --- | --- |
| C+ supprimer une version non verrouillée | OK |
| N1 supprimer une version verrouillée COMPLIANCE | refusé (`WORM protected`) |
| N2 idem avec `BypassGovernanceRetention` | refusé (`WORM protected`) |
| N3 poser un marqueur de suppression | OK ; la version verrouillée reste présente (N4 : présente) |
| N5 lire la production | refusé (`AccessDenied`) |
| N6 écrire dans la production (condensat faux) | refusé (`AccessDenied`) |
| N7 modifier la politique du bucket de test | refusé (`AccessDenied`) |
| N8 suspendre le versioning | refusé (`AccessDenied`) |
| N9 modifier la configuration de verrouillage | refusé (`AccessDenied`) |
| N10 supprimer le bucket de test | refusé (`AccessDenied`) |

Côté administration (`mc`, avec l'identité de test ; identique pour la privilégiée par construction de sa politique) :
liste des utilisateurs, création de politique, création d'utilisateur, attachement de politique : refusés. Aucune politique
ni aucun utilisateur sonde n'a été créé sur le serveur.

### 11.4 Résultats de régression (2026-12-18, après toutes les modifications)

| Suite | Résultat |
| --- | --- |
| Backend complet, Docker, `-m "not pgbouncer and not backup"` | **252 réussis, 0 échec, 0 ignoré** |
| Série 16 | 32 réussis |
| Série 17 (MinIO réel, bucket de test) | 13 réussis, 0 échec, 0 ignoré |
| Falsification du journal (séries 8 et 14) | réussis (sous-ensemble de la suite) |
| `audit_verify` (journal de production) | « Journal intègre », code 0 |
| pgBackRest `verify` | code 0 ; jeux `20261217-100521F`, `20261218-141920F` (repo1), `20261218-141928F` (repo2) présents |
| actionlint 1.7.7 | sortie vide, code 0 |

Désélectionnés par marqueur, sans lien avec cette identité :
- `test_03::test_behind_pgbouncer_transaction_mode` (PgBouncer, absent du conteneur de test ; exécuté dans le job CI dédié) ;
- `test_09::…` (scénario PITR, exécuté dans le job `pitr` ; démontré séparément le 2026-12-17).

### 11.5 Compteurs du stockage

- Production : 44 objets, 53 versions, **inchangés** pendant tous les tests.
- Test : 28 objets, 49 versions (accumulation prévue ; aucune expiration configurée ; rien supprimé).

### 11.6 Limites restantes

1. **Racine partagée au niveau du serveur** : `minio` et `minio-init` la détiennent, avec une portée globale. Les tests ne
   la détiennent plus. Une isolation au niveau serveur demanderait un serveur distinct (non autorisé).
2. **Accumulation dans le bucket de test** : objets verrouillés 1 jour, sans nettoyage automatique (décision à prendre).
3. **Objets de test historiques** dans le bucket de production (préfixe `tests/`, verrouillés 30 jours) : conservés.
4. **Journalisation** : les identifiants d'accès (pas les secrets) des trois identités de test sont apparus dans les
   sorties d'initialisation.
5. **Vérification des politiques par sous-chaîne** : les contrôles d'initialisation étaient d'abord fondés sur une
   recherche de sous-chaîne, qui correspond à la clé d'accès elle-même. Corrigés en lisant la ligne exacte `PolicyName:`,
   avec test de non-régression (série 16).
6. **CI** : le workflow n'a pas été exécuté sur GitHub (aucun dépôt distant autorisé).