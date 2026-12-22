"""Live price updates over WebSocket, one channel per tradable class (single process)."""
from collections import defaultdict

from fastapi import WebSocket

from . import db
from .services.prices import class_summary

_channels: dict[str, set[WebSocket]] = defaultdict(set)


async def subscribe(class_id: str, ws: WebSocket) -> None:
    await ws.accept()
    _channels[class_id].add(ws)


def unsubscribe(class_id: str, ws: WebSocket) -> None:
    _channels[class_id].discard(ws)


async def broadcast(class_id: str) -> None:
    if not _channels.get(class_id):
        return
    async with db.sessionmaker()() as s:
        msg = {"class_id": class_id, "summary": await class_summary(s, class_id)}
    for ws in list(_channels[class_id]):
        try:
            await ws.send_json(msg)
        except Exception:
            unsubscribe(class_id, ws)
