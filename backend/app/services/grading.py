"""Talks to Dorothy's grading service (dorothy-guardian-core /grading/*)."""
import json

import httpx
from fastapi import HTTPException

from ..config import settings


class GradingUnavailable(Exception):
    pass


class GradingClient:
    def __init__(self, base_url: str, service_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.service_key = service_key
        self.transport = transport

    async def _post(self, path: str, files: dict, data: dict, seller_id: str | None = None) -> dict:
        headers = {"X-Service-Key": self.service_key}
        if seller_id:
            headers["X-Seller-Id"] = seller_id
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=200) as c:
                r = await c.post(f"{self.base_url}{path}", files=files, data=data, headers=headers)
        except httpx.TransportError as e:
            raise GradingUnavailable(str(e) or type(e).__name__) from e
        if r.status_code >= 500 or r.status_code in (401, 429, 503):
            raise GradingUnavailable(f"Dorothy returned HTTP {r.status_code}")
        if r.status_code >= 400:  # our request was bad (image type/size): pass the reason through
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise HTTPException(r.status_code, f"Grading: {detail}")
        return r.json()

    async def predict(self, front: bytes, back: bytes, category: str, hint: str | None, seller_id: str) -> dict:
        data = {"category": category} | ({"hint": hint[:200]} if hint else {})
        return await self._post("/grading/predict", {"front": ("front", front), "back": ("back", back)}, data, seller_id)

    async def verify_intake(self, seller: tuple[bytes, bytes], vault: tuple[bytes, bytes], original: dict) -> dict:
        files = {"seller_front": ("sf", seller[0]), "seller_back": ("sb", seller[1]),
                 "vault_front": ("vf", vault[0]), "vault_back": ("vb", vault[1])}
        return await self._post("/grading/verify-intake", files, {"original": json.dumps(original)})

    async def verify_slab(self, front: bytes, back: bytes, cert_record: dict) -> dict:
        return await self._post("/grading/verify-slab", {"front": ("f", front), "back": ("b", back)},
                                {"cert_record": json.dumps(cert_record)})


class DevGradingClient:
    """Local development without Dorothy: returns a fixed, clearly-labelled sample estimate."""

    _subs = {"centering_front_lr": 55, "centering_front_tb": 55, "centering_back_lr": 60, "centering_back_tb": 60,
             "corners": 8, "edges": 8, "surface": 8}

    def _grades(self):
        return {"psa": {"grade": 8.0, "sub_scores": self._subs, "confidence": 0.5,
                        "reasons": ["Development sample: Dorothy is not connected (estimate)"]},
                "sgc": {"grade": 8.0, "label": None, "sub_scores": self._subs, "confidence": 0.5,
                        "reasons": ["Development sample: Dorothy is not connected (estimate)"]}}

    async def predict(self, front, back, category, hint, seller_id):
        name = (hint or "Unidentified card").strip()[:200]
        return {"status": "ok", "basis": "dorothy_estimate", "flags": {}, "photo_guidance": None,
                "card": {"name": name, "set_name": None, "year": None, "number": None, "variant": None,
                         "confidence": 0.1}, **self._grades()}

    async def verify_intake(self, seller, vault, original):
        return {"status": "ok", "basis": "dorothy_estimate", "same_card": "yes",
                "match_reasons": ["Development sample"], "condition_changes": [], "flags": {},
                "photo_guidance": None, **self._grades()}

    async def verify_slab(self, front, back, cert_record):
        return {"status": "ok", "verdict": "consistent", "label_matches_record": True,
                "card_matches_record": True, "tamper_signs": [], "photo_guidance": None}


def get_grading_client():
    if settings.dorothy_url:
        return GradingClient(settings.dorothy_url, settings.dorothy_service_key)
    return DevGradingClient()
