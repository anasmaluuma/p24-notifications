import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from starlette.websockets import WebSocketDisconnect

from main import app, ar, r

client = TestClient(app)

NOTIF = {"user": "user42", "type": "message", "msg": "Test", "source": "pytest"}


def test_accueil():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "P24 API"}
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"


def test_health_redis_ok():
    with patch.object(r, "ping", return_value=True):
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"redis": True, "service": "p24"}


def test_health_redis_down():
    with patch.object(r, "ping", side_effect=RedisError("down")):
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"redis": False, "service": "p24"}


def test_service_stats_ok():
    with patch.object(r, "ping", return_value=True), \
         patch.object(r, "scan_iter", return_value=iter(["history:user42", "history:alice"])):
        response = client.get("/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "p24"
    assert body["redis"] is True
    assert body["streams_count"] == 2
    assert isinstance(body["active_ws"], int)
    assert "active_users" not in body


def test_service_stats_redis_down():
    with patch.object(r, "ping", side_effect=RedisError("down")):
        response = client.get("/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["redis"] is False
    assert body["latency_ms"] is None


def test_notification_valide():
    with patch.object(r, "xadd", return_value="123-0") as mock_xadd, \
         patch.object(r, "publish", return_value=1) as mock_pub:
        response = client.post("/notifications", json=NOTIF)
    assert response.status_code == 201
    assert response.json() == {"id": "123-0", "abonnes": 1}
    mock_xadd.assert_called_once()
    mock_pub.assert_called_once()
    pub_payload = json.loads(mock_pub.call_args.args[1])
    assert pub_payload["id"] == "123-0"
    assert pub_payload["ts"] == 123
    assert pub_payload["msg"] == "Test"


def test_notification_normalizes_whitespace_and_control_chars():
    with patch.object(r, "xadd", return_value="456-0") as mock_xadd, \
         patch.object(r, "publish", return_value=0):
        response = client.post(
            "/notifications",
            json={"user": "user42", "type": "statut", "msg": "  Bonjour\x00  ", "source": "  shop  "},
        )
    assert response.status_code == 201
    fields = mock_xadd.call_args.args[1]
    assert fields == {"type": "statut", "msg": "Bonjour", "source": "shop"}


def test_notification_type_invalide():
    response = client.post("/notifications", json={**NOTIF, "type": "invalid"})
    assert response.status_code == 422


def test_notification_message_vide():
    response = client.post("/notifications", json={**NOTIF, "msg": ""})
    assert response.status_code == 422


def test_notification_message_whitespace_only():
    response = client.post("/notifications", json={**NOTIF, "msg": "    "})
    assert response.status_code == 422


def test_notification_source_invalide():
    assert client.post("/notifications", json={**NOTIF, "source": "   "}).status_code == 422
    assert client.post("/notifications", json={**NOTIF, "source": "x" * 41}).status_code == 422


def test_notification_user_invalide():
    response = client.post("/notifications", json={**NOTIF, "user": "user@42"})
    assert response.status_code == 422


def test_redis_indisponible():
    with patch.object(r, "xadd", return_value="123-0"), \
         patch.object(r, "publish", side_effect=RedisError):
        response = client.post("/notifications", json=NOTIF)
    assert response.status_code == 503
    assert response.json()["detail"] == "Redis indisponible"


def test_redis_xadd_indisponible():
    with patch.object(r, "xadd", side_effect=RedisError):
        response = client.post("/notifications", json=NOTIF)
    assert response.status_code == 503
    assert response.json()["detail"] == "Redis indisponible"


def test_historique_ok():
    fake = [("1700000000000-0", {"type": "message", "msg": "Bonjour", "source": "pytest"})]
    with patch.object(r, "xrevrange", return_value=fake):
        response = client.get("/history/user42")
    assert response.status_code == 200
    item = response.json()[0]
    assert item["msg"] == "Bonjour"
    assert item["id"] == "1700000000000-0"
    assert item["ts"] == 1700000000000


def test_historique_count_validation():
    assert client.get("/history/user42?count=0").status_code == 422
    assert client.get("/history/user42?count=51").status_code == 422
    with patch.object(r, "xrevrange", return_value=[]) as mock_rev:
        res = client.get("/history/user42?count=25")
    assert res.status_code == 200
    mock_rev.assert_called_once_with("history:user42", count=25)


def test_historique_user_invalide():
    response = client.get("/history/user@42")
    assert response.status_code == 400
    assert response.json()["detail"] == "Identifiant utilisateur invalide"


def test_historique_redis_error():
    with patch.object(r, "xrevrange", side_effect=RedisError):
        response = client.get("/history/user42")
    assert response.status_code == 503


def test_delete_historique_ok():
    with patch.object(r, "delete", return_value=1):
        response = client.delete("/history/user42")
    assert response.status_code == 200
    assert response.json() == {"user": "user42", "deleted": True}


def test_delete_historique_user_invalide():
    response = client.delete("/history/user@42")
    assert response.status_code == 400


def test_delete_historique_redis_error():
    with patch.object(r, "delete", side_effect=RedisError):
        response = client.delete("/history/user42")
    assert response.status_code == 503


def test_stats_ok():
    with patch.object(r, "xlen", return_value=5):
        response = client.get("/history/user42/stats")
    assert response.status_code == 200
    assert response.json()["xlen"] == 5
    assert response.json()["user"] == "user42"
    assert response.json()["maxlen"] == 50


def test_stats_user_invalide():
    assert client.get("/history/user@42/stats").status_code == 400


def test_stats_redis_error():
    with patch.object(r, "xlen", side_effect=RedisError):
        assert client.get("/history/user42/stats").status_code == 503


def test_client_page():
    response = client.get("/client")
    assert response.status_code == 200
    assert "P24 Notifications" in response.text
    assert "XREVRANGE" in response.text


def test_websocket_invalid_user():
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/bad@user"):
            pass
    assert exc.value.code == 1008


def test_websocket_ping_pong_and_message():
    payload = json.dumps({"id": "999-0", "ts": 999, "type": "message", "msg": "Live!", "source": "pytest"})

    async def fake_listen():
        yield {"type": "message", "data": payload}
        await asyncio.sleep(0.2)

    mock_pubsub = MagicMock()
    mock_pubsub.subscribe = AsyncMock()
    mock_pubsub.unsubscribe = AsyncMock()
    mock_pubsub.aclose = AsyncMock()
    mock_pubsub.listen = fake_listen

    with patch.object(ar, "pubsub", return_value=mock_pubsub):
        with client.websocket_connect("/ws/user42") as ws:
            live_msg = json.loads(ws.receive_text())
            assert live_msg["msg"] == "Live!"
            assert live_msg["id"] == "999-0"

            ws.send_text(json.dumps({"type": "ping"}))
            pong = json.loads(ws.receive_text())
            assert pong["type"] == "pong"
            assert isinstance(pong["ts"], int)

    mock_pubsub.subscribe.assert_awaited_once_with("notifications:user42")
    mock_pubsub.unsubscribe.assert_awaited_once_with("notifications:user42")
    mock_pubsub.aclose.assert_awaited_once()


def test_websocket_redis_subscribe_error():
    mock_pubsub = MagicMock()
    mock_pubsub.subscribe = AsyncMock(side_effect=RedisError("redis down"))
    mock_pubsub.aclose = AsyncMock()

    with patch.object(ar, "pubsub", return_value=mock_pubsub):
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws/user42") as ws:
                ws.receive_text()
    assert exc.value.code == 1011
    mock_pubsub.aclose.assert_awaited_once()
