"""Production Starlette ASGI API for ShiftCare clinical handoff operations."""
import json
from pathlib import Path
from urllib.parse import urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from src import service
from src.auth import NURSE_PROFILES, authenticate_nurse_badge, check_unit_access, require_role, verify_token
from src.document import pdf_bytes, unit_census
from src.fhir import to_fhir_composition
from src.rag import retrieve_relevant_chunks
from src.telemetry import inc, prometheus_text

ROOT = Path(__file__).resolve().parents[1]
PATIENTS_DIR = ROOT / "data" / "patients"
FRONTEND_DIR = ROOT / "frontend"
_IDEMPOTENCY_CACHE: dict[str, dict] = {}


def _load_records() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(PATIENTS_DIR.glob("patient_*.json"))}


def _authenticate(request: Request) -> dict:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise ValueError("Missing Bearer token")
    return verify_token(auth_header.split(" ", 1)[1].strip())


def _find_handoff(handoff_id: str) -> dict | None:
    with service.database() as conn:
        row = conn.execute("SELECT payload FROM documents WHERE id=?", (handoff_id,)).fetchone()
        return json.loads(row[0]) if row else None


async def login_nurse(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        session = authenticate_nurse_badge(body["badge_id"], body["pin"])
        return JSONResponse(session)
    except (KeyError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)


async def list_nurse_profiles(_: Request) -> JSONResponse:
    return JSONResponse({
        "profiles": [
            {k: v for k, v in p.items() if k != "pin"}
            for p in NURSE_PROFILES
        ]
    })


async def health_live(_: Request) -> JSONResponse:
    return JSONResponse({"status": "live"})


async def health_ready(_: Request) -> JSONResponse:
    try:
        with service.database() as conn:
            conn.execute("SELECT 1").fetchone()
        return JSONResponse({"status": "ready", "database": "ok"})
    except Exception as exc:
        return JSONResponse({"status": "degraded", "error": str(exc)}, status_code=503)


async def metrics(_: Request) -> PlainTextResponse:
    return PlainTextResponse(prometheus_text(), media_type="text/plain; version=0.0.4")


async def smart_launch(request: Request) -> JSONResponse:
    iss = request.query_params.get("iss", "https://fhir.sandbox.local/r4")
    launch = request.query_params.get("launch", "demo-launch-token")
    params = urlencode({"response_type": "code", "scope": "launch openid fhirUser patient/*.read", "iss": iss, "launch": launch})
    return JSONResponse({"authorize_redirect": f"{iss}/oauth2/authorize?{params}", "iss": iss, "launch": launch})


async def smart_callback(request: Request) -> JSONResponse:
    patient_id = request.query_params.get("patient", "patient_001")
    encounter_id = request.query_params.get("encounter", "encounter_001")
    return JSONResponse({"status": "bound", "patient_id": patient_id, "encounter_id": encounter_id})


async def get_census(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN", "Provider_MD_NP", "Compliance_Auditor"})
        unit_id = request.query_params.get("unit_id", "unit_medsurg_1")
        btg = request.query_params.get("break_the_glass", "false").lower() == "true"
        btg_reason = request.query_params.get("reason", "")
        used_btg = check_unit_access(claims, unit_id, break_the_glass=btg, reason=btg_reason)
        records = _load_records()
        docs_by_patient = {pid: service.documents(pid) for pid in records}
        if used_btg:
            service.log_access("unit", unit_id, "census", 1, "census", "break_the_glass_census", claims["display_name"])
        return JSONResponse({"unit_id": unit_id, "patients": unit_census(records, docs_by_patient)})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)


async def create_handoff(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        idem_key = request.headers.get("idempotency-key")
        if idem_key and idem_key in _IDEMPOTENCY_CACHE:
            return JSONResponse(_IDEMPOTENCY_CACHE[idem_key], status_code=200)
        body = await request.json()
        state = service.create(body["patient_id"], body["encounter_id"], body.get("mode", "template"))
        if idem_key:
            _IDEMPOTENCY_CACHE[idem_key] = state
        return JSONResponse(state, status_code=201)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 400)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)


async def get_handoff(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN", "Provider_MD_NP", "Compliance_Auditor"})
        hid = request.path_params["handoff_id"]
        state = _find_handoff(hid)
        if not state:
            return JSONResponse({"error": "Handoff not found"}, status_code=404)
        service.log_access(
            state["patient_id"], state["encounter_id"], hid, state["version"],
            state["snapshot_id"], "viewed_handoff", claims["display_name"],
        )
        return JSONResponse(state)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)


async def edit_narrative(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        service.edit(
            hid,
            int(body["expected_version"]),
            body["narrative"],
            edited_by=claims["display_name"],
            edit_reason=body.get("edit_reason", ""),
        )
        return JSONResponse(_find_handoff(hid))
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        status = 401 if "token" in str(exc).lower() else 409
        return JSONResponse({"error": str(exc)}, status_code=status)


async def acknowledge_items(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        service.acknowledge(hid, int(body["expected_version"]), claims["display_name"], body["items"])
        return JSONResponse(_find_handoff(hid))
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 400)


async def escalate_item(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        esc = service.record_escalation(
            hid,
            int(body["expected_version"]),
            claims["display_name"],
            body["item_id"],
            body["notified_provider"],
            body["notification_method"],
            bool(body["read_back_confirmed"]),
            body.get("notes", ""),
        )
        return JSONResponse(esc)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 400)


async def signoff_outgoing(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        state = service.signoff_outgoing(
            hid,
            int(body["expected_version"]),
            claims["display_name"],
            bool(body.get("overall_reviewed", True)),
            verify_freshness=bool(body.get("verify_freshness", True)),
            require_escalations=bool(body.get("require_escalations", False)),
        )
        return JSONResponse(state)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        if "changed" in str(exc).lower():
            inc("shiftcare_stale_snapshot_conflicts_total")
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 409)


async def clarify_handoff(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        state = service.request_clarification(
            hid, int(body["expected_version"]), claims["display_name"], body["question"]
        )
        return JSONResponse(state)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 409)


async def accept_handoff(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN"})
        hid = request.path_params["handoff_id"]
        body = await request.json()
        state = service.accept_incoming(
            hid,
            int(body["expected_version"]),
            claims["display_name"],
            verify_freshness=bool(body.get("verify_freshness", True)),
            charge_override="Charge_RN" in claims.get("roles", []) and bool(body.get("charge_override")),
            override_reason=body.get("override_reason", ""),
        )
        inc("shiftcare_handoff_accept_total")
        return JSONResponse(state)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401 if "token" in str(exc).lower() else 409)


async def export_handoff(request: Request) -> Response:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN", "Provider_MD_NP"})
        hid = request.path_params["handoff_id"]
        fmt = request.query_params.get("format", "txt").lower()
        state = _find_handoff(hid)
        if not state:
            return JSONResponse({"error": "Handoff not found"}, status_code=404)
        text = state["handoff"]["narrative"] if state.get("handoff") else state["draft"]
        service.log_access(
            state["patient_id"], state["encounter_id"], hid, state["version"],
            state["snapshot_id"], f"exported_{fmt}", claims["display_name"],
        )
        if fmt == "pdf":
            return Response(pdf_bytes(text), media_type="application/pdf")
        if fmt == "fhir":
            doc = state.get("handoff") or {
                "handoff_id": hid,
                "version": state["version"],
                "patient_id": state["patient_id"],
                "encounter_id": state["encounter_id"],
                "snapshot_id": state["snapshot_id"],
                "status": "draft",
                "narrative": text,
                "critical_items": state["critical_items"],
                "pending_items": [],
            }
            return JSONResponse(to_fhir_composition(doc))
        return PlainTextResponse(text)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)


async def rag_query(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"RN", "Charge_RN", "Provider_MD_NP"})
        body = await request.json()
        state = _find_handoff(body["handoff_id"])
        if not state:
            return JSONResponse({"error": "Handoff not found"}, status_code=404)
        chunks = retrieve_relevant_chunks(state["snapshot"]["notes"], body["query"], top_k=int(body.get("top_k", 5)))
        return JSONResponse({"chunks": chunks})
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)


async def get_audit(request: Request) -> JSONResponse:
    try:
        claims = _authenticate(request)
        require_role(claims, {"Compliance_Auditor", "Charge_RN", "RN"})
        return JSONResponse({"events": service.audit()})
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=401)


routes = [
    Route("/health/live", health_live, methods=["GET"]),
    Route("/health/ready", health_ready, methods=["GET"]),
    Route("/metrics", metrics, methods=["GET"]),
    Route("/api/v1/auth/login", login_nurse, methods=["POST"]),
    Route("/api/v1/auth/profiles", list_nurse_profiles, methods=["GET"]),
    Route("/smart/launch", smart_launch, methods=["GET"]),
    Route("/smart/callback", smart_callback, methods=["GET"]),
    Route("/api/v1/census", get_census, methods=["GET"]),
    Route("/api/v1/handoffs", create_handoff, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}", get_handoff, methods=["GET"]),
    Route("/api/v1/handoffs/{handoff_id}/narrative", edit_narrative, methods=["PATCH"]),
    Route("/api/v1/handoffs/{handoff_id}/acknowledgments", acknowledge_items, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}/escalations", escalate_item, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}/signoff", signoff_outgoing, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}/clarify", clarify_handoff, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}/accept", accept_handoff, methods=["POST"]),
    Route("/api/v1/handoffs/{handoff_id}/export", export_handoff, methods=["GET"]),
    Route("/api/v1/rag/query", rag_query, methods=["POST"]),
    Route("/api/v1/audit", get_audit, methods=["GET"]),
]

if FRONTEND_DIR.is_dir():
    routes.append(Mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend"))

app = Starlette(routes=routes)
