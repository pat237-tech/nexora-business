# Note de sécurité — phase 1

## Mesures en place

| Domaine | Mesure | Preuve |
| --- | --- | --- |
| Isolation | Double barrière application + RLS `FORCE` ; contexte limité à la transaction | Séries 2, 3, 4 |
| Contournement RLS | Aucun rôle `BYPASSRLS` ; propriétaire filtré ; `TRUNCATE` retiré ; vues en `security_invoker` ; fonctions `SECURITY DEFINER` en liste blanche | Série 4 |
| Désactivation de la RLS | Journalisée par un déclencheur d'événement (`security_ddl_log`) ; refusée aux rôles non propriétaires ; interdite dans les migrations | Série 4 |
| Mots de passe | Argon2id ; 10 caractères minimum ; mots de passe courants et ressemblant au nom ou à l'e-mail refusés | Série 5 |
| Double authentification | TOTP obligatoire avant toute émission de jeton ; anti-rejeu | Séries 5, 10 |
| Sessions | Accès 15 min ; renouvellement rotatif en cookie HttpOnly SameSite=Strict ; rejeu = fermeture de toutes les sessions ; changement de mot de passe = sessions invalidées | Série 5 |
| Force brute | Verrouillage progressif après 5 échecs (15, 30, 60 min… plafond 24 h) ; limitation par client ; message identique pour un compte inconnu | Série 5 |
| Console Nexora | Rôle de base dédié sans droit sur les tables métier ; métadonnées seulement | Série 7 |
| Suspension | Écritures refusées ; lecture et export pour le Propriétaire ; l'entreprise ne peut pas se réactiver elle-même | Série 6 |
| Journal | Ajout seul, chaînage calculé par la base, points de contrôle signés hors base, vérificateur indépendant | Série 8 |
| Sauvegardes | Chiffrées (AES-256), deux dépôts indépendants, PITR testée | Série 9 |
| Superutilisateur | Jamais utilisé par l'application ; connexions journalisées (pgAudit, et déclencheur de connexion sous PostgreSQL 18) | Configuration |
| Dépendances | Versions figées avec empreintes ; audit des dépendances dans l'intégration continue | CI |

## Défauts trouvés et corrigés pendant la phase

1. Le contrôle « mot de passe trop proche du nom » ignorait le champ nom complet : corrigé.
2. Un jeton émis dans la même seconde qu'un changement de mot de passe restait valable : horodatage
   à la microseconde.
3. Le garde-fou « pas de requête hors transaction » bloquait le démarrage du serveur : lectures du
   catalogue système autorisées, test de non-régression ajouté.

## Risques restants (assumés ou à traiter)

| Risque | Statut |
| --- | --- |
| Un superutilisateur PostgreSQL peut lire toutes les lignes et désactiver les déclencheurs | Impossible à empêcher dans PostgreSQL : rendu rare, nominatif, journalisé ; toute falsification du journal est détectée |
| Table `users` sans RLS (un utilisateur peut appartenir à plusieurs entreprises) | Accès uniquement par l'application ; aucune liste d'utilisateurs exposée ; à réévaluer en phase 2 avec les invitations |
| Stockage des points de contrôle en fichiers (mode développement) | Ne résiste pas à l'administrateur du poste ; en recette et en production : stockage verrouillé (MinIO / Object Lock), déjà configuré dans `docker-compose.yml` |
| Alertes de sécurité (journal DDL, sessions superutilisateur) | Enregistrées en base ; l'envoi automatique d'alertes sera branché avec la supervision (phase de mise en recette) |
| Audit de sécurité externe | Non réalisé ; recommandé avant le pilote |
| Validation de l'e-mail à l'inscription | Non incluse en phase 1 ; prévue avec les invitations (phase 2) |
