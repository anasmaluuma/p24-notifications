# Utilisation des outils d'IA (P24)

| Date | Outil | Utilisation | Ce que j'ai verifie / modifie |
|---|---|---|---|
| 2026-11-09 | Claude | Aide au choix de projet (P24) et plan de travail | Lecture du catalogue et des consignes, choix personnel |
| 2026-11-10 | Claude | Explication de Pub/Sub, Streams, schema des cles Redis | Test de chaque commande dans redis-cli |
| 2026-11-12 | Claude | Aide a la mise en place de FastAPI, validation Pydantic | Ecriture manuelle des endpoints / et /health |
| 2026-11-19 | Claude | Code de POST /notifications, WebSocket, page client, script de simulation | Tests Swagger (201, 422), 3 onglets, 30/30 notifications |
| 2026-11-19 | Gemini | Validation du user (regex), endpoint /history/{user}/stats (XLEN), nettoyage WebSocket | Relu, teste, explique |
| 2026-12-12 | Antigravity | Refonte interface client.html, ajout endpoints GET /stats et DELETE /history/{user} dans main.py, options CLI simulation.py, et 18 tests supplementaires dans tests/test_api.py (28 tests) | Verification manuelle des endpoints, conformite P24 et validation pytest -v (28 passed) |

Je reste responsable du code et capable d'expliquer chaque partie.