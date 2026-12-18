from contextlib import asynccontextmanager
import asyncio
import json
import logging
import os
import re
import time
from typing import Literal

import redis
import redis.asyncio as aredis
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from redis.asyncio.retry import Retry as AsyncRetry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("p24")

STREAM_MAXLEN = 50
USER_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")
CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

CONFIG = dict(
    host=os.getenv("REDIS_HOST", "127.0.0.1"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    password=os.getenv("REDIS_PASSWORD") or None,
    decode_responses=True,
    socket_connect_timeout=2,
)

r = redis.Redis(**CONFIG, socket_timeout=5, retry=Retry(NoBackoff(), 0))
ar = aredis.Redis(**CONFIG, health_check_interval=30, retry=AsyncRetry(NoBackoff(), 0))


class ConnectionManager:
    """Tracks active WebSocket connections per user channel."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {}

    def connect(self, user: str, ws: WebSocket) -> None:
        self._connections.setdefault(user, set()).add(ws)

    def disconnect(self, user: str, ws: WebSocket) -> None:
        sockets = self._connections.get(user)
        if not sockets:
            return
        sockets.discard(ws)
        if not sockets:
            self._connections.pop(user, None)

    @property
    def total_connections(self) -> int:
        return sum(len(sockets) for sockets in self._connections.values())


manager = ConnectionManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("P24 Notifications starting (Redis %s:%s)", CONFIG["host"], CONFIG["port"])
    yield
    logger.info("P24 Notifications shutting down")
    for client_obj in (ar,):
        try:
            await client_obj.aclose()
        except Exception:
            pass
    try:
        r.close()
    except Exception:
        pass


app = FastAPI(
    title="P24 Notifications",
    description="Service de notifications en temps reel base sur Redis Pub/Sub, Redis Streams et WebSockets.",
    version="1.1.0",
    lifespan=lifespan,
)

raw_origins = os.getenv("CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000")
allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


class Notification(BaseModel):
    user: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    type: Literal["message", "evenement", "statut"]
    msg: str = Field(min_length=1, max_length=200)
    source: str = Field(default="app", min_length=1, max_length=40)

    @field_validator("msg", "source", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = CONTROL_CHARS_PATTERN.sub("", value).strip()
            return cleaned
        return value


def verifier_user(user: str) -> str:
    if not USER_PATTERN.match(user):
        raise HTTPException(status_code=400, detail="Identifiant utilisateur invalide")
    return user


def _extract_timestamp_ms(stream_id: str) -> int | None:
    if not isinstance(stream_id, str) or "-" not in stream_id:
        return None
    head = stream_id.split("-", 1)[0]
    if head.isdigit():
        return int(head)
    return None


@app.get("/")
def accueil():
    return {"message": "P24 API"}


@app.get("/health")
def health():
    try:
        return {"redis": bool(r.ping()), "service": "p24"}
    except RedisError:
        return {"redis": False, "service": "p24"}


@app.get("/stats")
def service_stats():
    redis_ok = False
    latency_ms: float | None = None
    streams_count = 0

    start = time.perf_counter()
    try:
        redis_ok = bool(r.ping())
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        for idx, _key in enumerate(r.scan_iter(match="history:*", count=100)):
            streams_count = idx + 1
            if idx >= 199:
                break
    except RedisError:
        redis_ok = False
        latency_ms = None

    return {
        "service": "p24",
        "redis": redis_ok,
        "latency_ms": latency_ms,
        "active_ws": manager.total_connections,
        "streams_count": streams_count,
    }


@app.post("/notifications", status_code=201)
def publier(n: Notification):
    champs = {"type": n.type, "msg": n.msg, "source": n.source}
    try:
        id_stream = r.xadd(
            f"history:{n.user}",
            champs,
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
        payload = {
            "id": id_stream,
            "ts": _extract_timestamp_ms(id_stream) or int(time.time() * 1000),
            **champs,
        }
        abonnes = r.publish(f"notifications:{n.user}", json.dumps(payload))
    except RedisError as exc:
        logger.warning("Redis error on publish for user=%s: %s", n.user, exc)
        raise HTTPException(status_code=503, detail="Redis indisponible") from exc
    return {"id": id_stream, "abonnes": abonnes}


@app.get("/history/{user}")
def historique(user: str, count: int = Query(default=10, ge=1, le=STREAM_MAXLEN)):
    user = verifier_user(user)
    try:
        entrees = r.xrevrange(f"history:{user}", count=count)
    except RedisError as exc:
        logger.warning("Redis error on history for user=%s: %s", user, exc)
        raise HTTPException(status_code=503, detail="Redis indisponible") from exc
    return [{"id": i, "ts": _extract_timestamp_ms(i), **champs} for i, champs in entrees]


@app.delete("/history/{user}")
def supprimer_historique(user: str):
    user = verifier_user(user)
    try:
        deleted = r.delete(f"history:{user}")
    except RedisError as exc:
        logger.warning("Redis error on delete history for user=%s: %s", user, exc)
        raise HTTPException(status_code=503, detail="Redis indisponible") from exc
    return {"user": user, "deleted": bool(deleted)}


@app.get("/history/{user}/stats")
def stats_historique(user: str):
    user = verifier_user(user)
    try:
        longueur = r.xlen(f"history:{user}")
    except RedisError as exc:
        logger.warning("Redis error on stats for user=%s: %s", user, exc)
        raise HTTPException(status_code=503, detail="Redis indisponible") from exc
    return {
        "user": user,
        "stream_key": f"history:{user}",
        "xlen": longueur,
        "maxlen": STREAM_MAXLEN,
    }


@app.websocket("/ws/{user}")
async def ws_notifications(ws: WebSocket, user: str):
    if not USER_PATTERN.match(user):
        await ws.close(code=1008, reason="Identifiant utilisateur invalide")
        return

    pubsub = ar.pubsub()
    channel = f"notifications:{user}"

    try:
        await pubsub.subscribe(channel)
    except RedisError as exc:
        logger.warning("Redis subscribe failed for user=%s: %s", user, exc)
        try:
            await pubsub.aclose()
        except Exception:
            pass
        await ws.accept()
        await ws.close(code=1011, reason="Redis indisponible")
        return

    await ws.accept()
    manager.connect(user, ws)
    logger.info("WebSocket connected user=%s (active=%d)", user, manager.total_connections)

    async def envoyer() -> None:
        try:
            async for m in pubsub.listen():
                if m.get("type") == "message":
                    await ws.send_text(m["data"])
        except (WebSocketDisconnect, RuntimeError):
            pass
        except RedisError as exc:
            logger.warning("Redis pubsub stream error for user=%s: %s", user, exc)
            try:
                await ws.close(code=1011, reason="Redis indisponible")
            except Exception:
                pass

    tache = asyncio.create_task(envoyer())
    try:
        while True:
            incoming = await ws.receive_text()
            if incoming.strip() == "ping":
                await ws.send_text(json.dumps({"type": "pong", "ts": int(time.time() * 1000)}))
                continue
            try:
                parsed = json.loads(incoming)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict) and parsed.get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong", "ts": int(time.time() * 1000)}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        manager.disconnect(user, ws)
        tache.cancel()
        try:
            await tache
        except asyncio.CancelledError:
            pass
        for cleanup in (pubsub.unsubscribe(channel), pubsub.aclose()):
            try:
                await cleanup
            except Exception:
                pass
        logger.info("WebSocket disconnected user=%s (active=%d)", user, manager.total_connections)


@app.get("/client")
def client():
    return FileResponse(
        os.path.join(os.path.dirname(__file__), "client.html"),
        headers={"Cache-Control": "no-cache"},
    )
