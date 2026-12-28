"""TEST-ONLY runner. Stubs the remote AniList/Hiyori upstreams with canned data so the anime
pages can be rendered and exercised offline. Never shipped with the project."""
import runpy, sys
sys.path.insert(0, ".")
import services.miruro_service as ms
BASE = "http://127.0.0.1:5000"
IMG = "https://anilist-stub.invalid/testposters"  # served to the browser by Playwright routing (test only)
TITLES = ["Test Anime Alpha","Test Anime Beta","Test Anime Gamma","Test Anime Delta","Test Anime Epsilon","Test Anime Zeta","Test Anime Eta","Test Anime Theta"]
GENRES = [["Action","Drama"],["Comedy"],["Fantasy","Adventure"],["Romance"],["Sci-Fi"],["Mystery","Thriller"],["Slice of Life"],["Sports"]]
def item(i, aid=None):
    aid = aid or i
    return {"id": aid, "title": {"romaji": TITLES[i-1], "english": TITLES[i-1], "native": None},
            "coverImage": {"extraLarge": f"{IMG}/p{i}.svg"}, "bannerImage": f"{IMG}/b{i}.svg",
            "format": "TV", "status": "RELEASING", "season": "WINTER", "seasonYear": 2026, "episodes": 12, "duration": 24,
            "averageScore": 60 + i*3, "genres": GENRES[i-1], "studios": {"nodes": [{"name": "Test Studio"}]},
            "description": f"<i>Test description</i> for {TITLES[i-1]}. Synthetic data for offline visual testing only.",
            "isAdult": False, "nextAiringEpisode": {"episode": 5, "airingAt": 1900000000} if i % 2 else None, "tags": [{"name": "Test"}]}
def fake_anilist(document, variables, ttl, label):
    if "Media(" in document or "Media (" in document:
        aid = int((variables or {}).get("id", 1))
        i = ((aid - 1) % 8) + 1
        return ({"Media": item(i, aid)}, False)
    page = {"media": [item(i) for i in range(1, 9)], "pageInfo": {"currentPage": 1, "perPage": 20, "total": 8, "hasNextPage": False}}
    # The home query aliases three pages (trending/popular/airing) besides the plain Page query.
    return ({"Page": page, "trending": page, "popular": page, "airing": page}, False)
def fake_get(path, params=None, ttl=None, read_timeout=None, base=None):
    if path.startswith("/episodes/"):
        aid = int(path.rsplit("/", 1)[1])
        eps = [{"number": n, "id": f"watch/testprov/{aid}/sub/ep{n}", "title": f"Episode {n}", "image": None,
                "airDate": "2026-01-%02d" % n, "duration": 1440, "filler": False} for n in range(1, 13)]
        return ({"providers": {"testprov": {"episodes": {"sub": eps, "dub": []}}}}, False)
    if path.startswith("/watch/"):
        return ({"streams": [{"url": f"{BASE}/media/videos/test.webm", "type": "mp4", "quality": "720p"}],
                 "subtitles": [{"file": f"{BASE}/media/subtitles/817ba01f340d4b93b06feefba32e9fd9.vtt", "label": "English"}]}, False)
    raise ms.MiruroError("err.anime_unreachable", 502)
_orig_https = ms._https
ms._https = lambda u: u if isinstance(u, str) and u.startswith(BASE + "/") else _orig_https(u)
ms._anilist_fetch = fake_anilist
ms._get = fake_get
ms.proxy_url = lambda u: u          # play the local stream directly (the proxy is a real server feature, tested separately)
ms._episodes_hiyori_orig = ms._episodes_hiyori
ms.watch_orig = ms.watch
runpy.run_path("main.py", run_name="__main__")
