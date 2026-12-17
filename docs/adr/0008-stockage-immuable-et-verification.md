# ADR 0008 — Stockage immuable des points de contrôle et vérification

- Statut : acceptée (2026-12-11).
- Contexte : la version initiale s'appuyait sur une vérification applicative de l'absence d'écrasement (non atomique),
  et ne détectait pas une réécriture valide d'un point de contrôle.
- Décision :
  1. Identité MinIO dédiée à l'auditeur, politique limitée à l'écriture et à la lecture (aucune suppression, aucune
     modification de bucket). Racine MinIO réservée à l'initialisation.
  2. Écriture conditionnelle atomique (`If-None-Match: *`) : le serveur refuse l'écrasement.
  3. Le vérificateur compte les versions de chaque point de contrôle : plus d'une version = `checkpoint_overwritten`.
  4. Vérification de la cohérence interne des points (nom, portée, plage, signature) : toute incohérence devient une
     anomalie nommée, jamais une exception.
  5. Racine de Merkle, clés Shamir et clés privées : refus d'écrire une clé dans un dépôt de sauvegarde ou dans les
     données PostgreSQL.
- Conséquences : le comportement a été vérifié sur un MinIO réel (série 17, 7 tests, dans la stack Docker) : Object Lock
  COMPLIANCE, versioning actif, refus de suppression par l'auditeur et même par le compte racine. Une réécriture directe
  par l'auditeur reste possible (elle est un droit d'écriture) mais est détectée. Un marqueur de suppression posé par la
  racine est détecté (`checkpoint_deleted`) ; cette détection n'était pas en place avant la vérification de 2026-12-17.
  La production doit utiliser un stockage équivalent (Object Lock ou immutabilité du fournisseur).
- Choix de l'implémentation (2026-12-17) : MinIO communautaire, compilé depuis le tag publié `RELEASE.2025-10-15T17-29-55Z`
  (commit `9e49d5e7…`). Alternatives écartées : SeaweedFS (suppression possible par l'identité « écriture ») ; AIStor
  (licence commerciale) ; RustFS (non vérifié). **Ce choix n'a plus de maintenance amont** : voir
  `docs/stockage-audit-minio.md`, qui documente les risques et les validations juridiques restantes.
