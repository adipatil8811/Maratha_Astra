import json
import os
import re
import uuid
from urllib.parse import urlparse
from werkzeug.utils import secure_filename

from security import sanitize_external_url, validate_uploaded_image, validate_uploaded_model

SKETCHFAB_UID_RE = re.compile(r"([a-f0-9]{32})", re.IGNORECASE)
_SKETCHFAB_HOSTS = {"sketchfab.com", "www.sketchfab.com"}


def slugify(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9\s-]", "", (value or "").strip().lower())
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    return text or f"artifact-{uuid.uuid4().hex[:6]}"


def normalize_sketchfab_url(raw_value: str) -> str:
    """
    Accept a Sketchfab embed URL, standard Sketchfab model page URL,
    raw 32-char model UID, or full <iframe> snippet and return an
    official HTTPS Sketchfab embed URL.
    """
    value = (raw_value or "").strip()
    if not value:
        return ""

    # Extract src if an iframe HTML snippet was pasted
    src_match = re.search(r'src=["\']([^"\']+)["\']', value, re.IGNORECASE)
    if src_match:
        value = src_match.group(1).strip()

    # Raw 32-character hex UID
    if re.fullmatch(r"[a-f0-9]{32}", value, re.IGNORECASE):
        return f"https://sketchfab.com/models/{value.lower()}/embed"

    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in {"http", "https"} or host not in _SKETCHFAB_HOSTS:
        return ""

    uid_match = SKETCHFAB_UID_RE.search(parsed.path)
    if uid_match:
        uid = uid_match.group(1).lower()
        return f"https://sketchfab.com/models/{uid}/embed"

    clean_path = parsed.path.rstrip("/")
    if not clean_path:
        return ""
    if not clean_path.endswith("/embed"):
        clean_path = f"{clean_path}/embed"
    return f"https://sketchfab.com{clean_path}"


def is_allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def save_uploaded_file(file_storage, target_dir: str, relative_prefix: str, allowed_extensions: set[str]) -> str:
    """Validate content/extension, save an uploaded FileStorage safely, and return its static-relative path."""
    if not file_storage or not file_storage.filename:
        return ""
    original = secure_filename(file_storage.filename)
    if not original or not is_allowed_file(original, allowed_extensions):
        raise ValueError(f"Unsupported file format. Allowed: {', '.join(sorted(allowed_extensions))}")

    ext = original.rsplit(".", 1)[1].lower()
    if ext in {"png", "jpg", "jpeg", "webp"}:
        validate_uploaded_image(file_storage, ext)
    elif ext in {"glb", "gltf"}:
        validate_uploaded_model(file_storage, ext)

    target_root = os.path.abspath(target_dir)
    os.makedirs(target_root, exist_ok=True)
    unique_name = f"{uuid.uuid4().hex[:8]}_{original}"
    full_path = os.path.abspath(os.path.join(target_root, unique_name))
    if os.path.commonpath([target_root, full_path]) != target_root:
        raise ValueError("Invalid upload target path.")

    file_storage.stream.seek(0)
    file_storage.save(full_path)
    return f"{relative_prefix}/{unique_name}".replace("\\", "/")


def parse_references_input(raw_text: str) -> str:
    """Parse newline-delimited 'Title | Citation | URL' or JSON list into canonical JSON string."""
    text = (raw_text or "").strip()
    if not text:
        return "[]"

    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                cleaned = []
                for entry in parsed:
                    if not isinstance(entry, dict):
                        continue
                    cleaned.append({
                        "title": str(entry.get("title") or "").strip(),
                        "citation": str(entry.get("citation") or "").strip(),
                        "url": sanitize_external_url(str(entry.get("url") or "")),
                    })
                return json.dumps(cleaned, ensure_ascii=False)
        except ValueError:
            pass

    items = []
    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        parts = [p.strip() for p in clean.split("|")]
        if len(parts) == 1:
            items.append({"title": parts[0], "citation": "", "url": ""})
        elif len(parts) == 2:
            if parts[1].startswith(("http://", "https://")):
                items.append({"title": parts[0], "citation": "", "url": sanitize_external_url(parts[1])})
            else:
                items.append({"title": parts[0], "citation": parts[1], "url": ""})
        else:
            items.append({
                "title": parts[0],
                "citation": parts[1],
                "url": sanitize_external_url(parts[2]),
            })
    return json.dumps(items, ensure_ascii=False)


def parse_timeline_input(raw_text: str) -> str:
    """Parse newline-delimited 'Year/Date | Event | Note' or JSON list into JSON string."""
    text = (raw_text or "").strip()
    if not text:
        return "[]"

    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                cleaned = []
                for entry in parsed:
                    if not isinstance(entry, dict):
                        continue
                    cleaned.append({
                        "date": str(entry.get("date") or "").strip(),
                        "event": str(entry.get("event") or "").strip(),
                        "note": str(entry.get("note") or "").strip(),
                    })
                return json.dumps(cleaned, ensure_ascii=False)
        except ValueError:
            pass

    items = []
    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        parts = [p.strip() for p in clean.split("|")]
        if len(parts) == 1:
            items.append({"date": "", "event": parts[0], "note": ""})
        elif len(parts) == 2:
            items.append({"date": parts[0], "event": parts[1], "note": ""})
        else:
            items.append({"date": parts[0], "event": parts[1], "note": parts[2]})
    return json.dumps(items, ensure_ascii=False)


def format_timeline_text(items: list[dict]) -> str:
    lines = []
    for entry in items or []:
        parts = [
            p
            for p in (
                (entry.get("date") or "").strip(),
                (entry.get("event") or "").strip(),
                (entry.get("note") or "").strip(),
            )
            if p
        ]
        if parts:
            lines.append(" | ".join(parts))
    return "\n".join(lines)
