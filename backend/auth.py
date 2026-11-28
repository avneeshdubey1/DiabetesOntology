"""
RBAC Authentication & Session Security
HMAC-SHA256 signed bearer tokens with strict Role-Based Access Control:
  - doctor  : Full clinical cohort access, PHKG sandbox, notes, uploads, exports
  - patient : Scoped strictly to their own patient_id (403 on cross-patient or doctor routes)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.schemas import UserInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
USERS_FILE = PROJECT_ROOT / "data" / "workspace" / "users.json"
TOKEN_SECRET = os.environ.get("DIKW_TOKEN_SECRET", "dikw-diabetes-digital-twin-rbac-secret-v2").encode("utf-8")
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

security = HTTPBearer(auto_error=False)


def _hash_password(password: str) -> str:
    salt = "dikw-twin-salt-v2"
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def _default_users() -> dict[str, dict[str, Any]]:
    users: dict[str, dict[str, Any]] = {
        "doctor": {
            "username": "doctor",
            "password_hash": _hash_password("doctor123"),
            "role": "doctor",
            "display_name": "Dr. Elena Vance, MD (Endocrinology)",
            "patient_id": None,
        },
        "dr.vance": {
            "username": "dr.vance",
            "password_hash": _hash_password("doctor123"),
            "role": "doctor",
            "display_name": "Dr. Elena Vance, MD (Endocrinology)",
            "patient_id": None,
        },
    }
    return users


def load_users() -> dict[str, dict[str, Any]]:
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not USERS_FILE.exists():
        users = _default_users()
        save_users(users)
        return users
    with USERS_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)
    # Ensure default doctor always exists
    if "doctor" not in data:
        data.update(_default_users())
        save_users(data)
    return data


def save_users(users: dict[str, dict[str, Any]]) -> None:
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with USERS_FILE.open("w", encoding="utf-8") as f:
        json.dump(users, f, indent=2)


def ensure_patient_user(
    patient_id: str,
    display_name: str | None = None,
    password: str = "patient123",
) -> dict[str, str]:
    """Ensure a patient login exists for any seeded or newly uploaded patient."""
    users = load_users()
    uname = patient_id.lower()
    if uname not in users:
        users[uname] = {
            "username": uname,
            "password_hash": _hash_password(password),
            "role": "patient",
            "display_name": display_name or f"Patient {patient_id}",
            "patient_id": patient_id,
        }
        save_users(users)
    return {"username": uname, "password": password, "patient_id": patient_id}


def authenticate_user(username: str, password: str) -> UserInfo | None:
    users = load_users()
    key = username.strip().lower()
    rec = users.get(key)
    if not rec:
        # Also allow matching by patient_id directly (e.g., P_001 -> p_001)
        for u in users.values():
            if u.get("patient_id") and u["patient_id"].lower() == key:
                rec = u
                break
    if not rec:
        return None
    if not hmac.compare_digest(rec["password_hash"], _hash_password(password)):
        return None
    return UserInfo(
        username=rec["username"],
        role=rec["role"],
        display_name=rec["display_name"],
        patient_id=rec.get("patient_id"),
    )


def create_access_token(user: UserInfo) -> str:
    payload = {
        "sub": user.username,
        "role": user.role,
        "display_name": user.display_name,
        "patient_id": user.patient_id,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def decode_access_token(token: str) -> UserInfo:
    try:
        b64, sig = token.split(".", 1)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed bearer token") from exc

    expected = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature")

    padding = "=" * (-len(b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(b64 + padding).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload") from exc

    if payload.get("exp", 0) < int(time.time()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")

    return UserInfo(
        username=payload["sub"],
        role=payload["role"],
        display_name=payload["display_name"],
        patient_id=payload.get("patient_id"),
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> UserInfo:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return decode_access_token(credentials.credentials)


def require_doctor(user: UserInfo = Depends(get_current_user)) -> UserInfo:
    if user.role != "doctor":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Clinical doctor privileges required for this resource",
        )
    return user


def assert_patient_access(user: UserInfo, patient_id: str) -> None:
    if user.role == "doctor":
        return
    if user.role == "patient" and user.patient_id == patient_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Access denied: patient account '{user.patient_id}' cannot access records for '{patient_id}'",
    )
