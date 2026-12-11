# Journal des actions

## Dans la base

- Table `audit_log` en **ajout seul** : le rôle applicatif n'a que `SELECT` et `INSERT` ; des déclencheurs
  refusent toute modification, suppression ou vidage, même par le propriétaire des tables.
- Le **numéro**, l'**horodatage** et l'**empreinte** sont calculés par le déclencheur `audit_log_chain()` :
  `SHA-256(empreinte_précédente | numéro | entreprise | horodatage_µs | contenu)`. L'application ne peut
  pas les choisir.
- Une chaîne par entreprise, plus une chaîne « plateforme » pour les actions de la console Nexora.

## Hors de la base (site B)

| Élément | Commande | Fréquence |
| --- | --- | --- |
| Point de contrôle signé (Ed25519) déposé dans le stockage verrouillé | `audit_checkpoint` | toutes les 15 min |
| Vérification complète (chaîne + points de contrôle) | `audit_verify` | toutes les heures |
| Témoin quotidien par e-mail à la direction | `audit_witness` | chaque jour à 7 h |

Le service `auditor` de `docker-compose.yml` exécute ces commandes.

## Clés de signature

| Situation | Procédure |
| --- | --- |
| Création | `audit_keygen --kid k2026-12 --split` : clé privée sur le site B, clé publique au registre, 3 parts de secours |
| Clé perdue | `audit_key_restore --kid k2026-12` avec 2 parts sur 3 (lues une par ligne) |
| Parts introuvables | `audit_keygen --kid k2027-01` : le point de contrôle suivant déclare la transition (`transition_from_kid`) |
| Clé volée | `audit_key_revoke --kid ...` puis nouvelle clé : tout point signé après la révocation est rejeté |

La vérification n'utilise que les **clés publiques** : perdre une clé privée n'empêche jamais de vérifier le passé.

## Ce que détecte `audit_verify`

Rupture de numérotation, lien rompu, empreinte recalculée différente, tête de chaîne incohérente,
signature invalide, clé inconnue ou révoquée, point de contrôle manquant, et surtout **toute différence
entre la base et les entrées signées** — y compris si un administrateur a réécrit plusieurs entrées et
recalculé toute la chaîne. L'anomalie indique l'entreprise et la plage d'entrées concernées.
