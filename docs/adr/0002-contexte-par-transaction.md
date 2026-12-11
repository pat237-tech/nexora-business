# ADR 0002 — Contexte d'entreprise limité à la transaction

- Statut : acceptée (2026-12-11)
- Contexte : connexions réutilisées (Django persistant, PgBouncer en mode transaction, tâches de fond).
- Décision : `set_config('app.tenant_id', x, true)` uniquement ; chaque requête HTTP s'exécute dans une
  transaction (`ATOMIC_REQUESTS`) et commence par un contexte vide ; toute requête hors transaction est
  refusée sur les connexions applicatives (sauf lectures du catalogue système au démarrage).
- Conséquences : aucun contexte ne survit à sa transaction (12 tests, dont PgBouncer et charge
  concurrente) ; les échecs qui doivent laisser une trace renvoient une réponse au lieu d'une exception.
