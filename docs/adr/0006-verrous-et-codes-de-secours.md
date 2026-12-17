# ADR 0006 — Verrous d'authentification et codes de secours

- Statut : acceptée (2026-12-11). Remplace le verrou global par compte décrit dans la version initiale de la phase 1.
- Contexte : l'audit a montré qu'un mot de passe correct remettait le compteur de double authentification à zéro et
  que le verrou TOTP n'existait pas. Un verrou global par compte permettait aussi à n'importe qui de bloquer un
  Propriétaire pendant 24 h.
- Décision :
  1. Mot de passe : verrou par couple (compte, adresse IP), 5 échecs, durée doublée, plafond 60 min. Pas de verrou global.
  2. TOTP : compteur par compte, verrou progressif (5 min doublées, plafond 60 min), remis à zéro par un code valide
     ou une réinitialisation par e-mail. Un mot de passe correct ne le remet jamais à zéro.
  3. TOTP : limite par adresse IP (30 échecs par 15 min) contre les attaques réparties.
  4. Codes de secours : 10 codes à usage unique, stockés en HMAC avec la clé serveur, affichés une seule fois, non
     soumis au verrou TOTP (chemin de récupération), régénérés uniquement avec un code TOTP actuel.
  5. Adresse IP : REMOTE_ADDR seul, sauf `NEXORA_TRUSTED_PROXIES` déclaré.
- Conséquences : un attaquant qui connaît le mot de passe peut retarder l'accès TOTP du Propriétaire (au plus 60 min
  par palier), mais pas l'empêcher durablement : le code de secours reste disponible. Démontré par la série 12.
- Vérification : 20 tests dans la série 12, dont l'absence de remise à zéro par mot de passe, le contournement par
  X-Forwarded-For, l'anti-rejeu et la réinitialisation par e-mail.
