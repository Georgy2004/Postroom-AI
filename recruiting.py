"""Optional, read-only mirror for approved Apply Connect partners.

Forward signed application events AFTER the primary ATS has accepted them.
Only pseudonymous deduplication keys are retained. Never store applicant profiles.
"""

import hmac
import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

import storage as s

router = APIRouter()
CONFIG = Path(os.getenv("APPLY_ROUTES_FILE") or s.ROOT / "apply_routes.json")


def routes():
    if not CONFIG.exists():
        return {}
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def child_config(child):
    cfg = routes().get(child, {})
    secret = os.getenv(cfg.get("secret_env", ""))
    if not secret:
        raise HTTPException(404)
    return cfg, secret.encode()


@router.get("/hooks/apply/{child}")
def validate(child: str, challengeCode: str, applicationId: str):
    _, secret = child_config(child)
    if applicationId != child or not re.fullmatch(
        r"[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}", challengeCode, re.I
    ):
        raise HTTPException(400)
    return {
        "challengeCode": challengeCode,
        "challengeResponse": hmac.digest(secret, challengeCode.encode(), "sha256").hex(),
    }


@router.post("/hooks/apply/{child}")
async def delivery(child: str, request: Request):
    cfg, secret = child_config(child)
    if request.query_params.get("applicationId", child) != child:
        raise HTTPException(400)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 2_000_000:
            raise HTTPException(413)
        raw.extend(chunk)
    expected = hmac.digest(secret, b"hmacsha256=" + raw, "sha256").hex()
    signature = request.headers.get("x-li-signature", "")
    # Accept the raw-hex header, as well as the prefixed form used by some relays.
    if not hmac.compare_digest(expected.encode(), signature.removeprefix("hmacsha256=").encode()):
        raise HTTPException(403)
    try:
        event = json.loads(raw)
        job, aid = event["externalJobId"], event["jobApplicationId"]
        if not all(isinstance(v, str) and 0 < len(v) <= 1000 for v in (job, aid)):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400) from None
    if job not in cfg["jobs"]:
        raise HTTPException(404)
    receipt = hmac.digest(s.receipt_key(), json.dumps([child, job, aid]).encode(), "sha256").hex()
    s.run("INSERT OR IGNORE INTO applications VALUES(?,?,?,?)", child, job, receipt, s.now())
    return {"received": True}


def job_counts(uid):
    rows = []
    for child, cfg in routes().items():
        for job, route in cfg["jobs"].items():
            if route["user_id"] != uid or not os.getenv(cfg["secret_env"]):
                continue
            item = s.one(
                """SELECT COUNT(*) AS total, MAX(received) AS last_received
                       FROM applications WHERE child=? AND job=?""",
                child,
                job,
            )
            rows.append({**item, "title": route["title"], "job": job})
    return rows
