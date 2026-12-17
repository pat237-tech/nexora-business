# ADR 0007 — Moindre privilège par table pour le rôle applicatif

- Statut : acceptée (2026-12-11).
- Contexte : les droits par défaut donnaient à `nexora_app` SELECT, INSERT, UPDATE et DELETE sur toutes les tables du
  propriétaire. L'audit a montré qu'il pouvait modifier l'historique des migrations, lire les secrets TOTP d'autrui,
  et passer `is_platform_admin` à vrai.
- Décision :
  1. Aucun droit par défaut pour `nexora_app` ; chaque table reçoit des droits explicites dans une migration.
  2. Secrets d'authentification (appareils TOTP, codes de secours, jetons de renouvellement) protégés par RLS par
     utilisateur, avec une politique propriétaire explicite pour les migrations.
  3. `users` : `is_platform_admin` protégé par déclencheur (l'application ne peut ni le créer ni le modifier).
  4. `memberships` : pas d'élévation de rôle ; ajout seulement pour une entreprise vide (inscription) ; l'ajout de membres
     ultérieur passera par une fonction à droits dédiés (phase 2).
  5. `tenants` : compteurs et statut non modifiables par l'application ; console et vérificateur limités à des colonnes.
  6. Une table non classée fait échouer la série 13 : toute nouvelle table doit être revue.
- Conséquences : chaque migration qui ajoute une table accessible à l'application doit aussi ajouter ses droits. Le
  développeur est guidé par la série 13. Démontré par les séries 13 et 15.
- Point d'attention : les tests SQL vérifient le modèle sur PostgreSQL 18 ; `information_schema.role_table_grants`
  n'affiche pas les droits par colonne, vérifiés séparément par `column_privileges`.
