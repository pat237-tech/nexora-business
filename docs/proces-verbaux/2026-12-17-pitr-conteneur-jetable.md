# Procès-verbal — scénario réplication, sauvegardes et PITR (exécution réelle)

Date d'exécution : 2026-12-17, à partir de 14:30 UTC. Résultat du script : **CONFORME**, code de sortie 0.

## Conditions d'exécution

- Commande : `infra/backup/scenario-pitr.sh` lancé dans un conteneur jetable (`docker run --rm --network none`), utilisateur `postgres`,
  image `nexora-business-backup` (PostgreSQL 18.7 Debian PGDG, pgBackRest 2.60.1).
- Le scénario crée ses propres serveurs PostgreSQL temporaires (ports 5441 à 5444) dans un dossier interne au conteneur.
  Il ne touche ni à la base de travail (`nexora-business-db-1`), ni aux volumes `pgdata` ou `backup_siteb`, ni aux sauvegardes existantes.
- Le conteneur est supprimé à la fin : le procès-verbal produit par le script n'existe que dans le journal ci-dessous.
  Journal conservé hors dépôt : `nexora-tools\pitr-run-2026-12-17.log`.

## Déroulement et mesures

```
Prérequis OK : postgres (PostgreSQL) 18.7 (Debian 18.7-1.pgdg13+5), pgBackRest 2.60.1
1. Création du serveur principal (site A)
   OK — Archivage WAL vers les deux dépôts (pgbackrest check)
2. Sauvegardes complètes vers le site B et vers la copie hors ligne
   OK — Sauvegarde complète chiffrée (dépôt site B) 9451 ms
   OK — Sauvegarde complète chiffrée (copie hors ligne) dépôt 2
3. Réplique continue sur le site B
4. Activité continue pendant 120 s (une vente par seconde)
   OK — Retard de la réplique inférieur à 60 s : 1 s
5. Erreur logique : suppression de toutes les ventes de l'entreprise A
   OK — La réplique a recopié la suppression : A sur réplique 0 / 110
6. Perte brutale du site A et bascule sur la réplique
   OK — Bascule sur la réplique (promotion) 303 ms
   OK — Aucune écriture validée perdue à la bascule : dernière vente 221 / 221
7. Restauration PITR depuis le dépôt du site B, à 2026-12-17 14:32:50.200+00:00 (instant précédant l'erreur)
   OK — Durée de la restauration PITR : 9 s
   OK — Ventes de A retrouvées 110 / 110
   OK — Ventes de B intactes à l'instant T : 110
8. Perte du dépôt du site B : restauration depuis la copie hors ligne, avec la clé de secours
   OK — Restauration depuis la copie hors ligne : 7 s, A = 110
9. Tentative de suppression de la copie hors ligne
   OK — Suppression refusée (permissions en lecture seule ; en production : disque déconnecté ou stockage verrouillé)
Résultat global : CONFORME
```

## Ce que cette exécution démontre

- L'archivage WAL vers deux dépôts pgBackRest fonctionne sur PostgreSQL 18.7 (`pgbackrest check`).
- Une sauvegarde complète chiffrée est restaurable, à un instant donné, avec arrêt de la lecture avant l'erreur logique.
- La réplication n'est pas une sauvegarde : l'erreur logique a été recopiée sur la réplique (0 vente de A), et la restauration PITR
  a récupéré les 110 ventes d'avant l'erreur.
- La bascule sur la réplique n'a perdu aucune écriture validée (221/221).
- La copie hors ligne se restaure avec la clé de secours du dépôt secondaire. Le scénario utilise ses propres clés de test
  (il ignore les variables `PGBACKREST_*` du conteneur) ; les clés de production et celles du poste n'ont pas été modifiées.

## Limites de cette démonstration

- **Étape 9 : preuve faible.** « Suppression refusée » repose sur des permissions en lecture seule. Un processus exécuté
  avec des droits suffisants pourrait supprimer ces fichiers. La protection réelle en production est un support déconnecté ou
  un stockage verrouillé, qui n'existe pas sur ce poste. Ce point n'est pas validé comme protection de production.
- Le scénario se déroule sur un seul hôte (conteneur) : il ne démontre pas une panne matérielle réelle ni un réseau dégradé.
- La durée d'activité simulée est de 120 secondes, à raison d'une vente par seconde : c'est un volume de démonstration.
- Le script nettoie son dossier de travail à la sortie du conteneur. Aucune sauvegarde de l'environnement de travail n'a été touchée.
