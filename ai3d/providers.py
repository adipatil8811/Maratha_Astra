"""Verified REST API adapters for Image-to-3D reconstruction providers.

Supported providers (configured strictly via server-side environment variables):
1. Tripo AI API v3  (https://openapi.tripo3d.ai/v3)
   - Upload:    POST /files (multipart form-data `file`) -> data.file_token
   - Single:    POST /generation/image-to-model -> data.task_id
   - Multiview: POST /generation/multiview-to-model -> data.task_id
   - Status:    GET  /tasks/{task_id} -> data.status, data.progress, data.output.model_url
2. Meshy AI API v2  (https://api.meshy.ai/openapi/v2)
   - Single:    POST /image-to-3d (base64 data URI) -> id
   - Multiview: POST /multi-image-to-3d (list of base64 data URIs) -> id
   - Status:    GET  /tasks/{task_id} -> status, progress, output.model_urls.glb, task_error

All remote downloads enforce HTTPS, domain allowlists, DNS/IP SSRF blocking,
redirect validation, and streaming size caps.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import ipaddress
import json
import mimetypes
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid


class AI3DError(RuntimeError):
    """Raised when an AI Image-to-3D provider request or validation fails."""


@dataclass
class ProviderTaskResult:
    external_task_id: str
    status: str  # pending | processing | completed | failed
    progress: int = 0
    model_url: str = ""
    model_format: str = "glb"
    error_message: str = ""
    retry_after_seconds: float | None = None


def _guess_mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def _host_allowed(hostname: str, allowed_suffixes: set[str]) -> bool:
    host = (hostname or "").lower().rstrip(".")
    if not host:
        return False
    for suffix in allowed_suffixes:
        s = suffix.lower().lstrip(".")
        if host == s or host.endswith("." + s):
            return True
    return False


def _ensure_public_ip(hostname: str) -> None:
    """Reject hostnames resolving to loopback, private, link-local, or reserved IPs."""
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise AI3DError(f"Could not resolve download host '{hostname}'.") from exc

    if not infos:
        raise AI3DError(f"No DNS records found for download host '{hostname}'.")

    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise AI3DError(f"Blocked unsafe redirect or download address for host '{hostname}'.")


def validate_remote_model_url(url: str, allowed_suffixes: set[str]) -> str:
    """Validate that a remote model download URL is HTTPS, allowlisted, and non-internal."""
    parsed = urllib.parse.urlsplit((url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise AI3DError("Model download URL must use HTTPS with a valid hostname.")
    if not _host_allowed(parsed.hostname, allowed_suffixes):
        raise AI3DError(f"Model download host '{parsed.hostname}' is not in the trusted provider allowlist.")
    _ensure_public_ip(parsed.hostname)
    return url.strip()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_suffixes: set[str]) -> None:
        super().__init__()
        self._allowed = allowed_suffixes

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        validate_remote_model_url(resolved, self._allowed)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def download_model_stream(
    url: str,
    dest_path: str,
    allowed_suffixes: set[str],
    max_bytes: int,
    timeout: int = 90,
) -> int:
    """Safely download a remote GLB/GLTF model into dest_path with SSRF & size checks."""
    safe_url = validate_remote_model_url(url, allowed_suffixes)
    opener = urllib.request.build_opener(_SafeRedirectHandler(allowed_suffixes))
    req = urllib.request.Request(
        safe_url,
        headers={"User-Agent": "MARATHA-ASTRA-Museum-AI3D/1.0"},
        method="GET",
    )

    tmp_path = f"{dest_path}.part"
    total = 0
    try:
        with opener.open(req, timeout=timeout) as resp:
            content_length = resp.headers.get("Content-Length") if resp.headers else None
            if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                raise AI3DError("Generated 3D model exceeds the maximum allowed file size.")
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(tmp_path, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise AI3DError("Generated 3D model stream exceeded the maximum allowed file size.")
                    out.write(chunk)
        if total == 0:
            raise AI3DError("Provider returned an empty 3D model file.")
        os.replace(tmp_path, dest_path)
        return total
    except AI3DError:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise AI3DError(f"Failed to download generated 3D model: {exc}") from exc


def _http_json_request(
    url: str,
    method: str,
    headers: dict[str, str],
    body_bytes: bytes | None = None,
    timeout: int = 60,
) -> tuple[dict, dict[str, str]]:
    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            resp_headers = {k.lower(): v for k, v in (resp.headers.items() if resp.headers else [])}
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
        except OSError:
            pass
        detail = _extract_error_text(err_body) or exc.reason
        if exc.code == 401:
            raise AI3DError("Provider authentication failed (HTTP 401). Verify your server API key.") from exc
        if exc.code == 402:
            raise AI3DError("Insufficient provider API credits (HTTP 402). Top up your provider account.") from exc
        if exc.code == 429:
            raise AI3DError("Provider rate limit reached (HTTP 429). Retry shortly.") from exc
        raise AI3DError(f"Provider returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AI3DError(f"Network error contacting AI 3D provider: {exc}") from exc

    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError as exc:
        raise AI3DError("Provider returned non-JSON response payload.") from exc
    if not isinstance(parsed, dict):
        raise AI3DError("Provider returned unexpected JSON structure.")
    return parsed, resp_headers


def _extract_error_text(raw_body: str) -> str:
    if not raw_body:
        return ""
    try:
        obj = json.loads(raw_body)
        if isinstance(obj, dict):
            for key in ("message", "error", "detail"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()[:260]
                if isinstance(val, dict) and isinstance(val.get("message"), str):
                    return val["message"].strip()[:260]
    except ValueError:
        pass
    return raw_body.strip()[:200]


def _encode_multipart_file(field_name: str, file_path: str) -> tuple[bytes, str]:
    boundary = f"----MarathaAstra{uuid.uuid4().hex}"
    filename = os.path.basename(file_path)
    mime = _guess_mime(file_path)
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()

    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _file_to_data_uri(file_path: str) -> str:
    mime = _guess_mime(file_path)
    with open(file_path, "rb") as fh:
        encoded = base64.b64encode(fh.read()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


class BaseImageTo3DProvider:
    name: str = ""
    label: str = ""

    def __init__(self, api_key: str, base_url: str, model_version: str, http_timeout: int = 60) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "").rstrip("/")
        self.model_version = (model_version or "").strip()
        self.http_timeout = http_timeout

    def _auth_headers(self, content_type: str = "application/json") -> dict[str, str]:
        if not self.api_key:
            raise AI3DError(f"{self.label} API key is not configured on the server.")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "MARATHA-ASTRA-Museum-AI3D/1.0",
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def submit_job(
        self,
        images: list[dict],
        input_mode: str = "single",
        geometry_quality: str = "standard",
        enable_pbr: bool = True,
    ) -> str:
        raise NotImplementedError

    def poll_job(self, external_task_id: str) -> ProviderTaskResult:
        raise NotImplementedError


class TripoV3Provider(BaseImageTo3DProvider):
    """Tripo AI API v3 adapter (https://openapi.tripo3d.ai/v3)."""

    name = "tripo"
    label = "Tripo AI (API v3)"

    def _upload_file(self, abs_path: str) -> str:
        body, content_type = _encode_multipart_file("file", abs_path)
        payload, _ = _http_json_request(
            f"{self.base_url}/files",
            method="POST",
            headers=self._auth_headers(content_type),
            body_bytes=body,
            timeout=self.http_timeout,
        )
        if payload.get("code", 0) != 0:
            raise AI3DError(f"Tripo file upload failed: {payload.get('message') or 'unknown error'}")
        data = payload.get("data") or {}
        token = (data.get("file_token") or data.get("image_token") or "").strip()
        if not token:
            raise AI3DError("Tripo file upload response did not include a file_token.")
        return token

    def submit_job(
        self,
        images: list[dict],
        input_mode: str = "single",
        geometry_quality: str = "standard",
        enable_pbr: bool = True,
    ) -> str:
        if not images:
            raise AI3DError("At least one artifact photograph is required.")

        quality = "detailed" if geometry_quality == "detailed" else "standard"
        if input_mode == "multiview" and len(images) >= 2:
            view_entries = []
            # Map uploaded angle tags into Tripo v3 view-key map (front, left, back, right)
            allowed_views = {"front", "left", "back", "right"}
            used_views: set[str] = set()
            fallback_order = ["front", "left", "back", "right"]

            for img in images[:4]:
                angle = (img.get("angle") or "").lower()
                if angle == "side":
                    angle = "left" if "left" not in used_views else "right"
                if angle not in allowed_views or angle in used_views:
                    angle = next((v for v in fallback_order if v not in used_views), "")
                if not angle:
                    continue
                token = self._upload_file(img["abs_path"])
                view_entries.append({angle: token})
                used_views.add(angle)

            if len(view_entries) < 2:
                raise AI3DError("Multi-view generation requires at least 2 distinct image angles.")

            endpoint = f"{self.base_url}/generation/multiview-to-model"
            req_body = {
                "model": self.model_version,
                "inputs": view_entries,
                "texture": True,
                "pbr": bool(enable_pbr),
            }
        else:
            token = self._upload_file(images[0]["abs_path"])
            endpoint = f"{self.base_url}/generation/image-to-model"
            req_body = {
                "model": self.model_version,
                "input": {
                    "type": "image",
                    "file_token": token,
                },
                "texture": True,
                "pbr": bool(enable_pbr),
                "geometry_quality": quality,
            }

        payload, _ = _http_json_request(
            endpoint,
            method="POST",
            headers=self._auth_headers("application/json"),
            body_bytes=json.dumps(req_body).encode("utf-8"),
            timeout=self.http_timeout,
        )
        if payload.get("code", 0) != 0:
            raise AI3DError(f"Tripo generation rejected: {payload.get('message') or 'unknown error'}")
        task_id = ((payload.get("data") or {}).get("task_id") or "").strip()
        if not task_id:
            raise AI3DError("Tripo generation response did not include a task_id.")
        return task_id

    def poll_job(self, external_task_id: str) -> ProviderTaskResult:
        payload, headers = _http_json_request(
            f"{self.base_url}/tasks/{urllib.parse.quote(external_task_id, safe='')}",
            method="GET",
            headers=self._auth_headers(""),
            timeout=self.http_timeout,
        )
        if payload.get("code", 0) != 0:
            raise AI3DError(f"Tripo status query failed: {payload.get('message') or 'unknown error'}")

        data = payload.get("data") or {}
        raw_status = (data.get("status") or "").lower()
        progress = int(data.get("progress") or 0)
        output = data.get("output") or {}

        status_map = {
            "queued": "pending",
            "pending": "pending",
            "running": "processing",
            "success": "completed",
            "failed": "failed",
            "cancelled": "failed",
            "banned": "failed",
            "expired": "failed",
        }
        mapped = status_map.get(raw_status, "processing")
        model_url = (output.get("model_url") or output.get("pbr_model") or output.get("model") or "").strip()
        error_msg = ""
        if mapped == "failed":
            error_msg = str(data.get("error_message") or data.get("message") or f"Task ended with status '{raw_status}'.").strip()

        retry_after = None
        if headers.get("retry-after"):
            try:
                retry_after = float(headers["retry-after"])
            except ValueError:
                retry_after = None

        return ProviderTaskResult(
            external_task_id=external_task_id,
            status=mapped,
            progress=max(0, min(100, progress)),
            model_url=model_url,
            model_format="glb",
            error_message=error_msg,
            retry_after_seconds=retry_after,
        )


class MeshyV2Provider(BaseImageTo3DProvider):
    """Meshy AI API v2 adapter (https://api.meshy.ai/openapi/v2)."""

    name = "meshy"
    label = "Meshy AI (API v2)"

    def submit_job(
        self,
        images: list[dict],
        input_mode: str = "single",
        geometry_quality: str = "standard",
        enable_pbr: bool = True,
    ) -> str:
        if not images:
            raise AI3DError("At least one artifact photograph is required.")

        resolution = "2k" if geometry_quality == "detailed" else "standard"
        if input_mode == "multiview" and len(images) >= 2:
            endpoint = f"{self.base_url}/multi-image-to-3d"
            req_body = {
                "image_urls": [_file_to_data_uri(img["abs_path"]) for img in images[:4]],
                "ai_model": self.model_version,
                "geometry_resolution": resolution,
                "should_texture": True,
                "enable_pbr": bool(enable_pbr),
                "target_formats": ["glb"],
            }
        else:
            endpoint = f"{self.base_url}/image-to-3d"
            req_body = {
                "image_url": _file_to_data_uri(images[0]["abs_path"]),
                "ai_model": self.model_version,
                "geometry_resolution": resolution,
                "should_texture": True,
                "enable_pbr": bool(enable_pbr),
                "target_formats": ["glb"],
            }

        payload, _ = _http_json_request(
            endpoint,
            method="POST",
            headers=self._auth_headers("application/json"),
            body_bytes=json.dumps(req_body).encode("utf-8"),
            timeout=self.http_timeout,
        )
        task_id = str(payload.get("id") or payload.get("result") or "").strip()
        if not task_id:
            raise AI3DError("Meshy generation response did not include a task id.")
        return task_id

    def poll_job(self, external_task_id: str) -> ProviderTaskResult:
        payload, headers = _http_json_request(
            f"{self.base_url}/tasks/{urllib.parse.quote(external_task_id, safe='')}",
            method="GET",
            headers=self._auth_headers(""),
            timeout=self.http_timeout,
        )
        raw_status = str(payload.get("status") or "").upper()
        progress = int(payload.get("progress") or 0)
        status_map = {
            "PENDING": "pending",
            "IN_PROGRESS": "processing",
            "SUCCEEDED": "completed",
            "FAILED": "failed",
            "CANCELED": "failed",
            "CANCELLED": "failed",
            "EXPIRED": "failed",
        }
        mapped = status_map.get(raw_status, "processing")

        output = payload.get("output") or {}
        model_urls = output.get("model_urls") or payload.get("model_urls") or {}
        model_url = str(model_urls.get("glb") or model_urls.get("gltf") or "").strip()
        model_format = "gltf" if (not model_urls.get("glb") and model_urls.get("gltf")) else "glb"

        error_msg = ""
        if mapped == "failed":
            task_err = payload.get("task_error") or {}
            if isinstance(task_err, dict):
                error_msg = str(task_err.get("message") or task_err.get("code") or "Generation failed.").strip()
            else:
                error_msg = str(task_err or f"Task ended with status '{raw_status}'.").strip()

        retry_after = None
        if headers.get("retry-after"):
            try:
                retry_after = float(headers["retry-after"])
            except ValueError:
                retry_after = None

        return ProviderTaskResult(
            external_task_id=external_task_id,
            status=mapped,
            progress=max(0, min(100, progress)),
            model_url=model_url,
            model_format=model_format,
            error_message=error_msg,
            retry_after_seconds=retry_after,
        )


def build_provider(provider_name: str, config) -> BaseImageTo3DProvider:
    name = (provider_name or config.get("AI_3D_PROVIDER") or "tripo").strip().lower()
    timeout = int(config.get("AI_3D_HTTP_TIMEOUT_SECONDS", 60))
    if name == "tripo":
        return TripoV3Provider(
            api_key=config.get("TRIPO_API_KEY", ""),
            base_url=config.get("TRIPO_API_BASE_URL", "https://openapi.tripo3d.ai/v3"),
            model_version=config.get("TRIPO_MODEL_VERSION", "v3.1-20260211"),
            http_timeout=timeout,
        )
    if name == "meshy":
        return MeshyV2Provider(
            api_key=config.get("MESHY_API_KEY", ""),
            base_url=config.get("MESHY_API_BASE_URL", "https://api.meshy.ai/openapi/v2"),
            model_version=config.get("MESHY_MODEL_VERSION", "meshy-7.5"),
            http_timeout=timeout,
        )
    raise AI3DError(f"Unsupported AI 3D provider '{provider_name}'. Choose 'tripo' or 'meshy'.")


def get_provider_statuses(config) -> list[dict]:
    """Return safe, credential-free provider configuration metadata for Admin Studio."""
    return [
        {
            "name": "tripo",
            "label": "Tripo AI (API v3)",
            "configured": bool((config.get("TRIPO_API_KEY") or "").strip()),
            "model_version": config.get("TRIPO_MODEL_VERSION", "v3.1-20260211"),
            "env_var": "TRIPO_API_KEY",
            "multiview_supported": True,
            "pricing_hint": "~$0.15–$0.30 / model (pay-as-you-go credits)",
        },
        {
            "name": "meshy",
            "label": "Meshy AI (API v2)",
            "configured": bool((config.get("MESHY_API_KEY") or "").strip()),
            "model_version": config.get("MESHY_MODEL_VERSION", "meshy-7.5"),
            "env_var": "MESHY_API_KEY",
            "multiview_supported": True,
            "pricing_hint": "~20–30 credits / model (Pro plan or higher)",
        },
    ]
