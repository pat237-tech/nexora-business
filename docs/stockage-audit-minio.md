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

Identités : la racine (`MINIO_ROOT_*`) ne va qu'à `minio` et `minio-init`, et au service `tests` pour la série 17 seulement.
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
| Exploitation | Le compte racine MinIO est utilisé par `minio-init`, et par le service `tests` pour la série 17 | Accepté en recette ; hors production |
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

**Limite assumée : la racine MinIO a une portée globale.** Le service `tests` reçoit `MINIO_ROOT_*` (en tant que
`NEXORA_MINIO_TEST_ROOT_*`), car la série 17 prouve que même la racine ne supprime pas une version verrouillée. Dans
ces conditions, les tests *peuvent techniquement* lire le bucket de production avec la racine. Ce risque est accepté
pour la recette locale, et limité au profil `test`. Pour une isolation complète, il faudrait un serveur MinIO distinct
pour les tests (option à décider, non réalisée).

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
3. La racine MinIO est partagée entre production et tests sur le même serveur : c'est le point à corriger avant toute
   exploitation.
4. Les secrets de test ne doivent jamais être réutilisés en production ; ils sont générés localement et ne figurent pas
   dans le dépôt.