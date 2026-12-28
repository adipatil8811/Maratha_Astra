"""Security utilities for MARATHA ASTRA.

Provides thread-safe in-memory rate limiting, safe redirect/URL validation,
SQL LIKE wildcard escaping, and binary/image upload verification.

Note: InMemoryRateLimiter is scoped to a single worker process. For multi-worker
or horizontally scaled production deployments, enforce equivalent limits at the
reverse proxy (e.g. Nginx/Cloudflare) or via a shared Redis backend.
"""

from collections import deque
import json
import struct
import threading
import time
from urllib.parse import urlsplit
from PIL import Image, UnidentifiedImageError

# Prevent decompression bomb attacks during Pillow verification.
Image.MAX_IMAGE_PIXELS = 40_000_000

_PIL_FORMAT_TO_EXTS = {
    "PNG": {"png"},
    "JPEG": {"jpg", "jpeg"},
    "WEBP": {"webp"},
}

GLB_MAGIC = 0x46546C67  # ASCII "glTF" little-endian
MAX_GLTF_JSON_BYTES = 16 * 1024 * 1024  # Guard against huge JSON parsing DoS


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter with bounded key storage."""

    def __init__(self, max_keys: int = 4096) -> None:
        self._max_keys = max_keys
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Record an event and return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            self._prune_if_needed(now, cutoff)
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(bucket[0] + window_seconds - now) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def is_blocked(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Check whether key has already exceeded limit without recording a hit."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return False, 0
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                self._buckets.pop(key, None)
                return False, 0
            if len(bucket) >= limit:
                retry_after = max(1, int(bucket[0] + window_seconds - now) + 1)
                return True, retry_after
            return False, 0

    def record(self, key: str, window_seconds: int) -> None:
        """Record a hit (e.g., failed login attempt) under key."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            self._prune_if_needed(now, cutoff)
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            bucket.append(now)

    def clear(self, key: str) -> None:
        """Clear recorded events for key (e.g., after successful login)."""
        with self._lock:
            self._buckets.pop(key, None)

    def reset_all(self) -> None:
        """Clear all buckets (useful in test isolation)."""
        with self._lock:
            self._buckets.clear()

    def _prune_if_needed(self, now: float, cutoff: float) -> None:
        if len(self._buckets) < self._max_keys:
            return
        stale_keys = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for k in stale_keys:
            self._buckets.pop(k, None)
        if len(self._buckets) >= self._max_keys:
            # Drop oldest-updated buckets to bound memory usage.
            oldest = sorted(
                self._buckets.items(),
                key=lambda kv: kv[1][-1] if kv[1] else now,
            )[: max(1, self._max_keys // 4)]
            for k, _ in oldest:
                self._buckets.pop(k, None)


def is_safe_redirect_target(target: str | None) -> bool:
    """Allow only same-origin relative path redirects (prevents open redirects)."""
    if not target:
        return False
    candidate = target.strip()
    if not candidate or any(ch in candidate for ch in ("\r", "\n", "\\", "\x00")):
        return False
    if not candidate.startswith("/") or candidate.startswith("//"):
        return False
    parsed = urlsplit(candidate)
    return not parsed.scheme and not parsed.netloc


def sanitize_external_url(raw_url: str | None) -> str:
    """Allow only well-formed http/https URLs; return empty string otherwise."""
    if not raw_url:
        return ""
    candidate = raw_url.strip()
    if not candidate or any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        return ""
    parsed = urlsplit(candidate)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return ""
    return candidate


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters so user input is treated literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def is_valid_png_bytes(data: bytes) -> bool:
    """Verify minimum PNG file signature."""
    return len(data) >= 8 and data.startswith(b"\x89PNG\r\n\x1a\n")


def validate_uploaded_image(file_storage, extension: str) -> None:
    """Verify uploaded image bytes using Pillow and ensure format matches extension."""
    stream = file_storage.stream
    pos = stream.tell()
    try:
        stream.seek(0)
        with Image.open(stream) as img:
            fmt = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Uploaded file is not a valid image or exceeds safe pixel dimensions.") from exc
    finally:
        stream.seek(pos)

    allowed_exts = _PIL_FORMAT_TO_EXTS.get(fmt)
    if not allowed_exts or extension.lower() not in allowed_exts:
        raise ValueError(f"Uploaded image content ({fmt or 'unknown'}) does not match its '.{extension}' extension.")


def validate_uploaded_model(file_storage, extension: str) -> None:
    """Validate binary GLB header or GLTF JSON structure."""
    ext = extension.lower()
    stream = file_storage.stream
    pos = stream.tell()
    try:
        stream.seek(0)
        data = stream.read()
    finally:
        stream.seek(pos)

    if ext == "glb":
        if len(data) < 12:
            raise ValueError("Invalid GLB file: header is truncated.")
        magic, version, declared_length = struct.unpack_from("<III", data, 0)
        if magic != GLB_MAGIC or version not in {1, 2}:
            raise ValueError("Invalid GLB file: unrecognized glTF binary header or version.")
        if declared_length != len(data):
            raise ValueError("Invalid GLB file: declared length does not match file size.")
    elif ext == "gltf":
        if not data or len(data) > MAX_GLTF_JSON_BYTES:
            raise ValueError("Invalid GLTF file: empty or exceeds JSON size limit.")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Invalid GLTF file: must be valid UTF-8 JSON.") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("asset"), dict):
            raise ValueError("Invalid GLTF file: missing required 'asset' metadata object.")
