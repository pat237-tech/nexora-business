# Journal des actions

## Dans la base

- Table `audit_log` en **ajout seul** : le rôle applicatif n'a que `SELECT` et `INSERT` ; des déclencheurs refusent
  toute modification, suppression ou vidage, même par le propriétaire des tables.
- Le **numéro**, l'**horodatage** et l'**empreinte** sont calculés par le déclencheur `audit_log_chain()` :
  `SHA-256(empreinte_précédente | numéro | entreprise | horodatage_µs | contenu)`. L'application ne peut pas les choisir.
- Une chaîne par entreprise, plus une chaîne « plateforme » pour les actions de la console Nexora.
- L'adresse IP enregistrée est celle de la connexion (`REMOTE_ADDR`), sauf si `NEXORA_TRUSTED_PROXIES` indique
  un reverse proxy de confiance ; `X-Forwarded-For` n'est jamais cru sans cette déclaration.

## Hors de la base (site B)

| Élément | Commande | Fréquence |
| --- | --- | --- |
| Point de contrôle signé (Ed25519) déposé dans le stockage verrouillé (MinIO, Object Lock) | `audit_checkpoint` | toutes les 15 min |
| Vérification complète (chaîne + points de contrôle) | `audit_verify` | toutes les heures |
| Témoin quotidien par e-mail à la direction | `audit_witness` | chaque jour à 7 h |

Le service `auditor` exécute ces commandes avec **son** identité : le rôle PostgreSQL `nexora_auditor` (lecture) et
l'identité MinIO `nexora-auditor` (écriture et lecture des points de contrôle, **aucune suppression**). Voir
[sauvegarde-restauration.md](sauvegarde-restauration.md) pour le stockage.

Un point de contrôle est écrit **une seule fois** : l'écriture est conditionnelle (`If-None-Match: *`), donc le serveur
refuse un écrasement. L'identité auditeur conserve le droit d'écriture simple ; une réécriture directe crée donc une
**deuxième version** visible, que le vérificateur signale.

## Clés de signature

| Situation | Procédure | Garde-fou |
| --- | --- | --- |
| Création | `audit_keygen --kid k2026-12 --split` : clé privée à `NEXORA_AUDIT_SIGNING_KEY_FILE`, clé publique au registre, 3 parts de secours affichées **une seule fois** | Refus si l'identifiant existe déjà ; refus d'un emplacement dans un dépôt de sauvegarde ou dans les données PostgreSQL |
| Clé perdue | `audit_key_restore --kid k2026-12` avec 2 parts sur 3, lues une par ligne sur l'entrée standard | Les parts doivent reconstituer la clé publique enregistrée au registre |
| Parts introuvables | `audit_keygen --kid k2027-01` : le point de contrôle suivant déclare la transition (`transition_from_kid`) | Les anciens points restent vérifiables avec leur clé publique |
| Clé volée | `audit_key_revoke --kid ...` puis nouvelle clé : tout point signé après la révocation est rejeté | Vérifié par la série 14 |

La vérification n'utilise que les **clés publiques** : perdre une clé privée n'empêche jamais de vérifier le passé.

**Règle de séparation** : les parts de secours et la clé privée ne doivent jamais être conservées au même endroit que
les sauvegardes qu'elles protègent (dépôts pgBackRest, phrase de chiffrement). En développement, elles sont dans des
volumes Docker du même poste : c'est un environnement de test, pas une condition de production.

## Ce que détecte `audit_verify`

| Anomalie | Signification |
| --- | --- |
| `sequence_gap`, `broken_link`, `hash_mismatch`, `column_mismatch`, `invalid_json` | Chaîne en base incohérente |
| `head_mismatch` | La tête de chaîne ne correspond pas à la dernière entrée |
| `checkpoint_unreadable` | Point de contrôle illisible ou incomplet |
| `checkpoint_name_mismatch` | Nom de fichier différent de la plage signée |
| `checkpoint_scope_mismatch` | Point signé pour une autre entreprise |
| `checkpoint_range_invalid` | Plage et entrées incohérentes (même re-signées) |
| `checkpoint_signature_invalid` | Contenu modifié sans re-signature |
| `checkpoint_key_invalid` | Clé inconnue, antérieure à sa mise en service, ou révoquée |
| `checkpoint_overwritten` | Point de contrôle présent en plusieurs versions : il a été réécrit |
| `checkpoint_chain_broken`, `checkpoint_gap`, `key_transition_undeclared` | Enchaînement des points de contrôle |
| `checkpoint_merkle_mismatch` | Racine de Merkle différente du contenu |
| `db_differs_from_checkpoint` | Entrée de la base différente de sa version signée : modifiée ou supprimée |
| `entries_missing` | Des entrées signées n'existent plus en base |

Chaque anomalie indique l'entreprise, la plage concernée et le détail. Une altération volontaire d'une entrée
(en contournant les déclencheurs, comme le ferait un superutilisateur) est détectée : démonstration faite sur la
chaîne réelle, avec un MinIO réel et les identités définies par `init-minio.sh` (environnement local de test).

**Limite connue** : les entrées écrites après le dernier point de contrôle (au plus 15 minutes) ne sont protégées
qu'au point suivant. Une suppression de ces entrées par un superutilisateur est détectée à ce moment-là seulement si
elles ont déjà été signées ; elles ne le sont pas avant.
