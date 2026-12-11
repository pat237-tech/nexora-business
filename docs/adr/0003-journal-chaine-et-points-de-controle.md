# ADR 0003 — Journal chaîné en base, points de contrôle signés hors base

- Statut : acceptée (2026-12-10)
- Décision : chaînage SHA-256 calculé par un déclencheur PostgreSQL (`SECURITY DEFINER`, seule
  exception autorisée) ; ajout seul ; points de contrôle Ed25519 toutes les 15 min dans un stockage
  verrouillé ; vérificateur indépendant en lecture seule ; témoin quotidien par e-mail.
- Conséquences : un superutilisateur peut techniquement écrire en base, mais toute falsification est
  détectée et localisée ; la perte d'une clé privée n'empêche pas la vérification du passé.
