# P24 : Service de notifications instantanées

Service de notifications en temps réel : Redis (Pub/Sub + Streams) + FastAPI + WebSocket + Console Web.

## Prérequis
- Python 3.10+
- Redis installé dans WSL (Ubuntu) ou sur Linux (sans Docker)

## Installation
```bash
sudo apt update && sudo apt install -y redis-server
sudo service redis-server start
redis-cli ping   # PONG
```

Sous Windows avec WSL :
```powershell
wsl -u root service redis-server start
wsl -e redis-cli ping   # PONG
```

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Fichier `.env` (optionnel, non versionné) :
```env
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_PASSWORD=
CORS_ORIGINS=http://127.0.0.1:8000,http://localhost:8000
```

## Lancement
```powershell
uvicorn main:app --reload
```
- Console Web : http://127.0.0.1:8000/client
- Documentation Swagger : http://127.0.0.1:8000/docs

## Endpoints
| Méthode | URL | Rôle |
|---|---|---|
| GET | `/` | Vérification rapide de l'API |
| GET | `/health` | État minimal de Redis (`{"redis": bool, "service": "p24"}`) |
| GET | `/stats` | Diagnostics globaux (Redis, latence, `active_ws`, `streams_count`, sans identifiants utilisateurs) |
| POST | `/notifications` | Stocke (`XADD`) puis publie (`PUBLISH`) une notification |
| GET | `/history/{user}` | Historique récent (`XREVRANGE`, paramètre `count` de 1 à 50) |
| DELETE | `/history/{user}` | Supprime le Stream Redis de l'utilisateur (`DEL`) |
| GET | `/history/{user}/stats` | Taille du Stream (`XLEN`) |
| WS | `/ws/{user}` | Réception en temps réel (`SUBSCRIBE` + heartbeat `ping`/`pong`) |
| GET | `/client` | Interface web temps réel |

## Modèle de clés et opérations Redis
| Clé | Type | Rôle | Opérations |
|---|---|---|---|
| `notifications:<user>` | Canal Pub/Sub | Diffusion instantanée | `PUBLISH`, `SUBSCRIBE`, `UNSUBSCRIBE` |
| `history:<user>` | Stream (`MAXLEN ~ 50`) | Historique récent | `XADD`, `XREVRANGE`, `XLEN`, `DEL`, `SCAN` |

## Tests
```powershell
python -m pytest -v
```
La suite exécute 28 tests automatisés de l'API (avec simulation des clients Redis).

## Simulation (3 producteurs, 30 notifications)
Ouvrir plusieurs onglets de `/client` (`user42`), puis :
```powershell
python simulation.py
# Options disponibles :
python simulation.py --user user42 --count 15 --delay 0.2
```
