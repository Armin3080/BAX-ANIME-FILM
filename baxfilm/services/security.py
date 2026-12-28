"""Input validation, safe uploads, rate limiting and redirect safety."""
from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlparse

from flask import current_app, request, url_for

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")
_SRT_TIME_RE = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d{3})")

# Services that deliberately block third-party embedding or direct playback.
BLOCKED_HOST_SUFFIXES = (
    "youtube.com",
    "youtu.be",
    "netflix.com",
    "disneyplus.com",
    "primevideo.com",
    "hulu.com",
    "vimeo.com",
    "dailymotion.com",
    "twitch.tv",
    "tv.apple.com",
    "max.com",
    "hbomax.com",
    "aparat.com",
    "instagram.com",
    "facebook.com",
)

_RATE_BUCKETS: dict[str, deque] = defaultdict(deque)
_RATE_LOCK = threading.Lock()


def wants_json() -> bool:
    return request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With") == "fetch"


def is_valid_email(value: str) -> bool:
    return bool(value) and len(value) <= 120 and bool(EMAIL_RE.match(value))


def is_strong_password(value: str) -> bool:
    return len(value) >= 8 and bool(re.search(r"[A-Za-z]", value)) and bool(re.search(r"\d", value))


def is_valid_http_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and len(value) <= 500


def is_safe_next(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//")


def safe_back_url(default_endpoint: str = "main.index") -> str:
    """Return the referring page when it is on this host, otherwise the default page."""
    referrer = request.referrer
    if referrer and urlparse(referrer).netloc == request.host:
        return referrer
    return url_for(default_endpoint)


def rate_limited(bucket: str, limit: int, window_seconds: float, identity: str | None = None) -> bool:
    """Sliding-window limiter. Returns True when the caller has exceeded the limit."""
    who = identity or request.remote_addr or "anonymous"
    key = f"{bucket}:{who}"
    now = time.monotonic()
    with _RATE_LOCK:
        hits = _RATE_BUCKETS[key]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return True
        hits.append(now)
        return False


def validate_video_url(raw: str | None) -> str:
    """Validate a user-supplied direct video URL. Raises ValueError with a translation key."""
    url = (raw or "").strip()
    if not url:
        raise ValueError("err.url_required")
    if len(url) > 500:
        raise ValueError("err.url_too_long")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("err.url_invalid")
    host = parsed.hostname.lower()
    if any(host == blocked or host.endswith("." + blocked) for blocked in BLOCKED_HOST_SUFFIXES):
        raise ValueError("err.url_blocked_service")
    ext = os.path.splitext(parsed.path.lower())[1]
    if ext not in current_app.config["VIDEO_EXTENSIONS"]:
        raise ValueError("err.url_format")
    return url


def _upload_folder(kind: str) -> Path:
    folder = Path(current_app.config["UPLOAD_FOLDER"]) / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _head(fs, count: int = 32) -> bytes:
    stream = fs.stream
    pos = stream.tell()
    data = stream.read(count)
    stream.seek(pos)
    return data


def _size(fs) -> int:
    stream = fs.stream
    pos = stream.tell()
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(pos)
    return size


def _signature_ok(ext: str, head: bytes) -> bool:
    """Check magic bytes so a renamed file cannot pass as a video or image."""
    if ext in (".mp4", ".m4v"):
        return head[4:8] == b"ftyp"
    if ext == ".webm":
        return head[:4] == b"\x1a\x45\xdf\xa3"
    if ext in (".ogv", ".ogg"):
        return head[:4] == b"OggS"
    if ext == ".png":
        return head[:8] == b"\x89PNG\r\n\x1a\n"
    if ext in (".jpg", ".jpeg"):
        return head[:3] == b"\xff\xd8\xff"
    if ext == ".gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


def save_video_upload(fs) -> tuple[str, str]:
    """Store an uploaded video under a random name. Returns (stored_name, display_title)."""
    raw_name = os.path.basename(fs.filename or "")
    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in current_app.config["VIDEO_EXTENSIONS"]:
        raise ValueError("err.video_format")
    if _size(fs) == 0:
        raise ValueError("err.file_empty")
    if not _signature_ok(ext, _head(fs)):
        raise ValueError("err.file_signature")
    stored = f"{uuid.uuid4().hex}{ext}"
    fs.save(str(_upload_folder("videos") / stored))
    title = os.path.splitext(raw_name)[0][:200] or "Uploaded video"
    return stored, title


def _decode_subtitle_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("err.subtitle_invalid")


_ASS_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{1,3})")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_SBV_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{3}),(\d+):(\d{2}):(\d{2})\.(\d{3})")
_MICRODVD_RE = re.compile(r"^\{(\d+)\}\{(\d+)\}(.*)$")


def _ass_time_to_vtt(value: str) -> str:
    match = _ASS_TIME_RE.match((value or "").strip())
    if not match:
        return "00:00:00.000"
    h, m, s, cs = match.groups()
    # ASS centiseconds may be 1-3 digits
    ms = int(cs.ljust(3, "0")[:3])
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}.{ms:03d}"


def _clean_ass_text(text: str) -> str:
    text = (text or "").replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = _ASS_TAG_RE.sub("", text)
    return text.strip()


def ass_to_vtt(text: str) -> str:
    """Convert ASS/SSA dialogue lines into WebVTT cues."""
    cues = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line.lower().startswith("dialogue:"):
            continue
        body = line.split(":", 1)[1].strip()
        # layer, start, end, style, name, m1, m2, m3, effect, text
        parts = body.split(",", 9)
        if len(parts) < 10:
            continue
        start = _ass_time_to_vtt(parts[1])
        end = _ass_time_to_vtt(parts[2])
        payload = _clean_ass_text(parts[9])
        if not payload:
            continue
        cues.append(f"{start} --> {end}\n{payload}")
    if not cues:
        raise ValueError("err.subtitle_invalid")
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def sbv_to_vtt(text: str) -> str:
    """Convert YouTube SBV subtitles to WebVTT."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = re.split(r"\n\s*\n", normalized)
    cues = []
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        match = _SBV_TIME_RE.match(lines[0].strip())
        if not match:
            continue
        a = [int(x) for x in match.groups()]
        start = f"{a[0]:02d}:{a[1]:02d}:{a[2]:02d}.{a[3]:03d}"
        end = f"{a[4]:02d}:{a[5]:02d}:{a[6]:02d}.{a[7]:03d}"
        payload = "\n".join(lines[1:]).strip()
        if payload:
            cues.append(f"{start} --> {end}\n{payload}")
    if not cues:
        raise ValueError("err.subtitle_invalid")
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def microdvd_to_vtt(text: str, fps: float = 25.0) -> str:
    """Convert MicroDVD (.sub) frame-based cues to WebVTT (default 25fps)."""
    cues = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = _MICRODVD_RE.match(raw.strip())
        if not match:
            continue
        start_f, end_f, payload = match.groups()
        def frame_to_ts(frame: int) -> str:
            total = max(0.0, int(frame) / fps)
            h = int(total // 3600)
            m = int((total % 3600) // 60)
            s = total % 60
            return f"{h:02d}:{m:02d}:{s:06.3f}"
        text_body = payload.replace("|", "\n").strip()
        if not text_body:
            continue
        cues.append(f"{frame_to_ts(int(start_f))} --> {frame_to_ts(int(end_f))}\n{text_body}")
    if not cues:
        raise ValueError("err.subtitle_invalid")
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def srt_to_vtt(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    body = _SRT_TIME_RE.sub(r"\1.\2", normalized).strip()
    if "-->" not in body:
        raise ValueError("err.subtitle_invalid")
    if not body.lstrip().startswith("WEBVTT"):
        body = "WEBVTT\n\n" + body
    return body if body.endswith("\n") else body + "\n"


def subtitle_text_to_vtt(text: str, ext: str) -> str:
    """Normalise any supported subtitle format into WebVTT."""
    ext = (ext or "").lower()
    sample = (text or "").lstrip()
    if ext == ".vtt" or sample.startswith("WEBVTT"):
        body = text if sample.startswith("WEBVTT") else ("WEBVTT\n\n" + text)
        if "-->" not in body:
            raise ValueError("err.subtitle_invalid")
        return body if body.endswith("\n") else body + "\n"
    if ext in (".ass", ".ssa") or "[Script Info]" in sample or "Dialogue:" in sample:
        return ass_to_vtt(text)
    if ext == ".sbv":
        return sbv_to_vtt(text)
    if ext == ".sub" and re.search(r"^\{\d+\}\{\d+\}", sample, re.M):
        return microdvd_to_vtt(text)
    # Default / .srt / unknown-with-arrows
    return srt_to_vtt(text)


def save_subtitle_upload(fs) -> str:
    """Store subtitle upload as WebVTT. Accepts VTT, SRT, ASS, SSA, SBV, SUB."""
    import io

    raw_name = os.path.basename(getattr(fs, "filename", None) or "")
    ext = os.path.splitext(raw_name)[1].lower()
    allowed = tuple(current_app.config.get("SUBTITLE_EXTENSIONS") or (".vtt", ".srt", ".ass", ".ssa", ".sbv", ".sub"))
    if ext not in allowed:
        # Some browsers send files without a reliable extension in filename; sniff content later.
        ext = ext if ext else ""

    # Read bytes without relying on seekable streams.
    raw = b""
    try:
        if hasattr(fs, "stream") and fs.stream is not None:
            try:
                fs.stream.seek(0)
            except Exception:
                pass
            raw = fs.stream.read() or b""
        if not raw and hasattr(fs, "read"):
            try:
                fs.seek(0)
            except Exception:
                pass
            raw = fs.read() or b""
        if not raw and hasattr(fs, "stream"):
            # Last resort: wrap remaining stream
            data = fs.stream.read() if hasattr(fs.stream, "read") else b""
            raw = data or b""
    except Exception as exc:
        current_app.logger.exception("subtitle read failed: %s", exc)
        raise ValueError("err.subtitle_invalid") from exc

    if not raw:
        raise ValueError("err.file_empty")

    max_bytes = int(current_app.config.get("SUBTITLE_MAX_BYTES") or (1024 * 1024))
    if len(raw) > max_bytes:
        raise ValueError("err.file_too_large")

    text = _decode_subtitle_bytes(raw)

    # Infer format from content when extension is missing/wrong.
    if not ext or ext not in allowed:
        sample = text.lstrip()[:200].lower()
        if sample.startswith("webvtt"):
            ext = ".vtt"
        elif "[script info]" in sample or "dialogue:" in text.lower():
            ext = ".ass"
        elif "-->" in text:
            ext = ".srt"
        else:
            raise ValueError("err.subtitle_format")

    try:
        vtt = subtitle_text_to_vtt(text, ext)
    except ValueError:
        raise
    except Exception as exc:
        current_app.logger.exception("subtitle convert failed: %s", exc)
        raise ValueError("err.subtitle_invalid") from exc

    if "-->" not in vtt:
        raise ValueError("err.subtitle_invalid")

    folder = _upload_folder("subtitles")
    stored = f"{uuid.uuid4().hex}.vtt"
    path = folder / stored
    path.write_text(vtt, encoding="utf-8")
    current_app.logger.info("subtitle stored %s (%s bytes, from %s)", stored, len(vtt), raw_name)
    return stored


def save_avatar_upload(fs) -> str:
    raw_name = os.path.basename(fs.filename or "")
    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in current_app.config["IMAGE_EXTENSIONS"]:
        raise ValueError("err.image_format")
    if _size(fs) > current_app.config["AVATAR_MAX_BYTES"]:
        raise ValueError("err.file_too_large")
    if not _signature_ok(ext, _head(fs)):
        raise ValueError("err.file_signature")
    stored = f"{uuid.uuid4().hex}{ext}"
    fs.save(str(_upload_folder("avatars") / stored))
    return stored


def save_branding_upload(fs) -> str:
    """Store a homepage background image. Returns the stored file name."""
    raw_name = os.path.basename(fs.filename or "")
    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in current_app.config["IMAGE_EXTENSIONS"]:
        raise ValueError("err.image_format")
    if _size(fs) > current_app.config["BRANDING_MAX_BYTES"]:
        raise ValueError("err.file_too_large")
    if not _signature_ok(ext, _head(fs)):
        raise ValueError("err.file_signature")
    stored = f"{uuid.uuid4().hex}{ext}"
    _upload_folder("branding").mkdir(parents=True, exist_ok=True)
    fs.save(str(_upload_folder("branding") / stored))
    return stored


def delete_upload(kind: str, name: str | None) -> None:
    if not name:
        return
    path = _upload_folder(kind) / os.path.basename(name)
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass
