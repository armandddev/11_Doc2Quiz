# 11_Doc2Quiz

Un outil pédagogique permettant aux enseignants de transformer instantanément leurs supports de cours en questionnaires d'auto-évaluation interactifs.

## Prérequis

- Python 3.12
- Docker & Docker Compose
- Une instance Ollama accessible (locale ou distante)

## Installation

```bash
pip install -r requirements.txt
```

Copier le fichier d'environnement et le compléter :

```bash
cp .env.sample .env
```

## Lancement

### Sans Docker

```bash
# Windows
$env:PYTHONPATH="src"
python src/Doc2Quiz/ui_gradio.py

# Linux / macOS
PYTHONPATH=src python src/Doc2Quiz/ui_gradio.py
```

### Avec Docker

```bash
docker compose build
docker compose up -d
```

## Lancer les tests

```bash
# Linux / macOS, tous les tests (appelle le serveur Ollama s'il répond, plusieurs minutes)
.venv/bin/python -m pytest test -v

# Linux / macOS, sans le serveur Ollama (quelques secondes, les tests qui en ont besoin sont ignorés)
OLLAMA_BASE_URL=http://127.0.0.1:9 OLLAMA_MAX_RETRIES=1 OLLAMA_RETRY_BACKOFF_S=0 .venv/bin/python -m pytest test -q

# Windows
pytest test/ -v
```

## Variables d'environnement

À renseigner dans `.env` (voir `.env.sample`).

| Variable                 | Description                                         | Exemple                     |
| ------------------------ | --------------------------------------------------- | --------------------------- |
| `OLLAMA_BASE_URL`        | URL de l'instance Ollama                            | `http://10.22.28.190:11434` |
| `OLLAMA_DEFAULT_LLM`     | Modèle de texte                                     | `gemma4:26b`                |
| `OLLAMA_DEFAULT_VLM`     | Modèle de vision                                    | `qwen3-vl:8b-instruct`      |
| `OLLAMA_DEFAULT_EMBED`   | Modèle d'embeddings                                 | voir `.env.sample`          |
| `MONGO_PASSWORD`         | Mot de passe MongoDB (obligatoire)                  | à choisir                   |
| `MONGO_EXPRESS_PASSWORD` | Mot de passe de mongo-express (utilisateur `admin`) | à choisir                   |

Facultatives : `OLLAMA_TIMEOUT_S` (600), `OLLAMA_MAX_RETRIES` (3), `OLLAMA_RETRY_BACKOFF_S` (1.0), `OLLAMA_MAX_CONCURRENT_CALLS` (4).

Avec Docker, `docker-compose.yml` fournit les autres réglages MongoDB. **Sans Docker**, ajouter aussi dans `.env` :

```
MONGO_USER=app_user
MONGO_HOST=localhost
MONGO_PORT=27017
MONGO_DB=app_db
```

MongoDB doit alors tourner, par exemple avec `docker compose up -d mongo`.

MongoDB (port 27017) et mongo-express (port 8081) ne sont accessibles que depuis la machine qui les héberge.

## Architecture

```
src/
├─ Doc2Quiz/                       # Application
│   ├─ ui_gradio.py                # Interface Gradio (point d'entrée)
│   ├─ ui_export.py                # Boutons de téléchargement
│   ├─ auth.py                     # Inscription, connexion, profil, suppression de compte
│   ├─ db.py                       # Connexion MongoDB (Motor, asynchrone)
│   ├─ context.py                  # Contexte de session
│   ├─ config.py                   # Configuration (.env et config.yaml)
│   ├─ compare_modes.py            # Script de comparaison des modes de prompt
│   ├─ pages/                      # Un fichier par écran
│   ├─ service/                    # Logique métier
│   │   ├─ core.py                 # Génération et extension de QCM
│   │   ├─ prompts.py              # Consignes envoyées au modèle
│   │   ├─ vlm_service.py          # Description des images
│   │   ├─ modif_service.py        # Correction des questions
│   │   ├─ feedback_service.py     # Retours utilisateur
│   │   ├─ context_summary_service.py  # Résumé des retours
│   │   ├─ import_service.py, qcm_parser.py  # Import GIFT et Moodle XML
│   │   ├─ qcm_export.py           # Export
│   │   ├─ history_service.py      # Historique des QCM
│   │   ├─ auth_service.py         # Connexion côté interface
│   │   ├─ anti_verbatim.py        # Détection de copie du cours
│   │   └─ comparison/             # Mesures de comparaison
│   ├─ storage/                    # Accès MongoDB : générations, retours, résumés, entraînements
│   ├─ ollama_client/              # Client HTTP vers Ollama
│   └─ Template/                   # Questions d'exemple
│
└─ shared/                         # Code commun
    ├─ document/                   # Extraction PDF et Markdown, segmentation
    ├─ qcm.py                      # Modification des questions
    ├─ llm_usage.py                # Suivi de progression et des tokens
    └─ logging.py

test/                              # Tests pytest
docker/                            # Dockerfile
docker-compose.yml
config.yaml
.env.sample
requirements.txt
```
