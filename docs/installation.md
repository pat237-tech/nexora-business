# Installation sur votre ordinateur

Tout fonctionne en local, gratuitement, avec Docker Desktop. Aucun hébergement n'est nécessaire.

## 1. Prérequis (une seule fois)

1. Installer **Docker Desktop** (gratuit pour un usage personnel ou une petite entreprise) depuis docker.com,
   puis le démarrer. Sous Windows, accepter l'activation de WSL 2 si elle est proposée.
2. Disposer d'au moins 8 Go de mémoire et 10 Go d'espace disque libre.
3. Installer une application d'authentification sur votre téléphone (Google Authenticator,
   Microsoft Authenticator ou Aegis) : elle sert à la double authentification.

## 2. Préparer le projet

Ouvrez PowerShell (ou un terminal) dans le dossier `nexora-business`, puis :

```powershell
Copy-Item .env.example .env
notepad .env
```

Dans le fichier `.env`, remplacez **chaque** `changer-moi` par une valeur différente et longue.
Pour générer une valeur aléatoire :

```powershell
docker run --rm python:3.13-slim python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Notez la valeur de `BACKUP_CIPHER_PASS` sur papier ou dans un coffre : sans elle, les sauvegardes
sont illisibles.

## 3. Lancer le logiciel

```powershell
docker compose up -d --build
```

Le premier lancement télécharge les images et prend plusieurs minutes. Ensuite :

| Adresse | Rôle |
| --- | --- |
| http://localhost:5173 | **Nexora Business** (l'application) |
| http://localhost:8025 | Mailpit : boîte e-mail de test (mot de passe oublié, témoin du journal) |
| http://localhost:9001 | MinIO : stockage verrouillé du site B (console) |

Ouvrez http://localhost:5173, cliquez sur « Créer mon entreprise », puis scannez le QR code avec votre
application d'authentification.

## 4. Activer la signature du journal des actions (une seule fois)

```powershell
docker compose run --rm auditor python manage.py audit_keygen --kid k2026-12 --split
docker compose restart auditor
```

La commande affiche **3 parts de secours**. Conservez-les à 3 endroits distincts (par exemple deux
personnes de confiance et un coffre). Deux parts suffisent pour reconstituer la clé si elle est perdue.

## 5. Créer un compte d'administration Nexora (facultatif)

```powershell
docker compose exec backend python manage.py create_platform_admin --email admin@nexora.cm --full-name "Admin Nexora"
```

## 6. Lancer les tests

```powershell
docker compose exec backend pytest -q
```

Le scénario complet de sauvegarde et de restauration (environ 3 minutes) :

```powershell
docker compose exec -u postgres db scenario-pitr.sh
```

Le parcours dans le navigateur (facultatif, demande d'installer Node.js 22 sur votre ordinateur) :

```powershell
cd frontend; npm ci; npx playwright install chromium; npm run e2e
```

## 7. Arrêter, redémarrer

```powershell
docker compose stop        # arrêt, les données sont conservées
docker compose up -d       # redémarrage
```

Ne lancez **jamais** `docker compose down -v` : l'option `-v` efface les données et les sauvegardes.

## En cas de problème

| Symptôme | Solution |
| --- | --- |
| « port is already allocated » | Un autre logiciel utilise le port 5432, 5173 ou 8000 : arrêtez-le. |
| Le code à 6 chiffres est refusé | Vérifiez l'heure de votre téléphone (réglage automatique) ; attendez le code suivant. |
| Erreur dans un script `.sh` sous Windows | Le dossier a été converti en fin de ligne Windows : réinstallez-le depuis l'archive fournie. |
| Voir ce qui se passe | `docker compose logs -f backend` (ou `db`, `backup`, `auditor`) |
