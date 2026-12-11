# ADR 0001 — Isolation par base partagée, `tenant_id` et RLS `FORCE`

- Statut : acceptée (2026-12-10)
- Contexte : des centaines de petites entreprises ; isolation exigée côté serveur et en base.
- Décision : une base PostgreSQL partagée ; `tenant_id` sur chaque table métier ; filtre applicatif
  obligatoire ; RLS `ENABLE` + `FORCE` ; contexte posé par transaction (`set_config(..., true)`) ;
  clés étrangères composées ; tables possédées par un rôle sans connexion.
- Conséquences : une seule migration par version ; tests d'isolation bloquants ; un très gros client
  pourra être déplacé sur une base dédiée grâce à `tenant_id`.
