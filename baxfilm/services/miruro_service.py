"""Anime metadata and playback client.

Catalogue, search and detail metadata are read from AniList's public GraphQL API because it is
significantly faster and more reliable than the scraper-backed catalogue API. Episode lists,
provider counts and stream URLs still come from the documented Hiyori endpoints. Errors are
raised as MiruroError with a translation key, never replaced by invented data.
"""
from __future__ import annotations

import collections
import hashlib
import html
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
from flask import current_app, has_app_context
from itsdangerous import BadSignature, URLSafeSerializer

from models import SiteSetting

log = logging.getLogger("boz.miruro")

DEFAULT_BASE_URL = "https://api.hiyori.tv"
ANILIST_URL = "https://graphql.anilist.co"
CONNECT_TIMEOUT = 3.0
READ_TIMEOUT = 15.0
# Episode lists and streams are scraped by the API per provider and can take a long time.
SLOW_READ_TIMEOUT = 45.0
USER_AGENT = "BAXFILM/1.0"
# Stream hosts are fetched server-side with the API's own origin as Referer/Origin.
STREAM_REFERER = DEFAULT_BASE_URL + "/"
STREAM_READ_TIMEOUT = 20
STREAM_CHUNK = 64 * 1024
MAX_PLAYLIST_BYTES = 2 * 1024 * 1024
MAX_CACHE_ENTRIES = 500

_HTTP_SESSION = requests.Session()
_HTTP_SESSION.headers.update({"Accept": "application/json", "User-Agent": USER_AGENT})

WATCH_ID_RE = re.compile(r"^watch/([a-z0-9_-]{1,30})/(\d{1,12})/(sub|dub)/([A-Za-z0-9._~-]{1,160})$")
PROVIDER_RE = re.compile(r"^[a-z0-9_-]{1,30}$")
TAG_RE = re.compile(r"<[^>]+>")

TTL_SEARCH = 600
TTL_LISTS = 600
TTL_AIRING = 300
TTL_POPULAR = 1800
TTL_INFO = 1800
TTL_EPISODES = 900

ANILIST_MEDIA_FIELDS = """
fragment AnimeMedia on Media {
  id
  title { romaji english native }
  coverImage { extraLarge large }
  bannerImage
  format
  status
  season
  seasonYear
  episodes
  duration
  averageScore
  genres
  studios { nodes { name } }
  description
  startDate { year month day }
  isAdult
  nextAiringEpisode { episode airingAt }
  tags { name }
}
"""

ANILIST_PAGE_QUERY = """
query ($page: Int, $perPage: Int, $search: String, $sort: [MediaSort], $genre: String, $tag: String, $season: MediaSeason, $format: MediaFormat, $status: MediaStatus, $seasonYear: Int) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(type: ANIME, isAdult: false, search: $search, sort: $sort, genre: $genre, tag: $tag, season: $season, format: $format, status: $status, seasonYear: $seasonYear) {
      ...AnimeMedia
    }
  }
}
""" + ANILIST_MEDIA_FIELDS

ANILIST_HOME_QUERY = """
query ($perPage: Int) {
  trending: Page(page: 1, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(type: ANIME, isAdult: false, sort: [TRENDING]) { ...AnimeMedia }
  }
  popular: Page(page: 1, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(type: ANIME, isAdult: false, sort: [POPULARITY_DESC]) { ...AnimeMedia }
  }
  airing: Page(page: 1, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(type: ANIME, isAdult: false, status: RELEASING, sort: [UPDATED_AT_DESC]) { ...AnimeMedia }
  }
}
""" + ANILIST_MEDIA_FIELDS

ANILIST_INFO_QUERY = """
query ($id: Int) {
  Media(id: $id) { ...AnimeMedia }
}
""" + ANILIST_MEDIA_FIELDS

ANILIST_LATEST_AIRING_QUERY = """
query ($page: Int, $perPage: Int, $before: Int, $after: Int) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { hasNextPage }
    airingSchedules(airingAt_lesser: $before, airingAt_greater: $after, sort: TIME_DESC) {
      episode
      airingAt
      media { type ...AnimeMedia }
    }
  }
}
""" + ANILIST_MEDIA_FIELDS

ANILIST_COLLECTION_SORTS = {
    "trending": ["TRENDING"],
    "popular": ["POPULARITY_DESC"],
    "airing": ["UPDATED_AT_DESC"],
    "recent": ["START_DATE_DESC"],
}


class MiruroError(Exception):
    """A failure with a translation key, an HTTP status for the browser, and the upstream status if any."""

    def __init__(self, key: str, status: int = 502, upstream: int | None = None):
        super().__init__(key)
        self.key = key
        self.status = status
        self.upstream = upstream


# ---------------------------------------------------------------- cache and health
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()
_errors: collections.deque = collections.deque(maxlen=100)
_health = {"last_success": None, "last_path": None}
_state_lock = threading.Lock()


def _cache_get(key: str):
    with _cache_lock:
        item = _cache.get(key)
        if item is None:
            return None
        if item[0] < time.monotonic():
            _cache.pop(key, None)
            return None
        return item[1]


def _cache_put(key: str, value, ttl: float) -> None:
    with _cache_lock:
        if len(_cache) >= MAX_CACHE_ENTRIES:
            oldest = min(_cache, key=lambda k: _cache[k][0])
            _cache.pop(oldest, None)
        _cache[key] = (time.monotonic() + ttl, value)


def clear_cache() -> int:
    with _cache_lock:
        count = len(_cache)
        _cache.clear()
    return count


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record_error(path: str, key: str, status) -> None:
    with _state_lock:
        _errors.appendleft({"at": _now_iso(), "path": path, "key": key, "status": status})
    log.warning("miruro_error path=%s key=%s status=%s", path, key, status)


def _record_success(path: str, elapsed_ms: int) -> None:
    stamp = _now_iso()
    with _state_lock:
        _health["last_success"] = stamp
        _health["last_path"] = path
    log.info("miruro_ok path=%s ms=%d", path, elapsed_ms)
    if has_app_context():
        try:
            SiteSetting.put("miruro_last_success", stamp)
        except Exception:  # persisting health must never break a playback request
            log.exception("miruro_health_persist_failed")


def recent_errors() -> list[dict]:
    with _state_lock:
        return list(_errors)


def health() -> dict:
    with _state_lock:
        last = _health["last_success"] or SiteSetting.get("miruro_last_success") or None
        return {"last_success": last, "last_path": _health["last_path"]}


# ---------------------------------------------------------------- configuration
def settings() -> dict:
    # The anime section talks to exactly one API. It is not configurable from the admin panel.
    enabled = SiteSetting.get("miruro_enabled", "1") == "1"
    return {"enabled": enabled, "base": DEFAULT_BASE_URL}


def base_url_is_valid(url: str) -> bool:
    return (url or "").strip().rstrip("/") == DEFAULT_BASE_URL


def _ensure_enabled() -> str:
    config = settings()
    if not config["enabled"]:
        raise MiruroError("err.anime_disabled", 503)
    return config["base"]


# ---------------------------------------------------------------- HTTP
STALE_OK_KEYS = {"err.anime_timeout", "err.anime_unreachable", "err.anime_upstream"}
_stale: dict[str, object] = {}


def _fetch(base: str, path: str, params: dict | None, read_timeout: float):
    started = time.monotonic()
    try:
        response = _HTTP_SESSION.get(
            base + path,
            params=params,
            timeout=(CONNECT_TIMEOUT, read_timeout),
            allow_redirects=False,
        )
    except requests.Timeout:
        _record_error(path, "err.anime_timeout", None)
        raise MiruroError("err.anime_timeout", 504)
    except requests.RequestException:
        _record_error(path, "err.anime_unreachable", None)
        raise MiruroError("err.anime_unreachable", 502)
    if response.status_code == 404:
        _record_error(path, "err.anime_not_found", 404)
        raise MiruroError("err.anime_not_found", 404, upstream=404)
    if response.status_code != 200:
        _record_error(path, "err.anime_upstream", response.status_code)
        raise MiruroError("err.anime_upstream", 502, upstream=response.status_code)
    try:
        data = response.json()
    except ValueError:
        _record_error(path, "err.anime_bad_response", response.status_code)
        raise MiruroError("err.anime_bad_response", 502)
    _record_success(path, int((time.monotonic() - started) * 1000))
    return data


def _get(path: str, params: dict | None = None, ttl: float | None = None, read_timeout: float = READ_TIMEOUT, base: str | None = None):
    """Returns (data, stale). When the API times out or fails and an earlier successful answer for the
    same request is still kept, that answer is returned with stale=True instead of an error."""
    if base is None:
        base = _ensure_enabled()
    cache_key = path + ("?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items())) if params else "")
    if ttl:
        hit = _cache_get(cache_key)
        if hit is not None:
            return hit, False
    try:
        data = _fetch(base, path, params, read_timeout)
    except MiruroError as exc:
        with _cache_lock:
            kept = _stale.get(cache_key)
        if ttl and exc.key in STALE_OK_KEYS and kept is not None:
            log.warning("miruro_serving_stale path=%s reason=%s", path, exc.key)
            return kept, True
        raise
    if ttl:
        _cache_put(cache_key, data, ttl)
        with _cache_lock:
            if len(_stale) >= MAX_CACHE_ENTRIES:
                _stale.pop(next(iter(_stale)), None)
            _stale[cache_key] = data
    return data, False


def _anilist_key(document: str, variables: dict) -> str:
    payload = json.dumps({"document": document, "variables": variables}, sort_keys=True, separators=(",", ":"))
    return "anilist:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _anilist_request(document: str, variables: dict, label: str):
    started = time.monotonic()
    try:
        response = _HTTP_SESSION.post(
            ANILIST_URL,
            json={"query": document, "variables": variables},
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            allow_redirects=False,
        )
    except requests.Timeout:
        _record_error(label, "err.anime_timeout", None)
        raise MiruroError("err.anime_timeout", 504)
    except requests.RequestException:
        _record_error(label, "err.anime_unreachable", None)
        raise MiruroError("err.anime_unreachable", 502)
    if response.status_code != 200:
        _record_error(label, "err.anime_upstream", response.status_code)
        raise MiruroError("err.anime_upstream", 502, upstream=response.status_code)
    try:
        payload = response.json()
    except ValueError:
        _record_error(label, "err.anime_bad_response", response.status_code)
        raise MiruroError("err.anime_bad_response", 502)
    if not isinstance(payload, dict) or payload.get("errors") or not isinstance(payload.get("data"), dict):
        _record_error(label, "err.anime_bad_response", response.status_code)
        raise MiruroError("err.anime_bad_response", 502)
    _record_success(label, int((time.monotonic() - started) * 1000))
    return payload["data"]


def _anilist_fetch(document: str, variables: dict, ttl: float, label: str):
    """Cached AniList GraphQL fetch with the same stale-on-failure behaviour as _get."""
    cache_key = _anilist_key(document, variables)
    if ttl:
        hit = _cache_get(cache_key)
        if hit is not None:
            return hit, False
    try:
        data = _anilist_request(document, variables, label)
    except MiruroError as exc:
        with _cache_lock:
            kept = _stale.get(cache_key)
        if ttl and exc.key in STALE_OK_KEYS and kept is not None:
            log.warning("anilist_serving_stale label=%s reason=%s", label, exc.key)
            return kept, True
        raise
    if ttl:
        _cache_put(cache_key, data, ttl)
        with _cache_lock:
            if len(_stale) >= MAX_CACHE_ENTRIES:
                _stale.pop(next(iter(_stale)), None)
            _stale[cache_key] = data
    return data, False


def _anilist_page_object(page) -> dict:
    if not isinstance(page, dict):
        _record_error("anilist:Page", "err.anime_bad_response", 200)
        raise MiruroError("err.anime_bad_response", 502)
    info = page.get("pageInfo") if isinstance(page.get("pageInfo"), dict) else {}
    return {
        "results": page.get("media") if isinstance(page.get("media"), list) else [],
        "page": _int(info.get("currentPage")),
        "perPage": _int(info.get("perPage")),
        "total": _int(info.get("total")),
        "hasNextPage": bool(info.get("hasNextPage")),
    }


def _anilist_page(data) -> dict:
    page = data.get("Page") if isinstance(data, dict) else None
    return _anilist_page_object(page)


# ---------------------------------------------------------------- parsing helpers
def _text(value, limit: int = 300):
    if isinstance(value, str) and value.strip():
        return value.strip()[:limit]
    return None


def _int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return None


def _https(url):
    """Only HTTPS links are accepted: browsers block mixed content and the API documents HTTPS."""
    if isinstance(url, str) and urlparse(url).scheme == "https" and urlparse(url).netloc:
        return url[:500]
    return None


def _plain(value, limit: int = 4000):
    raw = _text(value, limit * 2)
    if not raw:
        return None
    cleaned = re.sub(r"\s+", " ", TAG_RE.sub(" ", html.unescape(raw).replace("<br>", "\n"))).strip()
    return cleaned[:limit] or None


def _titles(value) -> dict:
    value = value if isinstance(value, dict) else {}
    romaji = _text(value.get("romaji"))
    english = _text(value.get("english"))
    native = _text(value.get("native"))
    return {"romaji": romaji, "english": english, "native": native, "display": english or romaji or native or ""}


def normalize_media(item) -> dict | None:
    if not isinstance(item, dict) or _int(item.get("id")) is None:
        return None
    # Drop adult / hentai titles from every catalogue surface (home, search, filter).
    if item.get("isAdult") is True:
        return None
    genres_raw = [g for g in (item.get("genres") or []) if isinstance(g, str)]
    blocked = {"Hentai", "hentai"}
    if any(g in blocked for g in genres_raw):
        return None
    raw_score = _int(item.get("averageScore"))
    start = item.get("startDate") if isinstance(item.get("startDate"), dict) else {}
    studios = item.get("studios") if isinstance(item.get("studios"), dict) else {}
    cover = item.get("coverImage")
    cover_url = None
    if isinstance(cover, dict):
        cover_url = _https(cover.get("extraLarge")) or _https(cover.get("large"))
    elif isinstance(cover, str):
        cover_url = _https(cover)
    return {
        "id": _int(item.get("id")),
        "titles": _titles(item.get("title")),
        "cover": cover_url,
        "banner": _https(item.get("bannerImage")),
        "format": _text(item.get("format"), 20),
        "status": _text(item.get("status"), 30),
        "season": _text(item.get("season"), 20),
        "year": _int(item.get("seasonYear")) or _int(start.get("year")),
        "episodes": _int(item.get("episodes")),
        "duration": _int(item.get("duration")),
        "score": round(raw_score / 10, 1) if raw_score else None,
        "genres": genres_raw[:12],
        "studios": [n.get("name") for n in (studios.get("nodes") or []) if isinstance(n, dict) and n.get("name")][:4],
        "description": _plain(item.get("description")),
    }


def _page_items(data, path: str) -> list:
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return data["results"]
    if isinstance(data, list):
        return data
    _record_error(path, "err.anime_bad_response", 200)
    raise MiruroError("err.anime_bad_response", 502)


def normalize_page(data, path: str) -> dict:
    items = [m for m in (normalize_media(x) for x in _page_items(data, path)) if m]
    page = data if isinstance(data, dict) else {}
    return {
        "page": _int(page.get("page")) or 1,
        "per_page": _int(page.get("perPage")),
        "total": _int(page.get("total")),
        "has_next": bool(page.get("hasNextPage")),
        "items": items,
    }


def _clamp(value, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _anilist_id(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise MiruroError("err.anime_bad_request", 400)
    if not 1 <= number <= 2_000_000_000:
        raise MiruroError("err.anime_bad_request", 400)
    return number


def _watch_id_valid(episode_id: str, anilist_id: int | None = None) -> bool:
    match = WATCH_ID_RE.match(episode_id or "")
    if not match:
        return False
    return anilist_id is None or int(match.group(2)) == anilist_id


# ---------------------------------------------------------------- public operations
def search(query: str, page=1, per_page=20) -> dict:
    query = (query or "").strip()
    if len(query) < 2 or len(query) > 100:
        raise MiruroError("err.anime_bad_request", 400)
    _ensure_enabled()
    page = _clamp(page, 1, 50, 1)
    per_page = _clamp(per_page, 1, 30, 20)
    data, stale = _anilist_fetch(
        ANILIST_PAGE_QUERY,
        {"page": page, "perPage": per_page, "search": query},
        ttl=TTL_SEARCH,
        label="anilist:search",
    )
    result = normalize_page(_anilist_page(data), "/search")
    result["stale"] = stale
    return result


def collection(name: str, page=1, per_page=20) -> dict:
    ttl = {"trending": TTL_LISTS, "popular": TTL_POPULAR, "airing": TTL_AIRING, "recent": TTL_LISTS, "upcoming": TTL_LISTS}.get(name)
    if ttl is None:
        raise MiruroError("err.anime_bad_request", 400)
    path = f"/{name}"
    page = _clamp(page, 1, 50, 1)
    per_page = _clamp(per_page, 1, 40, 20)
    if name in ANILIST_COLLECTION_SORTS:
        _ensure_enabled()
        variables = {"page": page, "perPage": per_page, "sort": ANILIST_COLLECTION_SORTS[name]}
        if name == "airing":
            variables["status"] = "RELEASING"
        data, stale = _anilist_fetch(
            ANILIST_PAGE_QUERY,
            variables,
            ttl=ttl,
            label=f"anilist:{name}",
        )
        result = normalize_page(_anilist_page(data), path)
        result["stale"] = stale
        return result
    data, stale = _get(path, {"page": page, "per_page": per_page}, ttl=ttl)
    result = normalize_page(data, path)
    result["stale"] = stale
    return result


def latest_airing(limit=12) -> dict:
    """Recently aired episodes of currently releasing anime, newest first."""
    _ensure_enabled()
    limit = _clamp(limit, 1, 40, 12)
    # Keep the query stable for five minutes so the cache can be reused.
    before = int(time.time()) // 300 * 300 + 1
    after = before - 14 * 24 * 60 * 60
    items, seen, stale = [], set(), False
    for page in range(1, 4):
        try:
            data, cached_stale = _anilist_fetch(
                ANILIST_LATEST_AIRING_QUERY,
                {"page": page, "perPage": 50, "before": before, "after": after},
                ttl=TTL_AIRING,
                label="anilist:latest-airing",
            )
        except MiruroError:
            if items:
                return {"items": items, "stale": stale}
            raise
        stale = stale or cached_stale
        result = data.get("Page") or {}
        for schedule in result.get("airingSchedules") or []:
            if not isinstance(schedule, dict):
                continue
            media = schedule.get("media")
            if not isinstance(media, dict) or media.get("type") != "ANIME" or media.get("status") != "RELEASING":
                continue
            item = normalize_media(media)
            if not item or item["id"] in seen:
                continue
            seen.add(item["id"])
            item["aired_episode"] = _int(schedule.get("episode"))
            item["aired_at"] = _int(schedule.get("airingAt"))
            items.append(item)
            if len(items) >= limit:
                return {"items": items, "stale": stale}
        if not (result.get("pageInfo") or {}).get("hasNextPage"):
            break
    if items:
        return {"items": items, "stale": stale}
    # AniList does not guarantee historical schedules. Show newly started
    # releasing series when recent episode schedules are unavailable.
    data, stale = _anilist_fetch(
        ANILIST_PAGE_QUERY,
        {"page": 1, "perPage": limit, "status": "RELEASING", "sort": ["START_DATE_DESC"]},
        ttl=TTL_AIRING,
        label="anilist:releasing",
    )
    return {"items": normalize_page(_anilist_page(data), "/airing")["items"], "stale": stale}


def _section_error(exc: MiruroError) -> dict:
    return {"ok": False, "message": exc.key, "status": exc.status}


def _normalize_anilist_page(page_obj, path: str) -> dict:
    return normalize_page(_anilist_page_object(page_obj), path)


def home(per_page=16) -> dict:
    """Catalog home payload: one AniList GraphQL request for spotlight, trending, popular and airing."""
    _ensure_enabled()
    per_page = _clamp(per_page, 1, 40, 16)
    try:
        data, stale = _anilist_fetch(
            ANILIST_HOME_QUERY,
            {"perPage": per_page},
            ttl=TTL_LISTS,
            label="anilist:home",
        )
    except MiruroError as exc:
        error = _section_error(exc)
        return {name: dict(error) for name in ("spotlight", "trending", "popular", "airing")}
    rows: dict[str, dict] = {}
    for name in ("trending", "popular", "airing"):
        try:
            rows[name] = {"ok": True, "stale": stale, "data": _normalize_anilist_page(data.get(name), f"/{name}")}
        except MiruroError as exc:
            rows[name] = _section_error(exc)
    spotlight_items = []
    for name in ("trending", "popular", "airing"):
        section = rows.get(name) or {}
        spotlight_items = ((section.get("data") or {}).get("items")) or []
        if spotlight_items:
            break
    return {
        "spotlight": {
            "ok": bool(spotlight_items),
            "stale": stale,
            "data": {"items": spotlight_items[:5]},
        },
        **rows,
    }


def spotlight() -> list[dict]:
    _ensure_enabled()
    data, _ = _anilist_fetch(
        ANILIST_PAGE_QUERY,
        {"page": 1, "perPage": 10, "sort": ["TRENDING"]},
        ttl=TTL_LISTS,
        label="anilist:spotlight",
    )
    return [m for m in (normalize_media(x) for x in _anilist_page(data)["results"]) if m]


def info(anilist_id: int) -> dict:
    anilist_id = _anilist_id(anilist_id)
    _ensure_enabled()
    data, stale = _anilist_fetch(ANILIST_INFO_QUERY, {"id": anilist_id}, ttl=TTL_INFO, label="anilist:info")
    node = data.get("Media") if isinstance(data, dict) else None
    if node is None:
        _record_error("anilist:info", "err.anime_not_found", 404)
        raise MiruroError("err.anime_not_found", 404, upstream=404)
    media = normalize_media(node)
    if media is None:
        _record_error("anilist:info", "err.anime_bad_response", 200)
        raise MiruroError("err.anime_bad_response", 502)
    media["stale"] = stale
    tags = node.get("tags") if isinstance(node.get("tags"), list) else []
    media["tags"] = [t.get("name") for t in tags if isinstance(t, dict) and t.get("name")][:12]
    next_airing = node.get("nextAiringEpisode")
    if isinstance(next_airing, dict) and _int(next_airing.get("episode")) is not None:
        media["next_airing"] = {"episode": _int(next_airing.get("episode")), "airing_at": _int(next_airing.get("airingAt"))}
    else:
        media["next_airing"] = None
    return media


def episodes(anilist_id: int) -> dict:
    """Fast episode list derived from AniList's episode count.

    Playback only needs stable AniFlow refs (ani:{id}:{episode}), so the slow provider scrape is
    used only when AniList does not know the episode count (for example some ongoing titles).
    """
    anilist_id = _anilist_id(anilist_id)
    media = None
    try:
        media = info(anilist_id)
    except MiruroError as exc:
        if exc.key == "err.anime_not_found":
            raise
    total = _int((media or {}).get("episodes"))
    if media is not None and total and total > 0:
        duration_seconds = ((_int(media.get("duration")) or 0) * 60) or None
        return {
            "anilist_id": anilist_id,
            "stale": bool(media.get("stale")),
            "providers": [],
            "episodes": [
                {
                    "number": number,
                    "title": None,
                    "image": None,
                    "air_date": None,
                    "duration": duration_seconds,
                    "filler": False,
                }
                for number in range(1, total + 1)
            ],
        }
    return _episodes_hiyori(anilist_id)


def _episodes_hiyori(anilist_id: int) -> dict:
    anilist_id = _anilist_id(anilist_id)
    path = f"/episodes/{anilist_id}"
    data, stale = _get(path, ttl=TTL_EPISODES, read_timeout=SLOW_READ_TIMEOUT)
    if not isinstance(data, dict) or not isinstance(data.get("providers"), dict):
        _record_error(path, "err.anime_bad_response", 200)
        raise MiruroError("err.anime_bad_response", 502)
    providers: list[dict] = []
    by_number: dict[int, dict] = {}
    for name, provider in data["providers"].items():
        if not PROVIDER_RE.match(name) or not isinstance(provider, dict):
            continue
        groups = provider.get("episodes") if isinstance(provider.get("episodes"), dict) else {}
        counts = {"sub": 0, "dub": 0}
        for category in ("sub", "dub"):
            for ep in groups.get(category) or []:
                if not isinstance(ep, dict):
                    continue
                number = _int(ep.get("number"))
                episode_id = _text(ep.get("id"), 200)
                if number is None or not episode_id or not _watch_id_valid(episode_id, anilist_id):
                    continue
                if f"/{category}/" not in episode_id:
                    continue
                counts[category] += 1
                row = by_number.setdefault(number, {
                    "number": number, "title": None, "image": None, "air_date": None,
                    "duration": None, "filler": False,
                })
                row["title"] = row["title"] or _text(ep.get("title"), 200)
                row["image"] = row["image"] or _https(ep.get("image"))
                row["air_date"] = row["air_date"] or _text(ep.get("airDate"), 20)
                row["duration"] = row["duration"] or _int(ep.get("duration"))
                row["filler"] = row["filler"] or bool(ep.get("filler"))
        if counts["sub"] or counts["dub"]:
            providers.append({"name": name, "sub": counts["sub"], "dub": counts["dub"]})
    return {
        "anilist_id": anilist_id,
        "stale": stale,
        "providers": providers,
        "episodes": [by_number[n] for n in sorted(by_number)],
    }


def _span(value):
    if not isinstance(value, dict):
        return None
    start, end = value.get("start"), value.get("end")
    if isinstance(start, (int, float)) and isinstance(end, (int, float)) and 0 <= start < end <= 36000:
        return {"start": float(start), "end": float(end)}
    return None


def watch(episode_id: str) -> dict:
    if not _watch_id_valid(episode_id or ""):
        raise MiruroError("err.anime_bad_request", 400)
    path = "/" + episode_id
    data, _ = _get(path, read_timeout=SLOW_READ_TIMEOUT)
    if not isinstance(data, dict):
        _record_error(path, "err.anime_bad_response", 200)
        raise MiruroError("err.anime_bad_response", 502)
    streams = []
    for stream in data.get("streams") or []:
        if not isinstance(stream, dict):
            continue
        url = _https(stream.get("url"))
        if not url:
            continue
        declared = (_text(stream.get("type"), 20) or "").lower()
        bare = url.split("?", 1)[0].lower()
        if declared == "hls" or bare.endswith(".m3u8"):
            kind = "hls"
        elif declared == "mp4" or bare.endswith(".mp4"):
            kind = "mp4"
        else:
            kind = declared or "unknown"
        streams.append({"url": proxy_url(url), "type": kind, "quality": _text(stream.get("quality"), 20) or "auto"})
    subtitles = []
    for sub in data.get("subtitles") or []:
        if not isinstance(sub, dict):
            continue
        file_url = _https(sub.get("file"))
        if file_url:
            subtitles.append({
                "file": proxy_url(file_url),
                "label": _text(sub.get("label"), 80) or "—",
                "vtt": file_url.split("?", 1)[0].lower().endswith(".vtt"),
            })
    if not streams:
        raise MiruroError("err.anime_no_streams", 404)
    return {
        "id": episode_id,
        "streams": streams,
        "subtitles": subtitles,
        "intro": _span(data.get("intro")),
        "outro": _span(data.get("outro")),
    }


# ---------------------------------------------------------------- stream proxy
# The browser never contacts stream or subtitle hosts directly: every such URL is wrapped in a
# signed token, and the server fetches it with the headers those hosts expect.

def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(current_app.secret_key, salt="anime-stream")


def proxy_url(upstream: str) -> str:
    return "/api/anime/stream/" + _signer().dumps(upstream)


def upstream_from_token(token: str) -> str:
    try:
        value = _signer().loads(token)
    except BadSignature:
        raise MiruroError("err.anime_bad_request", 404)
    if not isinstance(value, str) or _https(value) is None:
        raise MiruroError("err.anime_bad_request", 404)
    return value


def _header_profiles(url: str) -> list[dict]:
    """Referer/Origin variants to try, in order: the host itself, the API site, then none."""
    parsed = urlparse(url)
    own = f"{parsed.scheme}://{parsed.netloc}"
    return [
        {"Referer": own + "/", "Origin": own},
        {"Referer": STREAM_REFERER, "Origin": STREAM_REFERER.rstrip("/")},
        {},
    ]


def open_upstream(url: str, range_header: str | None = None):
    refused = None
    for extra in _header_profiles(url):
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*", **extra}
        if range_header:
            headers["Range"] = range_header
        try:
            response = _HTTP_SESSION.get(url, headers=headers, stream=True, timeout=(5, STREAM_READ_TIMEOUT), allow_redirects=True)
        except requests.RequestException:
            raise MiruroError("err.anime_unreachable", 502)
        if response.status_code in (401, 403):
            refused = response.status_code
            response.close()
            continue
        if response.status_code >= 400 and response.status_code != 416:
            code = response.status_code
            response.close()
            raise MiruroError("err.anime_upstream", code if 400 <= code <= 599 else 502, upstream=code)
        return response
    raise MiruroError("err.anime_upstream", refused or 403, upstream=refused or 403)


_URI_ATTR = re.compile(r'URI="([^"]+)"')


def _rewrite_uri(uri: str, base: str) -> str:
    return proxy_url(urljoin(base, uri.strip()))


def rewrite_playlist(text: str, base: str) -> str:
    """Points every segment, key and map inside an HLS playlist at this server's proxy."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            out.append("")
        elif line.startswith("#"):
            out.append(_URI_ATTR.sub(lambda m: 'URI="' + _rewrite_uri(m.group(1), base) + '"', line) if 'URI="' in line else line)
        else:
            out.append(_rewrite_uri(line, base))
    return "\n".join(out) + "\n"


def test_connection() -> dict:
    """A real catalogue request for the admin health check. Returns a result dict."""
    started = time.monotonic()
    try:
        data = home(1)
    except MiruroError as exc:
        return {"ok": False, "key": exc.key, "ms": int((time.monotonic() - started) * 1000)}
    count = 0
    failure = None
    for section in data.values():
        if not section.get("ok"):
            failure = section.get("message") or "err.anime_upstream"
            break
        count += len(((section.get("data") or {}).get("items")) or [])
    elapsed = int((time.monotonic() - started) * 1000)
    if failure:
        return {"ok": False, "key": failure, "ms": elapsed}
    return {"ok": True, "key": "js.anime.test_ok", "count": count, "ms": elapsed}

FILTER_PARAMS = {
    "genre": re.compile(r"^[A-Za-z][A-Za-z -]{0,39}$"),
    "tag": re.compile(r"^[A-Za-z][A-Za-z -]{0,39}$"),
    "year": re.compile(r"^(19|20)\d{2}$"),
    "season": re.compile(r"^(WINTER|SPRING|SUMMER|FALL)$"),
    "format": re.compile(r"^(TV|MOVIE|OVA|ONA|SPECIAL)$"),
    "status": re.compile(r"^(RELEASING|FINISHED|NOT_YET_RELEASED|CANCELLED)$"),
    "sort": re.compile(r"^(SCORE_DESC|POPULARITY_DESC|TRENDING_DESC|START_DATE_DESC)$"),
}


def filter_anime(params: dict, page=1, per_page=20) -> dict:
    """Hiyori /filter with whitelisted parameters only. Unknown or malformed values are refused."""
    query = {}
    for key, pattern in FILTER_PARAMS.items():
        value = (params.get(key) or "").strip() if params.get(key) is not None else ""
        if not value:
            continue
        if not pattern.match(value):
            raise MiruroError("err.anime_bad_request", 400)
        query[key] = value
    query["page"] = _clamp(page, 1, 50, 1)
    query["per_page"] = _clamp(per_page, 1, 40, 20)
    data, stale = _get("/filter", query, ttl=TTL_SEARCH)
    result = normalize_page(data, "/filter")
    result["stale"] = stale
    return result


def suggestions(query: str) -> list[dict]:
    """Hiyori /suggestions: autocomplete results, normalised like other anime items."""
    query = (query or "").strip()
    if len(query) < 2 or len(query) > 100:
        raise MiruroError("err.anime_bad_request", 400)
    data, _ = _get("/suggestions", {"query": query}, ttl=TTL_SEARCH)
    items = data.get("suggestions") if isinstance(data, dict) else None
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        anilist = _anilist_id(item.get("id"))
        title = _text(item.get("title"), 200)
        if not anilist or not title:
            continue
        result.append({
            "id": anilist,
            "titles": {"display": title, "romaji": _text(item.get("title_romaji"), 200)},
            "cover": _https(item.get("poster")),
            "format": _text(item.get("format"), 20),
            "status": _text(item.get("status"), 30),
            "year": _int(item.get("year")),
            "episodes": _int(item.get("episodes")),
        })
    return result

