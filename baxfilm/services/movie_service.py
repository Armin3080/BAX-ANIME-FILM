"""Movie catalogue service.

* Ships a local SAMPLE catalogue with original, fictional titles (no real movie data).
* Renders generated SVG posters so no external images are needed.
  Synced entries are metadata only: they never get a playable video source.
"""
from __future__ import annotations

import logging
import urllib.error
import urllib.parse
from xml.sax.saxutils import escape

from flask import url_for
from sqlalchemy import or_

from extensions import db
from models import Movie

log = logging.getLogger("bozfilm.movies")

GENRE_KEYS = (
    "sci-fi",
    "drama",
    "thriller",
    "comedy",
    "animation",
    "adventure",
    "romance",
    "mystery",
    "action",
    "family",
    "crime",
)

SAMPLE_CATALOG = [
    {
        "title": "Neon Meridian", "title_fa": "مریدیان نئون", "year": 2031, "genres": "sci-fi,thriller",
        "rating": 8.1, "duration_minutes": 118, "director": "Sample Catalogue",
        "synopsis": "In a city where memories are traded like currency, a courier discovers a map hidden inside her own mind.",
        "synopsis_fa": "در شهری که خاطره‌ها مانند پول مبادله می‌شوند، یک پیک درمی‌یابد که نقشه‌ای در ذهن خودش پنهان شده است.",
        "color_a": "#7c3aed", "color_b": "#22d3ee", "view_count": 980,
    },
    {
        "title": "The Last Signal", "title_fa": "آخرین سیگنال", "year": 2028, "genres": "sci-fi,drama",
        "rating": 7.6, "duration_minutes": 104, "director": "Sample Catalogue",
        "synopsis": "A lonely radio operator at a polar station picks up a voice that has been silent for forty years.",
        "synopsis_fa": "یک اپراتور رادیو تنها در یک ایستگاه قطبی، صدایی را دریافت می‌کند که چهل سال خاموش بوده است.",
        "color_a": "#1e3a8a", "color_b": "#38bdf8", "view_count": 870,
    },
    {
        "title": "Orbit Nine", "title_fa": "مدار نه", "year": 2029, "genres": "adventure,sci-fi",
        "rating": 7.2, "duration_minutes": 112, "director": "Sample Catalogue",
        "synopsis": "A salvage crew takes an unlicensed shuttle to a derelict station that should not be orbiting at all.",
        "synopsis_fa": "یک تیم بازیابی با شاتلی غیرمجاز به سمت ایستگاهی متروکه می‌رود که اصلاً نباید در مدار باشد.",
        "color_a": "#0f766e", "color_b": "#a3e635", "view_count": 760,
    },
    {
        "title": "Velvet Circuit", "title_fa": "مدار مخملی", "year": 2026, "genres": "thriller,crime",
        "rating": 7.9, "duration_minutes": 97, "director": "Sample Catalogue",
        "synopsis": "A jazz singer becomes the only witness to a theft that never officially happened.",
        "synopsis_fa": "یک خواننده جاز تنها شاهد سرقتی می‌شود که رسماً هرگز رخ نداده است.",
        "color_a": "#7e22ce", "color_b": "#f472b6", "view_count": 690,
    },
    {
        "title": "Ashes of Lantern Bay", "title_fa": "خاکستر خلیج فانوس", "year": 2024, "genres": "drama",
        "rating": 8.0, "duration_minutes": 126, "director": "Sample Catalogue",
        "synopsis": "Three generations of a fishing family gather for one last season before their harbour is sold.",
        "synopsis_fa": "سه نسل از یک خانواده ماهیگیر برای آخرین فصل پیش از فروش بندرشان دور هم جمع می‌شوند.",
        "color_a": "#92400e", "color_b": "#fbbf24", "view_count": 540,
    },
    {
        "title": "Midnight Protocol", "title_fa": "پروتکل نیمه‌شب", "year": 2030, "genres": "action,thriller",
        "rating": 6.9, "duration_minutes": 109, "director": "Sample Catalogue",
        "synopsis": "An analyst has twelve hours to stop a system she built before anyone realised it could think.",
        "synopsis_fa": "یک تحلیلگر دوازده ساعت فرصت دارد تا سیستمی را که خودش ساخته متوقف کند.",
        "color_a": "#111827", "color_b": "#3b82f6", "view_count": 880,
    },
    {
        "title": "Paper Kites", "title_fa": "بادبادک‌های کاغذی", "year": 2023, "genres": "animation,family",
        "rating": 7.4, "duration_minutes": 88, "director": "Sample Catalogue",
        "synopsis": "Two siblings build a kite that carries them over a city made entirely of folded paper.",
        "synopsis_fa": "دو برادر و خواهر بادبادکی می‌سازند که آن‌ها را بر فراز شهری از کاغذ تاخورده می‌برد.",
        "color_a": "#f59e0b", "color_b": "#ec4899", "view_count": 1010,
    },
    {
        "title": "Solar Dunes", "title_fa": "تپه‌های خورشیدی", "year": 2027, "genres": "adventure,drama",
        "rating": 7.0, "duration_minutes": 121, "director": "Sample Catalogue",
        "synopsis": "A surveyor crosses a desert of glowing sand to deliver a message that changes a village's future.",
        "synopsis_fa": "یک نقشه‌بردار از کویری از ماسه‌های درخشان می‌گذرد تا پیامی را برساند که آینده روستایی را تغییر می‌دهد.",
        "color_a": "#ea580c", "color_b": "#fde047", "view_count": 430,
    },
    {
        "title": "Quiet Harbor", "title_fa": "بندر آرام", "year": 2025, "genres": "romance,drama",
        "rating": 7.8, "duration_minutes": 101, "director": "Sample Catalogue",
        "synopsis": "Two strangers stranded by a storm in a seaside town discover they have been writing to each other for years.",
        "synopsis_fa": "دو غریبه که طوفان آن‌ها را در شهری ساحلی گرفتار کرده، درمی‌یابند سال‌هاست برای یکدیگر نامه می‌نویسند.",
        "color_a": "#0ea5e9", "color_b": "#a78bfa", "view_count": 610,
    },
    {
        "title": "Laughing Rooftops", "title_fa": "پشت‌بام‌های خنده", "year": 2022, "genres": "comedy",
        "rating": 7.1, "duration_minutes": 92, "director": "Sample Catalogue",
        "synopsis": "A failed magician and a rooftop pigeon-keeper compete for the affection of an entire neighbourhood.",
        "synopsis_fa": "یک شعبده‌باز ناموفق و یک کبوترباز پشت‌بام برای جلب محبت یک محله رقابت می‌کنند.",
        "color_a": "#f97316", "color_b": "#facc15", "view_count": 395,
    },
    {
        "title": "Glass Cathedral", "title_fa": "کلیسای شیشه‌ای", "year": 2029, "genres": "mystery",
        "rating": 8.3, "duration_minutes": 115, "director": "Sample Catalogue",
        "synopsis": "An architect restoring a glass cathedral finds blueprints drawn a century before it was built.",
        "synopsis_fa": "معماری که کلیسای شیشه‌ای را بازسازی می‌کند، نقشه‌هایی می‌یابد که یک قرن پیش از ساختش کشیده شده‌اند.",
        "color_a": "#334155", "color_b": "#67e8f9", "view_count": 720,
    },
    {
        "title": "Iron Lullaby", "title_fa": "لالایی آهنین", "year": 2031, "genres": "thriller,mystery",
        "rating": 6.8, "duration_minutes": 99, "director": "Sample Catalogue",
        "synopsis": "A night-shift nurse in an automated hospital begins hearing a melody the machines were never meant to know.",
        "synopsis_fa": "یک پرستار شب در بیمارستانی خودکار شروع به شنیدن ملودی‌ای می‌کند که ماشین‌ها قرار نبود آن را بشناسند.",
        "color_a": "#1f2937", "color_b": "#c084fc", "view_count": 300,
    },
]


def seed_sample_movies() -> int:
    if Movie.query.count() > 0:
        return 0
    for index, item in enumerate(SAMPLE_CATALOG):
        db.session.add(Movie(is_sample=True, is_featured=(index == 0), is_published=True, **item))
    db.session.flush()
    return len(SAMPLE_CATALOG)


def catalog_query(q: str | None = None, genre: str | None = None, sort: str = "recent"):
    query = Movie.query.filter_by(is_published=True)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(Movie.title.ilike(like), Movie.title_fa.ilike(like), Movie.director.ilike(like), Movie.genres.ilike(like))
        )
    if genre:
        query = query.filter(Movie.genres.ilike(f"%{genre}%"))
    if sort == "popular":
        query = query.order_by(Movie.view_count.desc(), Movie.id.desc())
    elif sort == "rating":
        query = query.order_by(Movie.rating.desc(), Movie.id.desc())
    elif sort == "title":
        query = query.order_by(Movie.title.asc())
    else:
        query = query.order_by(Movie.created_at.desc(), Movie.id.desc())
    return query


def featured_movie() -> Movie | None:
    return (
        Movie.query.filter_by(is_published=True, is_featured=True).order_by(Movie.id.desc()).first()
        or Movie.query.filter_by(is_published=True).order_by(Movie.view_count.desc()).first()
    )


def popular_movies(limit: int = 8) -> list[Movie]:
    return Movie.query.filter_by(is_published=True).order_by(Movie.view_count.desc(), Movie.id.desc()).limit(limit).all()


def recent_movies(limit: int = 8) -> list[Movie]:
    return Movie.query.filter_by(is_published=True).order_by(Movie.created_at.desc(), Movie.id.desc()).limit(limit).all()


def similar_movies(movie: Movie, limit: int = 4) -> list[Movie]:
    if not movie.primary_genre:
        return []
    return (
        Movie.query.filter(Movie.id != movie.id, Movie.is_published.is_(True), Movie.genres.ilike(f"%{movie.primary_genre}%"))
        .limit(limit)
        .all()
    )


def poster_url_for(movie: Movie, wide: bool = False) -> str:
    if movie.poster_url:
        return movie.poster_url
    if wide:
        return url_for("main.poster", movie_id=movie.id, wide=1)
    return url_for("main.poster", movie_id=movie.id)


def _wrap_title(title: str, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in (title or "").split():
        candidate = f"{current} {word}".strip()
        if len(candidate) > width and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines[:3] or [""]


def render_poster_svg(movie: Movie, wide: bool = False, lang: str = "en") -> str:
    """Generate a cinematic SVG poster locally (no external image needed)."""
    width, height = (1600, 900) if wide else (600, 900)
    size = 112 if wide else 60
    lines = _wrap_title(movie.title_for(lang) or movie.title, 24 if wide else 13)
    line_gap = int(size * 1.15)
    first_y = int(height / 2 - (len(lines) - 1) * line_gap / 2 + size * 0.3)
    title_nodes = "".join(
        f'<text x="{width / 2}" y="{first_y + i * line_gap}" text-anchor="middle" font-size="{size}" '
        f'font-weight="700" fill="#ffffff" font-family="Vazirmatn, Tahoma, Arial, sans-serif">{escape(line)}</text>'
        for i, line in enumerate(lines)
    )
    genre_text = escape(" · ".join(movie.genre_list[:2]).upper())
    meta_text = escape(f"{movie.year or ''}  {('SAMPLE' if movie.is_sample else '')}".strip())
    strip_count = 9 if not wide else 16
    strips = "".join(
        f'<rect x="{(i * width / strip_count) + 6:.1f}" y="0" width="{width / strip_count - 12:.1f}" height="{height}" '
        f'fill="#ffffff" fill-opacity="0.035"/>'
        for i in range(strip_count)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        "<defs>"
        f'<linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{escape(movie.color_a)}"/>'
        f'<stop offset="1" stop-color="{escape(movie.color_b)}"/></linearGradient>'
        '<radialGradient id="r" cx="30%" cy="20%" r="75%"><stop offset="0" stop-color="#ffffff" stop-opacity=".32"/>'
        '<stop offset="1" stop-color="#000000" stop-opacity="0"/></radialGradient>'
        '<linearGradient id="v" x1="0" y1="0" x2="0" y2="1"><stop offset="0.5" stop-color="#000" stop-opacity="0"/>'
        '<stop offset="1" stop-color="#03040b" stop-opacity=".9"/></linearGradient>'
        "</defs>"
        f'<rect width="{width}" height="{height}" fill="url(#g)"/>'
        f'<rect width="{width}" height="{height}" fill="url(#r)"/>'
        f"{strips}"
        f'<rect width="{width}" height="{height}" fill="url(#v)"/>'
        f'<text x="{width / 2}" y="{size * 1.2:.0f}" text-anchor="middle" font-size="{int(size * 0.32)}" '
        'fill="#ffffff" fill-opacity=".8" letter-spacing="6" font-family="Arial, sans-serif">BAXFILM</text>'
        f"{title_nodes}"
        f'<text x="{width / 2}" y="{height - 90}" text-anchor="middle" font-size="{int(size * 0.3)}" '
        f'fill="#ffffff" fill-opacity=".85" letter-spacing="3" font-family="Arial, sans-serif">{genre_text}</text>'
        f'<text x="{width / 2}" y="{height - 46}" text-anchor="middle" font-size="{int(size * 0.26)}" '
        f'fill="#22d3ee" letter-spacing="3" font-family="Arial, sans-serif">{meta_text}</text>'
        "</svg>"
    )
