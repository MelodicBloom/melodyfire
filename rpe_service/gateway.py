"""Owner-only stateless Melodyfire image tools; no persisted uploads."""
import asyncio
import base64
import binascii
import datetime
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import os
import re
import urllib.request
import urllib.error
import uuid
from . import rpe_provider as upstream, rpe_completion
from .rpe_semantics import build_semantic, SCHEMA_SHA256
from .rpe_vision import analyze_image, compare_images

LIMIT = 4_000_000  # smaller than the platform request/response ceiling
ACTIONS = {"analyze", "compare", "complete", "interpret", "generate", "health"}
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PROJECT = re.compile(r"https://[a-z0-9]{10,40}\.supabase\.co")
BEARER = re.compile(r"Bearer ([a-zA-Z0-9._~-]{32,8192})")
STAGES = {"measurement":"measured", "observation":"derived_from_pixels", "interpretation":"hypothesis", "inference":"uncertain", "token_extraction":"derived_roles", "schema_validation":"passed"}


class RouteError(Exception):
    def __init__(self, status, detail):
        self.status, self.detail = status, detail


def settings(key):
    return os.getenv(key, "").strip()


def check_owner(authorization):
    project = settings("RPE_SUPABASE_URL").rstrip("/")
    anon = settings("RPE_SUPABASE_ANON_KEY")
    allowed = set(settings("RPE_OWNER_IDS").lower().split(","))
    if not PROJECT.fullmatch(project) or not anon or not allowed or not all(UUID.fullmatch(i.strip()) for i in allowed):
        raise RouteError(503, "Private workbench access is not configured.")
    if not isinstance(authorization, str) or not BEARER.fullmatch(authorization):
        raise RouteError(401, "Sign in to use the private workbench.")
    request = urllib.request.Request(project+"/auth/v1/user", headers={"Authorization":authorization, "apikey":anon, "Accept":"application/json"})
    try:
        with urllib.request.build_opener(upstream.NoRedirect).open(request, timeout=5) as r:
            user = json.loads(r.read(16001))
    except urllib.error.HTTPError as e:
        if e.code in (400,401,403):
            raise RouteError(401, "Sign in again before continuing.") from None
        raise RouteError(503, "Identity verification is unavailable.") from None
    except (ValueError, OSError):
        raise RouteError(503, "Identity verification is unavailable.") from None
    uid = user.get("id", "") if type(user) is dict else None
    if type(uid) is not str or not UUID.fullmatch(uid) or uid not in {v.strip() for v in allowed}:
        raise RouteError(403, "This account is not allowed to use the private workbench.")


def parse_bytes(value):
    if type(value) is not str or not value or len(value)>LIMIT:
        raise RouteError(400, "Expected a bounded base64 image.")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise RouteError(400, "Invalid base64 image.") from None


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def analyze(data):
    result = analyze_image(data)
    png = result.pop("_png")
    ref = hashlib.sha256(data).hexdigest()
    ir, prompt = build_semantic(uuid.uuid4().hex, result, ref)
    result.update(source_sha256=ref, semantic_ir=ir, prompt=prompt,
        receipt_id=uuid.uuid4().hex,
        route={"name":"melodyfire-rpe","mode":"private_stateless","schema_sha256":SCHEMA_SHA256,"release_authority":False},
        events=[{"time":now(),"stage":key,"status":status} for key,status in STAGES.items()])
    return result, png


def dispatch(action, authorization, payload):
    check_owner(authorization)
    caps = upstream.status()
    if action == "health":
        return {"vision":{"configured":caps["vision"]},
                "generation":{"configured":caps["generation"]},
                "completion":{"configured":rpe_completion.configured()}}
    if type(payload) is not dict:
        raise RouteError(400, "Expected a JSON object.")
    if action in {"complete", "interpret", "generate"} and payload.get("consent") is not True:
        raise RouteError(400, "Confirm the provider request first.")
    source, png = analyze(parse_bytes(payload.get("image_base64")))
    if action == "analyze":
        return source
    if action == "compare":
        candidate, other = analyze(parse_bytes(payload.get("candidate_base64")))
        r = compare_images(png, other)
        return {**r, "scope":"decoded_pixel_comparison_not_print_certification", "source_sha256":source["source_sha256"],
                "candidate_sha256":candidate["source_sha256"],"receipt_id":uuid.uuid4().hex,"created_at":now()}
    if action == "complete":
        return {"completion":asyncio.run(rpe_completion.run(source)), "evidence_receipt_id":source["receipt_id"]}
    if action == "interpret":
        return {"model_analysis":upstream.vision(png, source["description"]), "evidence_receipt_id":source["receipt_id"]}
    if action == "generate":
        prompt = payload.get("prompt", source["prompt"])
        if type(prompt) is not str or not 1 <= len(prompt.strip()) <= 3200:
            raise RouteError(400, "Use a prompt between 1 and 3200 characters.")
        image, meta = upstream.edits(png, prompt)
        try:
            report, normalized = analyze(image)
        except ValueError:
            raise upstream.Upstream("Provider returned an invalid image.") from None
        if len(normalized) > 2_900_000:
            raise RouteError(502, "Provider returned an image too large for this preview gateway.")
        return {"candidate_base64":base64.b64encode(normalized).decode("ascii"),
                "mime_type":"image/png","analysis":report,"candidate_provenance":meta}
    raise RouteError(404, "Unknown workbench route.")


class Gateway(BaseHTTPRequestHandler):
    action = ""
    def log_message(self, *args):
        # Never echo request content or tokens to our logs.
        pass

    def respond(self, code, result):
        encoded = json.dumps(result, allow_nan=False).encode()
        if len(encoded)>LIMIT:
            code, encoded = 502, b'{"error":"Response exceeded the preview byte limit."}'
        self.send_response(code)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Cache-Control","private, no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Length",str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        if self.action != "health":
            return self.respond(405, {"error":"Use POST."})
        return self.process()

    def do_POST(self):
        if self.action not in ACTIONS or self.action == "health":
            return self.respond(405, {"error":"Use GET for health."})
        return self.process()

    def process(self):
        try:
            payload = None
            if self.action!="health":
                if self.headers.get_content_type()!="application/json":
                    raise RouteError(415, "Send application/json.")
                if self.headers.get("Transfer-Encoding"):
                    raise RouteError(400, "Chunked requests are not supported.")
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= LIMIT:
                    raise RouteError(413, "Request is too large or missing a body.")
                payload = json.loads(self.rfile.read(size))
            self.respond(200, dispatch(self.action,self.headers.get("Authorization"),payload))
        except RouteError as exc:self.respond(exc.status,{"error":exc.detail})
        except upstream.Disabled:self.respond(503,{"error":"The requested model route is disabled or unconfigured."})
        except upstream.Upstream:self.respond(502,{"error":"Provider response unavailable or invalid."})
        except (ValueError,TypeError):self.respond(400,{"error":"Invalid JSON or image input."})
        except Exception:self.respond(500,{"error":"Workbench request failed; no result promoted."})
