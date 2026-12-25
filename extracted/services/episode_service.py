"""Episode lists for watch rooms.

Everything coming from the browser is normalised here before it touches the
database. Only http(s) links are accepted.
"""
from __future__ import annotations

import re
import urllib.parse

from extensions import db
from models import RoomEpisode, WatchRoom
from flask import current_app
import requests
from services import miruro_service, room_service

MAX_SEASONS = 30
MAX_EPISODES_PER_SEASON = 300
MAX_EPISODES = 1000
SUBTITLE_EXTENSIONS = (".vtt", ".srt", ".ass", ".ssa", ".sbv", ".sub")
# AniList reference stored on room episodes: ani:{anilistId}:{episode}
ANI_REF_RE = re.compile(r"^ani:(\d{1,12}):(\d{1,5})$")


def _text(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _clamp_int(value, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _link(value, extensions: tuple[str, ...] | None = None) -> str | None:
    raw = _text(value, 500)
    if not raw:
        return None
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("err.url_invalid")
    if extensions and not parsed.path.lower().endswith(extensions):
        raise ValueError("err.url_invalid")
    return raw


def _subtitle_ref(value) -> str | None:
    """Accept absolute http(s) subtitle URLs or local /media/subtitles/* uploads."""
    raw = _text(value, 500)
    if not raw:
        return None
    path = raw
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlparse(raw)
        path = parsed.path or ""
        if not path.startswith("/media/subtitles/"):
            return _link(raw, SUBTITLE_EXTENSIONS)
    if path.startswith("/media/subtitles/"):
        name = path[len("/media/subtitles/") :].split("?", 1)[0]
        if (not name) or ("/" in name) or (chr(92) in name):
            raise ValueError("err.url_invalid")
        lower = name.lower()
        ok_ext = lower.endswith((".vtt", ".srt", ".ass", ".ssa", ".sbv", ".sub"))
        if not ok_ext:
            raise ValueError("err.url_invalid")
        return "/media/subtitles/" + name
    return _link(raw, SUBTITLE_EXTENSIONS)


def _anime_id(value) -> str | None:
    """Accept AniList references (ani:ID:EP) or legacy watch ids."""
    raw = _text(value, 200)
    if not raw:
        return None
    if ANI_REF_RE.match(raw):
        return raw
    if miruro_service._watch_id_valid(raw):
        return raw
    raise ValueError("err.url_invalid")


def make_ani_ref(anilist_id: int, episode: int) -> str:
    return f"ani:{int(anilist_id)}:{int(episode)}"


def normalize_seasons(seasons) -> list[dict]:
    """Validate a seasons payload and return flat episode rows. Raises ValueError(err.*)."""
    if not isinstance(seasons, list):
        raise ValueError("err.episode_invalid")
    if len(seasons) > MAX_SEASONS:
        raise ValueError("err.episode_limit")
    rows: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for season_index, season in enumerate(seasons, start=1):
        if not isinstance(season, dict):
            raise ValueError("err.episode_invalid")
        season_number = _clamp_int(season.get("number"), 1, 99, season_index)
        episodes = season.get("episodes") or []
        if not isinstance(episodes, list) or len(episodes) > MAX_EPISODES_PER_SEASON:
            raise ValueError("err.episode_limit")
        for episode_index, episode in enumerate(episodes, start=1):
            if not isinstance(episode, dict):
                raise ValueError("err.episode_invalid")
            number = _clamp_int(episode.get("number"), 1, 999, episode_index)
            if (season_number, number) in seen:
                raise ValueError("err.episode_duplicate")
            seen.add((season_number, number))
            rows.append(
                {
                    "season_number": season_number,
                    "episode_number": number,
                    "position": len(rows),
                    "title": _text(episode.get("title"), 200) or None,
                    "runtime_minutes": _clamp_int(episode.get("runtime"), 0, 1000, 0),
                    "video_url": _link(episode.get("video_url")),
                    "dub_url": _link(episode.get("dub_url")),
                    "subtitle_url": _subtitle_ref(episode.get("subtitle_url")),
                    "anime_watch_id": _anime_id(episode.get("anime_watch_id")),
                }
            )
            if len(rows) > MAX_EPISODES:
                raise ValueError("err.episode_limit")
    return rows


_EP_CODE_RE = re.compile(r"^(S\d{2}E\d{2})\b")


def sync_active_subtitle(room: WatchRoom) -> bool:
    """If the room is playing one of its episodes, take that episode's subtitle (or none).

    Matches by video_url, dub_url, or the leading SxxExx code in video_title (so
    dynamically resolved anime episodes also stay in sync).

    Returns True when the room's subtitle changed, so the caller can broadcast it.
    """
    if not room.video_url and not room.video_title:
        return False
    episode = None
    if room.video_url:
        episode = RoomEpisode.query.filter_by(room_id=room.id, video_url=room.video_url).first()
        if episode is None:
            episode = RoomEpisode.query.filter_by(room_id=room.id, dub_url=room.video_url).first()
    if episode is None and room.video_title:
        match = _EP_CODE_RE.match(room.video_title.strip())
        if match:
            code = match.group(1)
            season_num = int(code[1:3])
            ep_num = int(code[4:6])
            episode = RoomEpisode.query.filter_by(
                room_id=room.id, season_number=season_num, episode_number=ep_num
            ).first()
    if episode is None:
        return False
    new_subtitle = episode.subtitle_url or None
    if room.subtitle_url == new_subtitle:
        return False
    room.subtitle_url = new_subtitle
    db.session.commit()
    return True


def store_episodes(room: WatchRoom, rows: list[dict]) -> None:
    RoomEpisode.query.filter_by(room_id=room.id).delete()
    for row in rows:
        db.session.add(RoomEpisode(room_id=room.id, **row))
    db.session.commit()


def serialize_seasons(room: WatchRoom) -> list[dict]:
    episodes = RoomEpisode.query.filter_by(room_id=room.id).order_by(RoomEpisode.position).all()
    grouped: dict[int, list[RoomEpisode]] = {}
    for episode in episodes:
        grouped.setdefault(episode.season_number, []).append(episode)
    return [
        {
            "number": number,
            "episodes": [
                {
                    "id": e.id,
                    "number": e.episode_number,
                    "episode_number": e.episode_number,
                    "season_number": e.season_number,
                    "title": e.title or "",
                    "runtime": e.runtime_minutes,
                    "video_url": e.video_url or "",
                    "dub_url": e.dub_url or "",
                    "subtitle_url": e.subtitle_url or "",
                    "anime_watch_id": e.anime_watch_id or "",
                }
                for e in grouped[number]
            ],
        }
        for number in sorted(grouped)
    ]


def _resolve_anime(watch_id: str, episode_number: int, version: str = "main") -> str:
    match = ANI_REF_RE.match(watch_id or "")
    if not match:
        raise ValueError("err.anime_no_streams")
    anilist_id = int(match.group(1))
    ep = int(match.group(2)) or episode_number
    base = current_app.config["ANIFLOW_BASE_URL"]
    try:
        response = requests.get(
            f"{base}/api/anime/play",
            params={"anilistId": anilist_id, "episode": ep, "audio": "en" if version == "dub" else "jp"},
            timeout=(5, 45),
            headers={"Accept": "application/json", "User-Agent": "BAXFILM/1.0"},
        )
    except requests.RequestException as exc:
        raise ValueError("err.anime_unreachable") from exc
    if response.status_code >= 500:
        raise ValueError("err.anime_upstream")
    if response.status_code >= 400:
        raise ValueError("err.anime_no_streams")
    try:
        data = response.json()
    except ValueError as exc:
        raise ValueError("err.anime_bad_response") from exc
    if not isinstance(data, dict) or data.get("success") is False:
        raise ValueError("err.anime_no_streams")
    path = (data.get("fullM3u8Endpoint") or data.get("m3u8Endpoint") or
            data.get("streamUrl") or data.get("m3u8") or data.get("url") or "")
    if not isinstance(path, str) or not path:
        raise ValueError("err.anime_no_streams")
    return path if path.startswith(("https://", "http://")) else base + "/" + path.lstrip("/")


def play_episode(room: WatchRoom, episode: RoomEpisode, version: str = "main") -> None:
    subtitle = episode.subtitle_url
    if version == "dub" and episode.dub_url:
        url = episode.dub_url
    elif episode.video_url:
        url = episode.video_url
    elif episode.anime_watch_id:
        url = _resolve_anime(episode.anime_watch_id, episode.episode_number, version)
    else:
        raise ValueError("err.episode_no_video")
    title = f"{episode.code} · {episode.title}" if episode.title else episode.code
    room_service.set_video(room, "url", url, title, subtitle)


def start_first(room: WatchRoom, rows: list[dict]) -> None:
    """After a wizard creates a room, start the first playable episode."""
    first = next((row for row in rows if row.get("video_url") or row.get("anime_watch_id")), None)
    if first is None:
        return
    episode = RoomEpisode.query.filter_by(
        room_id=room.id, season_number=first["season_number"], episode_number=first["episode_number"]
    ).first()
    if episode is not None:
        try:
            play_episode(room, episode)
        except ValueError:
            # Stream resolution can fail transiently; room still opens with the episode list.
            pass
