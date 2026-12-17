> **Note (11/12/2026, après correction de la phase 1)** : ce procès-verbal a été produit avant la correction, sur PostgreSQL 16.15 dans un espace de travail. Il ne prouve pas le comportement sur PostgreSQL 18. La preuve à retenir est le job CI `pitr` (PostgreSQL 18 et pgBackRest), qui produit son propre procès-verbal.

# Procès-verbal — scénario réplication, sauvegardes et PITR

- Date : 2026-12-11T09:40:31+01:00
- PostgreSQL : postgres (PostgreSQL) 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1)
- pgBackRest : pgBackRest 2.50
- Durée d'activité simulée : 120 s

| Contrôle | Résultat | Mesure |
| --- | --- | --- |
| Archivage WAL vers les deux dépôts | OK | pgbackrest check |
| Sauvegarde complète chiffrée (dépôt site B) | OK | 4268 ms |
| Sauvegarde complète chiffrée (copie hors ligne) | OK | dépôt 2 |
| Retard de la réplique inférieur à 60 s | OK | 1 s |
| La réplique a recopié la suppression : la réplication n'est pas une sauvegarde | OK | A sur réplique : 0 / 110 |
| Bascule sur la réplique (promotion) | OK | 114 ms |
| Aucune écriture validée perdue à la bascule | OK | dernière vente 221 / 221 |
| Durée de la restauration PITR (dépôt site B) | OK | 1 s |
| Ventes de A retrouvées | OK | 110 / 110 |
| Ventes de B intactes à l'instant T | OK | 110 |
| Restauration depuis la copie hors ligne, clé de secours | OK | 1 s, A = 110 |
| Suppression de la copie hors ligne refusée | OK | permissions en lecture seule (en production : disque déconnecté ou stockage verrouillé) |

Instant cible de la restauration : 2026-12-11 09:42:44.015+01:00
Résultat global : CONFORME
