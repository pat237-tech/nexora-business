# Installation sur votre ordinateur (Windows 11)

Tout fonctionne en local avec Docker Desktop. Aucun service payant, aucun hébergement, aucune donnée réelle.

## 0. Prérequis

| Élément | Comment le vérifier | Remarque |
| --- | --- | --- |
| Windows 11 avec virtualisation activée | Gestionnaire des tâches > Performance > Virtualisation : « Activée » | Nécessaire à WSL 2 |
| WSL 2 | `wsl --status` | Installation demandant les droits administrateur |
| Docker Desktop | `docker version` | Installation demandant les droits administrateur ; démarrer Docker Desktop avant la suite |
| 8 Go de mémoire, 10 Go libres | | |
| Application d'authentification sur le téléphone | Google Authenticator, Microsoft Authenticator ou Aegis | Pour la double authentification |
| Node.js 22 (facultatif) | `node --version` | Seulement pour le parcours navigateur (étape 9) |

**Ports utilisés** (tous sur `127.0.0.1`) : 5432 (PostgreSQL), 5173 (application), 8000 (API), 8025 (Mailpit),
9001 (console MinIO). Vérifier qu'aucun autre logiciel ne les occupe :

```powershell
Get-NetTCPConnection -LocalPort 5432,5173,8000,8025,9001 -State Listen -ErrorAction SilentlyContinue
```

La commande ne doit rien afficher. Si un port est occupé, arrêtez le logiciel concerné : **ne modifiez pas** le projet
pour contourner le conflit.

## 1. Préparer le fichier `.env`

Ouvrez PowerShell dans le dossier `nexora-business`, puis :

```powershell
Copy-Item .env.example .env
notepad .env
```

Remplacez **chaque** `changer-moi` par une valeur différente et longue. Pour générer une valeur :

```powershell
docker run --rm python:3.13-slim python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Notez hors de l'ordinateur la valeur de `BACKUP_CIPHER_PASS` : sans elle, les sauvegardes sont illisibles.

Vérifiez le fichier (le script n'affiche aucune valeur) :

```powershell
python scripts/verifier_env.py
```

Le script doit répondre « Fichier .env vérifié ». Corrigez tout ce qu'il signale avant de continuer.

## 2. Démarrer les services de base

```powershell
docker compose -p nexora-business up -d --build db redis mailpit minio
docker compose -p nexora-business ps
```

Attendez que `db` soit `healthy` (1 à 3 minutes au premier lancement, téléchargement des images).

**Ordre impératif.** Démarrez `backup` juste après `db`, avant toute migration : pgBackRest doit avoir créé son dépôt (stanza)
avant la première écriture de journal. Sans ce dépôt, l'archivage WAL de `db` échoue et PostgreSQL entre en récupération.

```powershell
docker compose -p nexora-business up -d --wait backup
docker compose -p nexora-business exec -T -u postgres backup pgbackrest --stanza=nexora check
```n
**MinIO est compilé localement** à partir du tag publié `RELEASE.2025-10-15T17-29-55Z` (commit vérifié pendant la
construction), car les images officielles ne sont plus publiées. Le premier `--build` prend plusieurs minutes et demande
de la mémoire : fermez les applications lourdes. Détails et risques : [stockage-audit-minio.md](stockage-audit-minio.md).

## 3. Migrations (service ponctuel)

Le service `migrate` applique les migrations avec le rôle de migration, puis s'arrête. Il ne doit **pas** être
relancé à chaque démarrage.

```powershell
docker compose -p nexora-business up -d migrate
$cid = docker compose -p nexora-business ps -aq migrate
docker wait $cid
```

`docker wait` doit afficher `0`. Si ce n'est pas le cas : `docker compose -p nexora-business logs migrate`.

## 4. Initialiser MinIO (identité de l'auditeur)

```powershell
docker compose -p nexora-business up -d minio-init
$cid = docker compose -p nexora-business ps -aq minio-init
docker wait $cid
```

Code de sortie `0` attendu. Ce service crée le bucket verrouillé et l'identité `nexora-auditor` avec des droits
limités (écriture et lecture des points de contrôle, aucune suppression), puis s'arrête.

## 5. Démarrer l'API et l'application

```powershell
docker compose -p nexora-business up -d backend frontend
```

Contrôle :

```powershell
Invoke-RestMethod http://localhost:8000/api/health
```

Doit afficher `status : ok`. Puis ouvrez http://localhost:5173 (le premier lancement de l'interface installe ses
dépendances : patientez quelques minutes).

## 6. Activer le journal signé (une seule fois)

```powershell
docker compose -p nexora-business run --rm --no-deps auditor python manage.py audit_keygen --kid k2026-12-r1 --split
```

**Identifiant `k2026-12-r1`** : n'utilisez pas `k2026-12`, dont les parts ont été affichées pendant la mise au point et
doivent être considérées comme exposées.

La commande affiche **3 parts de secours**. Notez-les immédiatement, à **trois endroits distincts et hors de cet
ordinateur** (par exemple deux personnes de confiance et un coffre). Deux parts suffisent pour reconstituer la clé. Elles
ne sont enregistrées nulle part ailleurs : si vous les perdez, le passé reste vérifiable, mais la signature des nouveaux
points devra être renouvelée (procédure dans [journal-des-actions.md](journal-des-actions.md)).

**Ne collez jamais ces parts dans une conversation, un ticket, un fichier du projet ou un journal.** L'exécution doit
être faite dans votre terminal, par la personne qui conserve les parts.

Puis le journaliste démarre et signe ses points (il attend la clé tant qu'elle n'existe pas) :

```powershell
docker compose -p nexora-business up -d auditor
```

## 7. Créer votre entreprise de test

Dans l'application : « Créer mon entreprise », puis scannez le QR code avec votre application d'authentification.
Après la confirmation, **notez les 10 codes de secours** affichés : ils ne seront plus jamais montrés. Ils permettent
de vous connecter si vous perdez votre téléphone.

Mailpit (http://localhost:8025) reçoit les e-mails de réinitialisation du mot de passe.

## 8. Lancer les tests

Les tests créent et recréent **uniquement** la base `nexora_test`, dans un conteneur éphémère. Ils ne touchent ni à
la base `nexora` ni aux données de l'application.

```powershell
docker compose -p nexora-business --profile test run --rm tests pytest -q -rfEs -m "not pgbouncer and not backup"
```

Attendu : tous les tests réussis, série 17 MinIO incluse (exécutée contre le MinIO de la pile). Les exclusions sont
explicites : PgBouncer (absent de la pile locale) et sauvegarde (pgBackRest absent du conteneur de test ; la PITR se lance
à l'étape 10). Tout test `skipped` doit être expliqué dans le compte rendu.

## 9. Parcours navigateur (facultatif, Node.js 22 sur l'ordinateur)

Le parcours s'exécute contre la pile démarrée à l'étape 5 :

```powershell
cd frontend
npm ci
npx playwright install chromium
npm run e2e
cd ..
```

Le parcours crée une entreprise de test, configure la double authentification, se reconnecte, puis se reconnecte
avec un code de secours.

## 10. Sauvegardes et restauration

```powershell
# (le service backup est déjà démarré depuis l'étape 2)
docker compose -p nexora-business exec -u postgres db pgbackrest --stanza=nexora info
```

Le scénario complet de restauration à un instant donné (environ 3 minutes, serveurs PostgreSQL temporaires, aucune base
de travail touchée). Il s'exécute dans un conteneur jetable, sans réseau, à partir de l'image de sauvegarde :

```powershell
$script = (Resolve-Path infra\backup\scenario-pitr.sh).Path
docker run --rm --network none --user postgres --entrypoint bash -e SCENARIO_DIR=/tmp/nexora-scenario `
  -v "${script}:/scenario.sh:ro" nexora-business-backup /scenario.sh
```

Le procès-verbal produit à cette exécution est dans `docs/proces-verbaux/2026-12-17-pitr-conteneur-jetable.md`. Le
conteneur étant supprimé, conservez le journal de sortie si vous voulez garder la trace complète.

## 11. Arrêter sans rien perdre

```powershell
docker compose -p nexora-business stop
```

Pour reprendre : `docker compose -p nexora-business start`.

**Ne jamais utiliser** `docker compose down -v`, `docker volume prune` ou `docker system prune` sans avoir vérifié
la liste des volumes : ces commandes suppriment les données. La réinitialisation complète d'un environnement de test
est une décision à prendre explicitement, volume par volume, après sauvegarde.

## Dépannage

| Symptôme | Cause probable | Action |
| --- | --- | --- |
| `migrate` ne termine pas avec `0` | Base non prête, ou fichier `.env` incorrect | `logs migrate`, puis `verifier_env.py` |
| Le backend répond « permission denied » sur une table | Migrations non appliquées après une mise à jour | Relancer l'étape 3 |
| Mots de passe refusés après modification de `.env` | Les rôles PostgreSQL ne sont créés qu'à la première initialisation du volume `pgdata` | Ne pas supprimer le volume : changer le mot de passe d'un rôle avec `ALTER ROLE`, ou demander une procédure dédiée |
| `auditor` affiche « Clé de signature absente » | Étape 6 non faite | Faire l'étape 6 |
| Un port est occupé | Autre logiciel | Voir le prérequis « Ports utilisés » |
