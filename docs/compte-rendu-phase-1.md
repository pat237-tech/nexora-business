# Compte rendu — phase 1

Date : 11 décembre 2026. Périmètre : socle sécurisé, sans fonction commerciale.

## Ce qui a été développé

| Étape | Réalisé |
| --- | --- |
| 1. Initialisation | Dépôt `nexora-business`, structure, conventions, intégration continue (sans déploiement) |
| 2. Environnement | `docker-compose.yml` : PostgreSQL 18 + pgAudit + pgBackRest, Redis, Mailpit, MinIO, backend, frontend, sauvegardes, vérificateur |
| 3. Socle de données | Entreprises, établissements, utilisateurs, appartenances, rôles de base (5 rôles PostgreSQL) |
| 4. Isolation | Filtre applicatif, contexte par transaction, RLS `FORCE`, clés composées, garde-fou hors transaction, journal des modifications de sécurité |
| 5. Journal | Ajout seul, chaînage par la base, points de contrôle Ed25519, stockage verrouillé, vérificateur, témoin, procédures de clé |
| 6. Authentification | Inscription, connexion, TOTP obligatoire, jetons rotatifs, détection du rejeu, verrouillage, mot de passe oublié, changement d'entreprise |
| 7. Console Nexora | Liste des entreprises (métadonnées), suspension motivée, réactivation |
| 8. Frontend PWA | Inscription, connexion, double authentification, mot de passe oublié, réinitialisation, accueil, changement d'entreprise, console |
| 9. Sauvegardes | pgBackRest à deux dépôts chiffrés, planification, contrôles, scénario PITR |
| 10–11. Tests et documentation | 93 tests backend, 3 tests frontend, 1 parcours navigateur ; documentation complète |

## Résultats des 11 séries de tests

Exécutées dans l'espace de travail de développement (PostgreSQL 16.15, pgBackRest 2.50, Python 3.13.18).

| # | Série | Tests | Résultat |
| --- | --- | --- | --- |
| 1 | Tests unitaires | 11 | Réussis |
| 2 | Isolation par les API, accès direct | 13 | Réussis |
| 3 | Isolation en SQL et contexte sur connexions réutilisées (dont PgBouncer et 2 000 transactions concurrentes) | 12 | Réussis |
| 4 | Contrôle du schéma et contournements RLS | 11 | Réussis |
| 5 | Sécurité de l'authentification | 11 | Réussis |
| 6 | Entreprise suspendue | 4 | Réussis |
| 7 | Console Nexora | 5 | Réussis |
| 8 | Journal protégé (dont 6 falsifications par superutilisateur et perte de clé) | 19 | Réussis |
| 9 | Sauvegarde, bascule et restauration PITR | 2 | Réussis — procès-verbal « CONFORME » |
| 10 | Parcours complets | 3 (API) + 1 (navigateur) | API réussis ; navigateur non exécuté ici |
| 11 | Performance RLS | 1 | Réussi : surcoût médian d'environ 0,2 ms (200 entreprises, 100 000 entrées) |
| — | Frontend (analyse, compilation, tests) | 3 | Réussis |

## Critères d'acceptation

| # | Critère | État |
| --- | --- | --- |
| 1 | Les 11 séries passent, aucun test désactivé | Atteint ici ; parcours navigateur à lancer chez vous |
| 2 | Aucun accès aux données d'une autre entreprise (API et SQL) | Atteint |
| 3 | Requête sans entreprise active refusée | Atteint |
| 4 | Double authentification obligatoire pour le Propriétaire | Atteint |
| 5 | Journal complet, non modifiable, altération détectée | Atteint |
| 6 | Super-administrateur sans donnée métier | Atteint |
| 7 | Restauration complète et PITR, perte < 5 min | Atteint (perte mesurée : aucune écriture validée perdue à la bascule) |
| 8 | Rien de Nexora Technologies ouvert ni modifié | Atteint : projet créé de zéro, aucun accès à vos dossiers ni à vos bases existantes |
| 9 | Documentation et compte rendu remis | Atteint |
| 10 | Votre propre test en recette | **À faire par vous** |

## Problèmes rencontrés

1. Trois défauts réels trouvés par les tests et corrigés (voir docs/securite.md).
2. GitHub n'est pas relié à cette session : le dépôt est livré avec son historique Git local, à publier.
3. L'espace de travail ne peut pas télécharger les images Docker ni le navigateur de test : les tests y ont
   tourné sur PostgreSQL 16 ; PostgreSQL 18 et le parcours navigateur sont à vérifier sur votre ordinateur.
   Les comportements testés (RLS, FORCE, BYPASSRLS, pgBackRest) sont identiques entre ces versions ;
   le déclencheur de connexion des superutilisateurs n'existe qu'à partir de PostgreSQL 17 et n'a donc pas
   été testé ici.

## Reporté (hors phase 1)

Invitations et rôles autres que Propriétaire, validation de l'e-mail (phase 2) ; envoi automatique des
alertes de sécurité ; audit de sécurité externe ; mise en recette chez un hébergeur.
