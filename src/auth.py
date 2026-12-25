"""OIDC-compatible JWT authentication, RBAC enforcement, and Break-the-Glass policy."""
import base64
import hashlib
import hmac
import json
import os
import time

ROLES = {"RN", "Charge_RN", "Provider_MD_NP", "Compliance_Auditor", "System_Admin"}

NURSE_PROFILES = [
    {
        "badge_id": "RN-4412",
        "pin": "1234",
        "display_name": "Priya Deshmukh, RN, BSN",
        "roles": ["RN"],
        "assigned_units": ["Med-Surg 4B", "Step-Down 3A", "Medical ICU", "unit_medsurg_1"],
        "shift": "Day Shift (07:00 - 19:00)",
    },
    {
        "badge_id": "RN-5108",
        "pin": "1234",
        "display_name": "Rahul Nair, RN",
        "roles": ["RN"],
        "assigned_units": ["Med-Surg 4B", "Step-Down 3A", "Medical ICU", "unit_medsurg_1"],
        "shift": "Night Shift (19:00 - 07:00)",
    },
    {
        "badge_id": "CRN-2091",
        "pin": "2091",
        "display_name": "Anjali Kulkarni, MSN, Charge RN",
        "roles": ["Charge_RN", "RN"],
        "assigned_units": ["Med-Surg 4B", "Step-Down 3A", "Medical ICU", "unit_medsurg_1"],
        "shift": "Charge Coverage",
    },
    {
        "badge_id": "AUD-9001",
        "pin": "9001",
        "display_name": "Vikram Joshi, Clinical Auditor",
        "roles": ["Compliance_Auditor"],
        "assigned_units": [],
        "shift": "Quality & Compliance",
    },
]


def authenticate_nurse_badge(badge_id: str, pin: str) -> dict:
    """Authenticate a hospital nurse profile by badge ID and PIN, returning profile + JWT."""
    badge_clean = badge_id.strip().upper()
    profile = next((p for p in NURSE_PROFILES if p["badge_id"] == badge_clean), None)
    if not profile or not hmac.compare_digest(profile["pin"], pin.strip()):
        raise ValueError("Invalid hospital badge ID or PIN")
    token = issue_token(
        sub=profile["badge_id"],
        display_name=profile["display_name"],
        roles=profile["roles"],
        assigned_units=profile["assigned_units"],
    )
    return {
        "badge_id": profile["badge_id"],
        "display_name": profile["display_name"],
        "roles": profile["roles"],
        "assigned_units": profile["assigned_units"],
        "shift": profile["shift"],
        "token": token,
    }


def _secret() -> bytes:
    env = os.getenv("SHIFTCARE_ENV", "dev")
    secret = os.getenv("SHIFTCARE_JWT_SECRET")
    if not secret:
        if env == "prod":
            raise RuntimeError("SHIFTCARE_JWT_SECRET must be configured in production")
        secret = "shiftcare-dev-secret-do-not-use-in-prod"
    return secret.encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def issue_token(
    sub: str,
    display_name: str,
    roles: list[str],
    assigned_units: list[str] | None = None,
    ttl_seconds: int = 3600,
) -> str:
    """Issue an HS256 JWT carrying clinician identity, roles, and unit assignments."""
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": sub,
                "display_name": display_name,
                "roles": roles,
                "assigned_units": assigned_units or ["unit_medsurg_1"],
                "iat": now,
                "exp": now + ttl_seconds,
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(_secret(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def verify_token(token: str) -> dict:
    """Verify JWT signature and expiration; raise ValueError on invalid token."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed bearer token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(_secret(), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise ValueError("Invalid token signature")
    claims = json.loads(_b64url_decode(payload_b64))
    if claims.get("exp", 0) < int(time.time()):
        raise ValueError("Token expired")
    return claims


def require_role(claims: dict, allowed_roles: set[str]) -> None:
    user_roles = set(claims.get("roles", []))
    if not (user_roles & allowed_roles):
        raise PermissionError(f"Role {sorted(user_roles)} not authorized for this action")


def check_unit_access(
    claims: dict,
    unit_id: str,
    *,
    break_the_glass: bool = False,
    reason: str = "",
) -> bool:
    """Enforce unit assignment; returns True if Break-the-Glass override was exercised."""
    roles = set(claims.get("roles", []))
    if "Charge_RN" in roles or "Compliance_Auditor" in roles:
        return False
    if unit_id in claims.get("assigned_units", []):
        return False
    if break_the_glass and reason.strip():
        return True
    raise PermissionError(f"Clinician not assigned to unit '{unit_id}'; break-the-glass reason required")
