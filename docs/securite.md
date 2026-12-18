# Note de sécurité — Phase 1

Chaque mesure indique la série de tests qui la vérifie (voir [compte rendu](compte-rendu-phase-1.md)).
« Vérifié » signifie : exécuté sur PostgreSQL 18 (ou sur un MinIO réel) et réussi. Les mesures marquées
**non vérifié ici** ne sont pas encore prouvées par un test exécuté ; elles le seront en CI ou sur votre poste.

## 1. Isolation des entreprises

| Mesure | Preuve |
| --- | --- |
| Entreprise tirée uniquement du jeton signé ; appartenance revérifiée à chaque requête | Série 2 |
| Objet d'une autre entreprise indiscernable d'un objet inexistant (404) | Série 2 |
| RLS `ENABLE` + `FORCE` sur chaque table ayant `tenant_id`, politiques comparant au contexte de la transaction | Série 4 |
| Contexte posé avec `set_config(..., true)` : aucune fuite entre transactions, connexions réutilisées ou PgBouncer | Série 3 (PgBouncer : CI) |
| Clés étrangères composées `(tenant_id, id)` contre les liens entre entreprises | Série 3 |
| Requête SQL hors transaction refusée sur les connexions applicatives ; seules des lectures techniques exactes sont admises | Série 15 |
| Contexte Python non modifié si la pose en base échoue | Série 15 |

## 2. Rôles PostgreSQL et moindre privilège

| Rôle | Ce qu'il peut faire | Preuve |
| --- | --- | --- |
| `nexora_owner` | Propriétaire des tables, sans connexion. Filtré par RLS (`FORCE`). | Série 4 |
| `nexora_migrate` | Prend `nexora_owner` pour les migrations. Utilisé uniquement par le service ponctuel `migrate` (et par les tests). | Série 16 |
| `nexora_app` | API. Accès explicite par table (série 13 liste chaque droit). Aucun `TRUNCATE`, `TRIGGER`, `REFERENCES`. Ne peut pas créer d'administrateur Nexora, ni modifier ses appartenances, ni lire les secrets d'autrui, ni modifier l'historique des migrations. | Série 13 |
| `nexora_platform` | Console. Lit des colonnes de métadonnées de `tenants` (pas le NIU ni les secteurs). Modifie seulement le statut. | Série 13 |
| `nexora_auditor` | Vérificateur. Lit l'identifiant, le statut et la date des entreprises, et le journal. N'écrit rien, ne lit aucun secret. | Série 13 |

- **Aucun droit par défaut** : les droits accordés par défaut à `nexora_app` ont été retirés ; une table n'est
  accessible qu'après un `GRANT` explicite. Une table non classée fait échouer la série 13.
- **Aucun rôle avec `BYPASSRLS` ou `SUPERUSER`** (série 4).
- **Secrets d'authentification protégés par RLS par utilisateur** : appareils TOTP, codes de secours, jetons de
  renouvellement. Un utilisateur ne voit que les siens (série 13).
- **Appartenances** : un membre ne peut ni changer son rôle, ni s'ajouter à une entreprise déjà peuplée, ni
  modifier l'appartenance d'un autre (série 13). Les invitations (phase 2) passeront par une fonction à droits dédiés.

## 3. Séparation des identifiants par service (Docker Compose)

| Identifiant | Services qui le reçoivent |
| --- | --- |
| Superutilisateur PostgreSQL | `db` (initialisation), profil `tests` uniquement |
| Rôle de migration | `migrate` (ponctuel, s'arrête après exécution), profil `tests` |
| Rôle applicatif et console | `backend` |
| Rôle auditeur PostgreSQL | `auditor`, profil `tests` |
| Racine MinIO | `minio`, `minio-init` ; profil `tests` (série 17, portée globale : voir `stockage-audit-minio.md`, section 7) |
| Identité MinIO auditeur (production) | `auditor`, `minio-init` ; jamais `tests` |
| Identité MinIO de test (`nexora-test`, bucket de test uniquement) | `minio-init`, profil `tests` |
| Identité MinIO privilégiée de test (`nexora-test-privileged`, bucket de test seul, sans administration) | `minio-init`, profil `tests` |
| Phrase de chiffrement des sauvegardes | `db`, `backup` |

Ces règles sont vérifiées par la série 16 (lecture statique de `docker-compose.yml`). Elles doivent aussi être
vérifiées par la CI, qui valide la configuration et lance les tests dans le profil `tests`.
**Vérifié le 2026-12-17** : la pile Docker démarre (db, redis, mailpit, backend, frontend, backup, minio, minio-init,
auditor). Les identifiants reçus par chaque conteneur ont été contrôlés par la série 16 et par inspection de
l'environnement. L'auditeur attend sa clé de signature (voir le compte rendu, section « Action requise »).

## 4. Authentification, mot de passe et double authentification

| Mesure | Détail | Preuve |
| --- | --- | --- |
| Argon2id, 10 caractères minimum, mots de passe courants et proches du nom refusés | | Série 5 |
| Verrou du mot de passe **par couple (compte, adresse IP)** : 5 échecs, durée doublée, plafond 60 min | Un attaquant ne bloque pas le Propriétaire depuis une autre adresse ; pas de verrou global par compte | Série 12 |
| Réponse identique pour un compte inconnu et un compte verrouillé | Pas d'énumération | Série 12 |
| Un mot de passe correct **ne remet pas à zéro** le compteur de double authentification | | Série 12 |
| Verrou TOTP par compte : 5 codes faux, durée progressive (5 min, doublée), plafond **60 min** ; alerte e-mail au titulaire (au plus une par 6 h) | Remis à zéro par un code valide ou une réinitialisation par e-mail | Série 12 |
| Limite par adresse IP sur les échecs TOTP (30 par 15 min) | Freine les attaques réparties sur de nombreux comptes | Série 12 |
| Temporisation propre à django-otp, par appareil | Appliquée en plus ; levée par réinitialisation | Série 12 |
| Anti-rejeu : un code TOTP déjà accepté est refusé | | Série 12 |
| 10 codes de secours à usage unique, stockés en HMAC (clé serveur), affichés une seule fois | Non soumis au verrou TOTP : c'est le chemin de récupération | Série 12 |
| Régénération des codes : exige un code TOTP actuel | Les anciens codes sont révoqués | Série 12 |
| Réinitialisation du mot de passe : révoque toutes les sessions et lève le verrou TOTP | | Série 5, 12 |
| Adresse IP : seule REMOTE_ADDR est utilisée sans proxy de confiance ; X-Forwarded-For ignoré sinon | `NEXORA_TRUSTED_PROXIES` | Série 14 |
| Journalisation de chaque échec (mot de passe, TOTP, code de secours) et de chaque usage de code de secours | | Série 12 |
| Jetons d'accès 15 min, renouvellement rotatif en cookie HttpOnly SameSite=Strict ; rejeu = fermeture de toutes les sessions | | Série 5 |

**Compromis du verrou TOTP (décision finale de la correction)**. Un verrou par compte est nécessaire : sans lui, un
attaquant réparti sur de nombreuses adresses pourrait deviner le code (environ 3 % de chance par jour sans verrou).
Le verrou est donc conservé, et son effet de déni est borné par quatre mécanismes indépendants de l'attaquant :

1. **Borne du verrou** : 5 essais par palier, paliers de 5, 10, 20, 40 puis 60 minutes au maximum. Cela représente au
   plus environ 120 essais par jour et par compte, soit environ 1 chance sur 8 000 par jour de tomber sur le code
   (au lieu d'environ 1 sur 35 sans verrou).
2. **Code de secours** : il ne passe pas par le verrou TOTP. Le Propriétaire peut toujours entrer.
3. **Alerte** : dès qu'un verrou est posé, le titulaire reçoit un e-mail l'invitant à réinitialiser son mot de passe
   s'il n'est pas à l'origine des tentatives (au plus un e-mail toutes les six heures).
4. **Réinitialisation du mot de passe** : elle change le secret que l'attaquant possède et lève le verrou. Sans mot de
   passe, l'attaquant ne peut plus relancer de verrou.

Un attaquant qui connaît le mot de passe peut donc gêner l'accès TOTP pendant qu'il agit, mais jamais l'empêcher
durablement, et ne peut pas deviner le code à grande échelle. Séries 12 (alerte, borne, code de secours, réinitialisation).

## 5. Journal des actions

| Mesure | Preuve |
| --- | --- |
| Ajout seul : `UPDATE`, `DELETE`, `TRUNCATE` refusés à `nexora_app` et au propriétaire par déclencheur | Série 8 |
| Numéro, horodatage et empreinte calculés par la base (SHA-256 chaîné) | Séries 1, 8 |
| Points de contrôle signés Ed25519 toutes les 15 min, déposés dans un stockage verrouillé | Séries 8, 17 (MinIO réel) |
| Anomalies signalées : rupture de chaîne, entrée modifiée ou supprimée, point de contrôle illisible, nom ou portée incohérents, plage fausse, signature invalide, clé inconnue ou révoquée, **point de contrôle réécrit** | Séries 8, 14 |
| Identité auditeur sans suppression ni modification de bucket ; même le compte racine ne supprime pas une version verrouillée | Série 17 (MinIO réel) |
| Écriture conditionnelle atomique (`If-None-Match: *`) : aucun écrasement silencieux | Série 17 |
| Adresse IP réelle du client enregistrée (sans confiance accordée à X-Forwarded-For) | Série 14 |

**Limite** : une altération de la base par un superutilisateur est détectée à la vérification suivante, mais les
entrées postérieures au dernier point de contrôle (au plus 15 minutes) ne sont protégées qu'au prochain point.

## 6. Clés de signature

- La clé privée n'est jamais écrite dans un dossier de sauvegarde ou de données PostgreSQL (`check_key_location`, série 14).
- Les parts de secours (Shamir 2 sur 3) sont affichées une seule fois : elles doivent être conservées à trois
  endroits distincts, **hors de l'ordinateur qui héberge les sauvegardes**.
- Une part utilisée deux fois est refusée ; une seule part ne reconstitue pas la clé (série 14).
- La restauration exige 2 parts sur 3 ; la vérification de la clé publique au registre est faite par la commande
  `audit_key_restore`, vérifiée par lecture du code seulement (**pas de test dédié**).
- Une clé révoquée rejette tout point signé après sa révocation (série 8, 14).

## 7. Sauvegardes

Voir [sauvegarde-restauration.md](sauvegarde-restauration.md) pour la distinction entre simulation, CI, sauvegarde
externe et stockage immuable. En résumé : la PITR a été exécutée le 2026-12-17 sur PostgreSQL 18.7 et pgBackRest 2.60.1,
dans un conteneur jetable (procès-verbal dans `docs/proces-verbaux/`). Le dépôt « copie hors ligne » en local est sur le
même disque et n'est pas une sauvegarde externe. Le stockage immuable repose sur MinIO communautaire, sans maintenance
amont : voir `docs/stockage-audit-minio.md`.

## 8. Dépendances et configuration

| Mesure | Preuve |
| --- | --- |
| Dépendances Python verrouillées avec empreintes, y compris les dépendances propres à Windows (`tzdata`, `colorama`) | Installation `--require-hashes` (vérifiée) |
| Audit des dépendances Python de production : aucune vulnérabilité connue | `pip-audit` (vérifié, date de l'audit : 11/12/2026) |
| Audit npm (production) : aucune vulnérabilité | `npm audit --omit=dev` (vérifié) |
| Aucun secret versionné ; `.env` ignoré ; contrôle des valeurs d'exemple | `scripts/verifier_env.py` |
| Image d'exécution sans outils de test | `backend/Dockerfile`, cible `runtime` (série 16) |

## 9. Corrections apportées pendant la phase 1 (audit de correction)

1. Identifiants privilégiés transmis aux services applicatifs (superutilisateur, migration, racine MinIO) : séparés par service.
2. Verrouillage TOTP absent : ajouté, avec limites par compte et par IP, et codes de secours.
3. Droits par défaut trop larges de `nexora_app` (historique des migrations, secrets TOTP d'autrui, `is_platform_admin`, appartenances) : retirés et remplacés par des droits explicites.
4. Élévation de rôle possible par modification de sa propre appartenance : bloquée.
5. Console Nexora : colonnes NIU et secteurs non accessibles au rôle plateforme.
6. Confiance accordée à X-Forwarded-For : supprimée sans proxy de confiance.
7. Garde-fou hors transaction : classification exacte des requêtes autorisées (une requête qui citait un mot-clé « système » passait).
8. Contexte Python laissé dans un état partiel si la pose en base échouait : corrigé.
9. Vérification des points de contrôle : fichiers illisibles provoquaient une exception ; incohérences de nom, de portée et de plage non détectées ; réécriture non détectée : corrigé.
10. Racine de Merkle : les parts de Shamir identiques provoquaient une division par zéro : refusées explicitement.
11. Chemins de nom de fichier différents sous Windows (antislashs) dans le stockage : corrigé.
12. Scénario PITR : suppression de dossiers non créés par le scénario possible : bloquée ; chemins dangereux refusés (série 9).
13. Tests : une base de test pouvait être recréée sans garde explicite : garde-fou ajouté (série 15).
14. Frontend : Vitest exécutait aussi le fichier Playwright ; le script `npm test` échouait. Corrigé.

## 10. Risques restants

| Risque | Statut |
| --- | --- |
| Superutilisateur PostgreSQL peut désactiver les déclencheurs | Impossible à empêcher dans PostgreSQL ; détecté à la vérification suivante |
| Table `users` sans RLS (un utilisateur peut appartenir à plusieurs entreprises) | Accès par la seule application, droits explicites et déclencheur sur `is_platform_admin` ; à réévaluer en phase 2 |
| Journal : entrées postérieures au dernier point de contrôle | Fenêtre de 15 min, acceptée ; réduction possible en augmentant la fréquence |
| Verrou TOTP exploitable en déni de service par un attaquant qui connaît le mot de passe | Borné à 60 min par palier ; contournable par code de secours |
| Audit de sécurité externe | Non réalisé ; recommandé avant tout pilote |
| Validation de l'adresse e-mail à l'inscription | Non incluse en phase 1 ; prévue en phase 2 |
| Alertes de sécurité automatiques | Enregistrées en base ; envoi automatique à brancher en phase de recette |
