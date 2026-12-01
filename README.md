# 📚 BD Telegram Downloader (Web UI)

Outil d'automatisation pour récupérer des bandes dessinées depuis des channels Telegram privés, avec une interface Web complète pour scanner, rechercher, sélectionner visuellement et gérer vos téléchargements (déduplication via [Everything](https://www.voidtools.com/)).

---

## ✨ Fonctionnalités

- 🌐 **Interface Web moderne** : vue **À scrapper** par défaut au démarrage, plus scan Telegram, pile à lire et recherche locale.
- 🏷️ **Scrap & Classement automatique** : nettoyage intelligent des noms de fichiers via **Groq** (`openai/gpt-oss-120b`), récupération des métadonnées (**SensCritique** en priorité avec résumé/critiques/scénariste/dessinateur/URL, fallback **BNF** et **OpenLibrary**), écriture de `ComicInfo.xml` (incluant `<Web>`) et classement dans `F:\BD`.
- 📦 **Conversion CBR → CBZ** : conversion par lot (avec progression en direct et sélection `Shift + clic`) ou à la volée lors du classement, en préservant les images sans recompression inutile.
- ⚖️ **Comparateur & Déduplication (Everything + Komga)** : détection des doublons sur vos disques et dans **Komga**, comparateur côte-à-côte avec feuilleteur, loupe synchronisée, suppression de fichier avec nettoyage des dossiers vides et rescan automatique de Komga.
- 🔞 **Tri des BD en attente** : filtrage par défaut des BD marquées `🔞`, sélection multiple (`Shift + clic`) et bascule rapide.
- 🛒 **Panier & Scan Telegram** : scan des messages non lus, panier de téléchargement, téléchargements parallèles et pile à lire (📌).

---

## 🛠️ Prérequis

| Outil | Rôle |
|-------|------|
| Python 3.10+ | Runtime |
| [Everything](https://www.voidtools.com/) | Moteur de recherche local (déduplication) |
| [7-Zip](https://www.7-zip.org/) | Extraction CBR/RAR pour l'aperçu et la conversion CBZ |
| Compte Telegram | API id + hash sur [my.telegram.org](https://my.telegram.org) |
| Clé API [Groq](https://console.groq.com/) *(optionnel)* | Nettoyage des noms de fichiers pour le scrap (`GROQ_API_KEY` dans `.env`) |
| [Komga](https://komga.org/) *(optionnel)* | Détection de doublons par métadonnées et rescan après suppression |

### Everything — configuration requise
Dans Everything → **Outils → Options → HTTP Server** :
- Activer le serveur HTTP
- Port : `8070` (ou modifier le port via l'interface Web / `config.json`)

---

## 🚀 Installation

```bat
REM 1. Créer et activer le venv
python -m venv venv
venv\Scripts\activate

REM 2. Installer les dépendances
pip install -r requirements.txt

REM 3. Copier et préparer la configuration
copy config.example.json config.json
REM → Editez config.json avec vos api_id et api_hash Telegram
```

---

## 🎮 Utilisation

Pour lancer l'application, double-cliquez simplement sur :
```bat
run_web.bat
```
*(ou `run.bat` qui redirige désormais vers l'interface Web).*

L'interface sera accessible dans votre navigateur à l'adresse : **http://127.0.0.1:8010**

> ⚠️ Au premier lancement, regardez la fenêtre de commande noire (console) : Telegram vous demandera d'entrer votre numéro de téléphone et le code d'authentification reçu par message pour créer la session (`telegram_bd_session.session`).

### ⚙️ Configuration
Toute la configuration (dossiers de recherche, date de départ, nombre de téléchargements simultanés, etc.) peut désormais être modifiée directement via le bouton **"⚙️ Config"** dans l'interface Web.

---

## 📁 Structure du projet

```
projetBDTelegram/
├── web_ui.py               # Serveur FastAPI et Interface Web
├── bd_tools.py             # Scrap (Groq/SensCritique/BNF/OpenLibrary), CBZ & ComicInfo
├── komga_client.py         # Client API Komga (doublons et rescan)
├── telegram_scraper.py     # Logique de communication avec Telegram
├── downloader.py           # Logique de téléchargement asynchrone
├── everything_checker.py   # Connexion à l'API Everything
├── fuzzy_matcher.py        # Comparaison floue des noms
├── logger.py               # Logs console
├── run_web.bat             # Lanceur de l'interface Web
├── run.bat                 # Raccourci vers run_web.bat
├── requirements.txt        # Dépendances Python
├── config.example.json     # Modèle de configuration
├── config.json             # ← Vos identifiants (ignoré par git)
├── thumbs/                 # ← Cache des pochettes (ignoré par git)
└── venv/                   # ← Environnement virtuel (ignoré par git)
```

---

## 🔑 Obtenir les credentials Telegram

1. Allez sur [my.telegram.org](https://my.telegram.org)
2. Connectez-vous avec votre numéro de téléphone
3. **API development tools** → créez une application
4. Copiez `api_id` et `api_hash` dans votre `config.json`
