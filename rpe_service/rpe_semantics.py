"""Project untrusted visual candidate data onto the recovered Seed-Loom contract."""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from jsonschema import Draft202012Validator


SCHEMA_SHA256 = "4216d85c75fccbaf0e96905a75f5e8eac0c3a1bf5d74f8327422447e9895cca9"
SCHEMA_PATH = Path(__file__).with_name("contracts") / "image-semantics.schema.json"
HEX_COLOR = re.compile(r"#[a-fA-F0-9]{6}")
SHA = re.compile(r"[a-f0-9]{64}")
UNAVAILABLE = object()


@lru_cache(maxsize=1)
def _validator():
    source = SCHEMA_PATH.read_bytes()
    if hashlib.sha256(source).hexdigest() != SCHEMA_SHA256:
        raise RuntimeError("Recovered Image Semantics schema integrity check failed")
    schema = json.loads(source)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _line(value, limit=320):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _project(value, schema):
    """Keep only recognized, valid, bounded data; do not coerce or guess types."""
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return UNAVAILABLE
        kept = {}
        for key, rule in schema.get("properties", {}).items():
            if key not in value:
                continue
            projected = _project(value[key], rule)
            if projected is not UNAVAILABLE:
                kept[key] = projected
        return kept
    if kind == "array":
        if not isinstance(value, list):
            return UNAVAILABLE
        filtered = [_project(item, schema["items"]) for item in value[:24]]
        return [item for item in filtered if item is not UNAVAILABLE]
    if kind == "string":
        value = _line(value, schema.get("maxLength", 320))
        if not value or (schema.get("enum") and value not in schema["enum"]):
            return UNAVAILABLE
    elif kind in ("number", "integer"):
        if kind == "integer":
            valid = type(value) is int
        else:
            valid = type(value) in (int, float) and (type(value) is int or math.isfinite(value))
        if not valid or not schema.get("minimum", -1e20) <= value <= schema.get("maximum", 1e20):
            return UNAVAILABLE
    else:
        return UNAVAILABLE
    return value


def _palette(measurements):
    palette = measurements.get("palette", measurements.get("dominant_colors", []))
    if not isinstance(palette, list):
        return []
    colors = []
    for candidate in palette[:12]:
        if isinstance(candidate, dict):
            candidate = candidate.get("hex")
        if isinstance(candidate, str) and HEX_COLOR.fullmatch(candidate):
            color = candidate.upper()
            if color not in colors:
                colors.append(color)
    return colors[:8]


def _fragments(value):
    if isinstance(value, list):
        return [_line(item) for item in value[:12] if _line(item)]
    return [_line(value)] if _line(value) else []


def _candidate_observation_text(value):
    if isinstance(value, dict):
        value = value.get("visual_observations", value.get("observations", []))
    if not isinstance(value, list):
        return _fragments(value)
    values = [
        item.get("observation", item.get("text")) if isinstance(item, dict) else item
        for item in value[:12]
    ]
    return _fragments(values)


def build_semantic(job_id: str, result: dict, source_sha256: str) -> tuple[dict, str]:
    """Return a schema-valid candidate IR and prompt. No measured/physical claim is promoted."""
    if not isinstance(result, dict):
        raise TypeError("result must be an object")
    if not isinstance(source_sha256, str) or not SHA.fullmatch(source_sha256):
        raise ValueError("source_sha256 must be a lowercase SHA-256 digest")
    if not isinstance(job_id, str) or not job_id.strip():
        raise ValueError("job_id must be a nonempty string")

    validator = _validator()
    props = validator.schema["properties"]
    observations = result.get("observations")
    observation_fields = _mapping(observations)
    measurement = _mapping(result.get("measurements"))
    layers_input = _mapping(result.get("semantic_layers", observation_fields.get("semantic_layers")))
    tokens = result.get("tokens")
    roles_input = _mapping(result.get("semantic_roles", observation_fields.get("semantic_roles")))
    if not roles_input:
        roles_input = _mapping(tokens)

    layers_schema = props["semantic_layers"]
    layers = {key: {} for key in layers_schema["required"]}
    # Only visual descriptors may enter the visual candidate IR. Camera metadata,
    # fabrication numbers, narrative authentication and release are not inferred.
    for key in ("subject", "environment", "scene_lighting", "material_grammar",
                "style_aesthetic", "mood_atmosphere", "composition", "visual_mode", "morphism_class"):
        if key not in layers_input:
            continue
        value = _project(layers_input[key], layers_schema["properties"][key])
        if value is UNAVAILABLE:
            continue
        if key == "material_grammar":
            value.pop("fabrication_context", None)
        if key == "style_aesthetic":
            value.pop("geographic_origin", None)
            value.pop("era_period", None)
        layers[key] = value

    roles = _project(roles_input, props["semantic_roles"])
    for key in list(roles):
        roles[key] = [record for record in roles[key] if record.get("role")]
    surface = layers["material_grammar"].get("surface")
    if surface in ("oxidized", "patinated"):
        material_roles = roles.get("material_roles", [])
        roles["material_roles"] = [item for item in material_roles if item["role"] not in ("leather_grain", "patina")]
        roles["material_roles"].append({"role": "patina", "surface_identity": surface, "filter_family": "feTurbulence"})

    description = _line(result.get("description"), 1500)
    dimensions = _mapping(measurement.get("dimensions"))
    width = measurement.get("width", dimensions.get("width"))
    height = measurement.get("height", dimensions.get("height"))
    color_list = _palette(measurement)

    pieces = []
    subject = layers["subject"].get("dominant_noun_phrase")
    if description:
        pieces.append(f"Visual description (reference appearance): {description}")
    elif subject:
        pieces.append(f"Subject: {subject}")
    for key, label in (("composition", "Composition"), ("scene_lighting", "Light and shadow"),
                       ("material_grammar", "Apparent surface and texture"), ("style_aesthetic", "Style"),
                       ("mood_atmosphere", "Atmosphere"), ("environment", "Setting")):
        values = []
        for value in layers[key].values():
            if isinstance(value, list):
                values += value
            elif isinstance(value, str):
                values.append(value)
        if values:
            pieces.append(label + ": " + "; ".join(values)[:400])
    if type(width) is int and type(height) is int and 0 < width <= 100000 and 0 < height <= 100000:
        pieces.append(f"Preserve reference proportions ({width} × {height} px source).")
    if color_list:
        pieces.append("Measured reference palette (sRGB): " + ", ".join(color_list))
    notes = _candidate_observation_text(observations)
    if notes:
        pieces.append("Visible details: " + "; ".join(notes)[:900])
    token_text = _fragments(tokens)
    if token_text:
        pieces.append("Semantic descriptors: " + "; ".join(token_text)[:600])
    prompt = "\n".join(pieces)

    slug = re.sub(r"[^a-z0-9]+", "-", job_id.lower()).strip("-")[:64].rstrip("-")
    if not slug:
        slug = source_sha256[:16]
    ir = {
        "image_id": f"rpe-{slug}",
        "provenance": {
            "source_pipeline": "reverse_prompt_engineer",
            "generation_method": "reverse_prompt",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            # Contract requires an author string, not cryptographic proof.
            "author_signature": "melodyfire-rpe-adapter (unsigned)",
        },
        "semantic_layers": layers,
        "semantic_roles": roles,
        "prompt_grammar": {"positive_prompt": prompt},
        "validation_receipts": [],
    }
    validator.validate(ir)
    return ir, prompt
