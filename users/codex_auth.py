import base64
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

import requests
from django.utils import timezone


CODEX_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
CODEX_AUTH_ISSUER = "https://auth.openai.com"
CODEX_CHATGPT_BASE_URL = "https://chatgpt.com/backend-api/codex"
CODEX_DEVICE_LOGIN_TIMEOUT_MINUTES = 15


class CodexAuthError(RuntimeError):
    pass


class CodexDevicePending(CodexAuthError):
    pass


def start_device_code_login() -> dict[str, Any]:
    response = requests.post(
        f"{CODEX_AUTH_ISSUER}/api/accounts/deviceauth/usercode",
        json={"client_id": CODEX_CLIENT_ID},
        timeout=15,
    )
    if not response.ok:
        raise CodexAuthError(f"Codex auth request failed with status {response.status_code}.")
    data = response.json()
    if not isinstance(data, dict):
        raise CodexAuthError("Codex auth response was not an object.")

    user_code = str(data.get("user_code") or data.get("usercode") or "").strip()
    device_auth_id = str(data.get("device_auth_id") or "").strip()
    if not user_code or not device_auth_id:
        raise CodexAuthError("Codex auth response did not include a user code.")

    try:
        interval = int(str(data.get("interval") or "5").strip())
    except ValueError:
        interval = 5

    return {
        "verification_url": f"{CODEX_AUTH_ISSUER}/codex/device",
        "user_code": user_code,
        "device_auth_id": device_auth_id,
        "interval": max(1, interval),
        "expires_at": (
            timezone.now() + timedelta(minutes=CODEX_DEVICE_LOGIN_TIMEOUT_MINUTES)
        ).isoformat(),
    }


def poll_device_code_login(device_code: dict[str, Any]) -> dict[str, str]:
    if timezone.now() > datetime.fromisoformat(device_code["expires_at"]):
        raise CodexAuthError("Codex login code expired. Start a new login.")

    response = requests.post(
        f"{CODEX_AUTH_ISSUER}/api/accounts/deviceauth/token",
        json={
            "device_auth_id": device_code["device_auth_id"],
            "user_code": device_code["user_code"],
        },
        timeout=15,
    )
    if response.status_code in {403, 404}:
        raise CodexDevicePending("Codex login is still waiting for authorization.")
    if not response.ok:
        raise CodexAuthError(f"Codex auth polling failed with status {response.status_code}.")

    code_data = response.json()
    if not isinstance(code_data, dict):
        raise CodexAuthError("Codex auth polling response was not an object.")

    authorization_code = str(code_data.get("authorization_code") or "").strip()
    code_verifier = str(code_data.get("code_verifier") or "").strip()
    if not authorization_code or not code_verifier:
        raise CodexAuthError("Codex auth polling response did not include login credentials.")

    return exchange_code_for_tokens(authorization_code, code_verifier)


def exchange_code_for_tokens(authorization_code: str, code_verifier: str) -> dict[str, str]:
    response = requests.post(
        f"{CODEX_AUTH_ISSUER}/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": authorization_code,
            "redirect_uri": f"{CODEX_AUTH_ISSUER}/deviceauth/callback",
            "client_id": CODEX_CLIENT_ID,
            "code_verifier": code_verifier,
        },
        timeout=20,
    )
    if not response.ok:
        raise CodexAuthError(f"Codex token exchange failed with status {response.status_code}.")
    return _validate_token_bundle(response.json())


def refresh_token_bundle(bundle: dict[str, str]) -> dict[str, str]:
    response = requests.post(
        f"{CODEX_AUTH_ISSUER}/oauth/token",
        json={
            "client_id": CODEX_CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": bundle["refresh_token"],
        },
        timeout=20,
    )
    if not response.ok:
        raise CodexAuthError(f"Codex token refresh failed with status {response.status_code}.")

    refreshed = response.json()
    merged = {**bundle, **{k: v for k, v in refreshed.items() if v}}
    return _validate_token_bundle(merged)


def serialize_token_bundle(bundle: dict[str, str]) -> str:
    return json.dumps(bundle, separators=(",", ":"))


def deserialize_token_bundle(raw: str | None) -> dict[str, str] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        return _validate_token_bundle(data)
    except CodexAuthError:
        return None


def get_profile_access_token(profile):
    """Resolve and refresh the encrypted ChatGPT connection shared by features."""
    bundle = deserialize_token_bundle(profile.get_api_key("openai_chatgpt"))
    if not bundle:
        return None
    if not access_token_expires_soon(bundle):
        return bundle["access_token"]
    try:
        refreshed = refresh_token_bundle(bundle)
    except CodexAuthError:
        return bundle["access_token"]
    if refreshed != bundle:
        profile.set_api_key("openai_chatgpt", serialize_token_bundle(refreshed))
        profile.save(update_fields=["openai_chatgpt_token_enc"])
    return refreshed["access_token"]


def token_bundle_summary(bundle: dict[str, str]) -> dict[str, Any]:
    payload = decode_jwt_payload(bundle["id_token"]) or {}
    profile = payload.get("https://api.openai.com/profile") or {}
    auth = payload.get("https://api.openai.com/auth") or {}
    exp = payload.get("exp")
    return {
        "email": payload.get("email") or profile.get("email"),
        "plan": auth.get("chatgpt_plan_type"),
        "account_id": auth.get("chatgpt_account_id"),
        "expires_at": (
            datetime.fromtimestamp(exp, tz=dt_timezone.utc).isoformat()
            if isinstance(exp, (int, float))
            else None
        ),
    }


def access_token_expires_soon(bundle: dict[str, str]) -> bool:
    exp = (decode_jwt_payload(bundle["access_token"]) or {}).get("exp")
    if not isinstance(exp, (int, float)):
        return False
    expires_at = datetime.fromtimestamp(exp, tz=dt_timezone.utc)
    return expires_at <= timezone.now() + timedelta(minutes=5)


def decode_jwt_payload(jwt: str) -> dict[str, Any] | None:
    parts = jwt.split(".")
    if len(parts) < 2 or not parts[1]:
        return None
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload.encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _validate_token_bundle(data: dict[str, Any]) -> dict[str, str]:
    id_token = str(data.get("id_token") or "").strip()
    access_token = str(data.get("access_token") or "").strip()
    refresh_token = str(data.get("refresh_token") or "").strip()
    if not access_token or not refresh_token:
        raise CodexAuthError("Codex token response did not include access and refresh tokens.")
    return {
        "id_token": id_token,
        "access_token": access_token,
        "refresh_token": refresh_token,
    }
