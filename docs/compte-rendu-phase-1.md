# Compte rendu — Phase 1 (état vérifié)

Date : 16 décembre 2026. Périmètre : socle sécurisé, sans fonction commerciale.

**La phase 1 n'est pas terminée.** Trois critères ne sont pas démontrés : la sauvegarde PITR sur PostgreSQL 18, la CI
exécutée sur GitHub, et le démarrage de la pile Docker sur le poste de recette.

Chaque affirmation ci-dessous indique si elle a été **exécutée** (et avec quel résultat) ou seulement **lue**.

## 1. Environnement de vérification

| Élément | Valeur |
| --- | --- |
| Système | Windows 11 Pro, sans droits administrateur |
| Python | 3.13.17, dépendances installées avec `--require-hashes` |
| PostgreSQL | **18.1** (binaires officiels, cluster jetable sur 127.0.0.1:55432, rôles créés par `infra/db/init/10-nexora-setup.sh`) |
| MinIO | serveur compilé depuis les sources officielles, bucket et identité auditeur créés par `infra/minio/init-minio.sh` |
| Node.js | 22.24.0 ; navigateur Chromium (Playwright) |
| Docker | **absent** ; l'installation exige les droits administrateur |
| WSL | présent mais **sans distribution** ; l'installation exige les droits administrateur |
| pgBackRest, PgBouncer | **absents** (non disponibles sous Windows) |
| `actionlint` | **non exécuté** (téléchargement refusé par le système de sécurité ; non contourné) |

## 2. Résultats d'exécution

| Contrôle | Résultat |
| --- | --- |
| Backend, suite complète, PostgreSQL 18.1 et MinIO réel, avertissements activés | **219 réussis, 0 échec, 2 ignorés** (sur 221) |
| Ignorés | `test_03` PgBouncer (binaire absent) ; `test_09` scénario PITR complet (pgBackRest absent) |
| Ruff (lint et format), backend et scripts | Réussi |
| Cohérence des migrations (`makemigrations --check`) | Aucune modification manquante |
| Frontend : lint, tests unitaires (3), build de production | Réussis |
| Parcours navigateur (backend et frontend réels, en local) | **3 exécutions sur 3 réussies** après réglage de débit (voir section 4) |
| Chaîne d'audit réelle : génération de clé, point de contrôle vers MinIO, vérification, altération volontaire | Points créés et vérifiés ; l'altération est détectée (code 1) |
| Procédure de clé de bout en bout (génération, perte, reconstitution à partir de deux parts, refus de parts en double) | Réussie (test automatisé de la série 14 et exécution manuelle des commandes) |
| `pip-audit` sur les dépendances Python de production | Aucune vulnérabilité connue |
| `npm audit --omit=dev` | 0 |
| `npm audit` complet | 4 avis modérés, tous dans des outils de build de développement (section 5) |
| Contrôle du `.env` (`scripts/verifier_env.py`) | Refuse un fichier incorrect ; accepte un fichier valide hors dépôt |
| Scénario PITR sans pgBackRest | Refus explicite, code 3, rien créé ni modifié (testé) |

### Évolution du nombre de tests

- Précédent rapport : 209 réussis, 2 ignorés. Actuel : **219 réussis, 2 ignorés** (221 collectés).
- Ajouts (+10) : 3 en série 12 (alerte rate-limitée au titulaire, codes de secours sous verrou TOTP, borne du verrou),
  1 en série 9 (refus explicite du PITR sans pgBackRest), 1 en série 14 (procédure de clé de bout en bout),
  5 en série 16 (garde-fou de production refusant puis acceptant une configuration, images runtime et dev,
  `.dockerignore`, variables obligatoires documentées).
- Retrait : un test de l'ancien verrou global par compte (`test_lockout_after_five…`) a été retiré lors de la correction
  précédente. Son comportement est remplacé par la série 12 (verrou par couple compte-IP). Aucun autre test n'a été
  supprimé ni désactivé.

## 3. Critères d'acceptation

Statuts : VALIDÉ (preuve d'exécution réussie), CORRIGÉ MAIS NON TESTÉ, BLOQUÉ, ÉCHEC, NON COMMENCÉ.

| # | Critère | État avant | Correction | Test exécuté | Résultat | Preuve | Statut |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Rôles PostgreSQL isolés | Droits par défaut trop larges | Droits explicites, aucun droit par défaut (migration 0004) | Séries 4, 13 sur PostgreSQL 18.1 | Réussi | 219 réussis | **VALIDÉ** |
| 2 | Aucun secret superutilisateur aux services applicatifs | Superutilisateur et migration dans le backend | Compose séparé par service ; migrate ponctuel | Série 16 (lecture du fichier) ; exécution des conteneurs **impossible** (Docker absent) | Statique réussi | Série 16 | **CORRIGÉ MAIS NON TESTÉ** (preuve statique seule) |
| 3 | Droits SQL conformes au moindre privilège | Droits par défaut, secrets lisibles | Migration 0004 ; trigger `users_guard` ; RLS par utilisateur | Série 13 (27 tests) | Réussi | Série 13 | **VALIDÉ** |
| 4 | Authentification et TOTP résistent | Pas de verrou TOTP | Verrou par compte borné, limite IP, codes de secours, alerte | Série 12 (23 tests) | Réussi | Série 12 | **VALIDÉ** |
| 5 | Isolation entre entreprises par PostgreSQL réel | — | — | Séries 2, 3, 4 sur PostgreSQL 18.1 | Réussi (PgBouncer non exécuté ici) | 219 réussis | **VALIDÉ** |
| 6 | Contexte sans fuite entre transactions ou connexions | Contexte Python partiel | Pose dans l'ordre base puis Python | Séries 3, 15 | Réussi (PgBouncer : CI) | Séries 3, 15 | **VALIDÉ** |
| 7 | Journal résiste aux modifications | — | Vérification renforcée | Séries 8, 14, 17 et chaîne réelle | Réussi | Séries 8, 14, 17 | **VALIDÉ** |
| 8 | Vérification détecte signatures et points invalides | Exceptions sur fichiers illisibles, incohérences non détectées | Anomalies nommées, réécriture détectée | Série 14 (21 tests) et démonstration réelle | Réussi | Série 14 | **VALIDÉ** |
| 9 | Clés récupérables, renouvelables, révocables | Parts identiques → division par zéro | Refus des doublons, message propre, procédure documentée | Test de procédure de bout en bout (série 14) et commandes manuelles | Réussi | Série 14 | **VALIDÉ** |
| 10 | Sauvegarde et PITR réellement testées sur PostgreSQL 18 | Scénario sur PostgreSQL 16 ; faux positifs (`&&`) | Prérequis explicites (PG 18 et pgBackRest) ; échecs enregistrés ; attentes bornées | Garde-fous testés localement ; scénario complet **non exécutable ici** | Scénario complet : non exécuté | Job CI `pitr` défini | **BLOQUÉ** (pgBackRest : Linux requis ; WSL sans distribution, installation administrateur) |
| 11 | Tests frontend et E2E exécutés | `npm test` échouait (Playwright inclus) | Vitest limité à `src/` | Unitaires 3/3 ; E2E 3/3 en local | Réussi | — | **VALIDÉ** (en local, hors conteneur) |
| 12 | CI exécute les contrôles sans ignorer les tests critiques | Tests PITR ignorés silencieusement | Workflow réécrit ; jobs `backend-tests`, `pitr`, `e2e`, `stack` ; exclusions explicites | YAML validé ; `actionlint` non exécuté ; aucune exécution GitHub | Non exécuté | Fichier `.github/workflows/ci.yml` | **CORRIGÉ MAIS NON TESTÉ** |
| 13 | Documentation conforme à l'implémentation | Annonçait la fin de phase à tort | Documents réécrits ; compromis TOTP chiffré | Relecture et contrôles automatisés (variables, dockerignore) | Partiel | Section 6 | **CORRIGÉ MAIS NON TESTÉ** |
| 14 | Démarrage local sans intervention manuelle non documentée | Procédure incomplète | Procédure ordonnée (`docs/installation.md`) | Non exécutée (Docker absent) | Non exécuté | — | **BLOQUÉ** (Docker Desktop : installation administrateur) |
| 15 | Résultats et limites consignés | — | Présent rapport | Relecture | — | Ce document | **VALIDÉ** |

## 4. Corrections de cette itération

- **Permissions Git des scripts** : les huit scripts `.sh` sont en mode 755 dans l'index. Le nouveau script
  `infra/minio/init-minio.sh` est enregistré en mode 755 (intention d'ajout puis `update-index --chmod=+x`, sans contenu indexé).
- **Fins de ligne** : 24 fichiers texte contenaient des CRLF. `init-minio.sh` aurait échoué sous `sh` en Linux. Normalisés en LF
  (le fichier `.gitattributes` l'impose). Les sept scripts passent `bash -n`.
- **Scénario PITR** : prérequis explicites (pgBackRest, PostgreSQL 18) avec code 3 avant toute action ; un `pgbackrest check`
  en échec était silencieux (faux positif possible) : corrigé ; attentes bornées.
- **Garde-fou de production** : `NEXORA_ENV=production` refuse DEBUG, cache local, cookie non sécurisé, clé trop courte ou
  d'exemple, et un journal non S3 (testé dans les deux sens).
- **Verrou TOTP** (section 5 de la mission) : voir section 5 ci-dessous.
- **Images** : `migrate`, `backend`, `auditor` utilisent la cible `runtime` (sans outils de test) ; `.dockerignore`
  exclut `.env`, `var/` et `tests/` ; `/keys` appartient à l'utilisateur non root.
- **Procédure de clé** : une erreur de parts en double produisait une trace Python ; devenue un message d'erreur.
- **Débit de test** : le parcours E2E échouait après plusieurs exécutions rapprochées (réponses `429` sur les étapes
  TOTP, qui partagent la limite `login`). Les valeurs de production sont inchangées ; le lanceur local et le job E2E de CI
  relèvent seulement `NEXORA_THROTTLE_LOGIN` et `NEXORA_THROTTLE_REGISTER`.
- **Vérification d'entrée Compose** : toute variable obligatoire de `docker-compose.yml` doit figurer dans `.env.example`
  (test). Le job `stack` exclut explicitement MinIO, PgBouncer et la sauvegarde, couverts ailleurs.

## 5. Verrou TOTP : décision

Le compromis précédent (verrou de 60 minutes sans contrepartie) est maintenu, car un verrou sans limite par compte permettrait
de deviner le code à grande échelle. Il est complété par :

1. **Borne** : 5 essais par palier, paliers de 5, 10, 20, 40 puis 60 minutes. Au plus environ 120 essais par jour et par compte,
   soit environ 1 chance sur 8 000 par jour de tomber sur le code (contre environ 1 sur 35 sans verrou).
2. **Code de secours** : hors verrou TOTP ; le titulaire peut toujours entrer.
3. **Alerte** : un e-mail au titulaire à la pose de chaque verrou, au plus un toutes les six heures (testé).
4. **Réinitialisation du mot de passe** : change le secret détenu par l'attaquant et lève le verrou (testé).

Un attaquant qui connaît le mot de passe peut donc retarder l'accès TOTP pendant qu'il agit, sans pouvoir l'empêcher
durablement ni deviner le code à grande échelle.

## 6. Vérifications de la mission non réalisées ou limitées

- **Docker** : `docker compose config`, la construction des images et la pile complète ne sont pas exécutés. Les règles de
  séparation des identifiants sont vérifiées par lecture (test de la série 16) et doivent être confirmées par le job `stack`.
- **PITR** : le scénario complet n'est pas exécuté. Les garde-fous sont testés.
- **CI GitHub** : aucune exécution. Le workflow n'a pas été vérifié par `actionlint`.
- **Revue de diff** : les 41 fichiers modifiés et les 15 ajoutés ont été examinés par des contrôles automatisés (tests,
  lint, recherche de motifs à risque : journalisation de secrets, `shell=True`, SQL par concaténation, `SET` de session :
  aucun trouvé) et par relecture ciblée des zones sensibles. Une relecture ligne à ligne de chaque fichier n'a pas été faite.

## 7. Risques restants et vulnérabilités

| Risque | Gravité | Statut |
| --- | --- | --- |
| 4 avis modérés npm (`glob`, `minimatch`, `workbox-build`, `vite-plugin-pwa`), outils de build | Modérée, hors production | Aucune correction non disruptive ; `npm audit fix --force` imposerait une montée majeure non demandée. Non corrigé. |
| Secrets de CI éphémères écrits dans le workflow (`ci_*_pw`) | Faible (services jetables) | Accepté ; à remplacer par des secrets GitHub avant publication |
| Images MinIO et `mc` non épinglées (`latest`) | Moyenne (reproductibilité) | À épingler à la première exécution CI |
| Clé d'audit de test `k2026-12` : ses parts ont été affichées dans une session | Clé de test | Considérée exposée ; jamais utilisée hors du cluster de test ; à ne pas réutiliser |
| Table `users` sans RLS | Accepté | Droits explicites et déclencheur ; à réévaluer en phase 2 |
| Compromis TOTP | Accepté | Section 5 |
| Superutilisateur PostgreSQL peut désactiver les déclencheurs | Impossible à empêcher | Détecté à la vérification suivante |
| Entrées du journal après le dernier point de contrôle (≤ 15 min) | Accepté | Documenté |
| `create_platform_admin` exige les identifiants de migration sur l'hôte qui crée l'administrateur | Faible | À documenter comme opération d'exploitation |
| Limites de débit de test (`NEXORA_THROTTLE_*`) | Faible | Réglées uniquement dans le lanceur local et le job E2E |

## 8. Conditions de clôture de la phase 1

1. Job `pitr` exécuté avec succès sur GitHub (PostgreSQL 18, pgBackRest) ; procès-verbal produit par le job.
2. Job `stack` exécuté avec succès : `docker compose config`, images, profil `tests`, identifiants contrôlés dans les conteneurs.
3. Workflow vérifié par `actionlint`, puis exécution complète sur GitHub.
4. Démarrage de la pile sur le poste de recette, en suivant `docs/installation.md`, sans étape manuelle supplémentaire.
5. Secrets de CI déplacés vers les secrets GitHub ; images épinglées.
6. Validation par vous du compromis TOTP et de la politique de sauvegarde externe.

## 9. Recommandation

Ne pas passer à la phase 2 avant les conditions 1 à 4. Ces vérifications demandent Docker Desktop (installation
administrateur sur votre poste) et une exécution sur GitHub, que je ne peux pas faire ici sans votre autorisation de publication.
