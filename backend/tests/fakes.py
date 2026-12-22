"""Test helpers shared across test files."""
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SUBS = {"centering_front_lr": 55, "centering_front_tb": 52, "centering_back_lr": 60,
        "centering_back_tb": 58, "corners": 8.5, "edges": 9, "surface": 8}


def prediction(psa=8.0, sgc=8.5, status="ok", name="Charizard"):
    if status != "ok":
        return {"status": status, "basis": "dorothy_estimate", "card": None, "psa": None, "sgc": None,
                "flags": {"photo_quality_too_low": status == "retake_photos"},
                "photo_guidance": "Retake in even light." if status == "retake_photos" else None}
    return {
        "status": "ok", "basis": "dorothy_estimate",
        "card": {"name": name, "set_name": "Base Set", "year": 1999, "number": "4/102", "variant": "Holo", "confidence": 0.9},
        "psa": {"grade": psa, "sub_scores": SUBS, "confidence": 0.8, "reasons": ["Consistent with PSA 8 (estimate)"]},
        "sgc": {"grade": sgc, "label": "PRISTINE" if sgc == 10 else None, "sub_scores": SUBS, "confidence": 0.7, "reasons": ["x"]},
        "flags": {}, "photo_guidance": None,
    }


class StubGrader:
    def __init__(self, predict=None, intake=None, slab=None, error=None):
        self._predict = predict or prediction()
        self._intake = intake
        self._slab = slab
        self.error = error
        self.calls = []

    async def predict(self, front, back, category, hint, seller_id):
        self.calls.append(("predict", category, hint, seller_id))
        if self.error:
            raise self.error
        return self._predict

    async def verify_intake(self, seller, vault, original):
        self.calls.append(("verify_intake",))
        if self.error:
            raise self.error
        return self._intake

    async def verify_slab(self, front, back, cert_record):
        self.calls.append(("verify_slab", cert_record))
        if self.error:
            raise self.error
        return self._slab
