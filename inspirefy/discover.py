"""Find long-form motivational videos on YouTube and rank them as clip sources.

Unlike a news niche, motivation is evergreen: a five-year-old speech clips as
well as yesterday's. So there is no "last 24 hours" filter; ranking rewards
proven reach and audience response instead.
"""
import math
import re
from datetime import datetime, timezone

from .config import DATA, SETTINGS, WORK, write_json

CFG = SETTINGS["discovery"]
WEIGHTS = {"reach": 0.35, "engagement": 0.30, "breakout": 0.20, "momentum": 0.15}
BLOCKED_CATEGORIES = {"10", "20"}  # Music, Gaming

RELEVANT = re.compile(
    r"motivat|inspir|mindset|disciplin|success|life (advice|lesson)|speech|commencement|"
    r"self[- ]?(improvement|confidence|belief|help)|purpose|habit|procrastinat|never give up|"
    r"hard work|overcom|resilien|wisdom|stoic|mental(ly)? tough|\bted\b|tedx|"
    r"goggins|rohn|les brown|eric thomas|sinek|mcraven|jocko|robbins|naval",
    re.IGNORECASE,
)
# Things that match motivational searches but contain no clippable speech.
UNWANTED = re.compile(
    r"#shorts|\b(music|playlist|instrumental|lo-?fi|song|lyrics?|ringtone|whatsapp status|"
    r"background|sleep|subliminal|affirmations?|hypnosis|meditation|trailer|reaction|parody)\b",
    re.IGNORECASE,
)


def parse_duration(value: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value or "")
    if not m:
        return 0
    d, h, mi, s = (int(g or 0) for g in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def todays_queries(queries: list, count: int, day: int) -> list:
    """Rotate through the list so each day searches different ground."""
    count = min(count, len(queries))
    start = (day * count) % len(queries)
    return [queries[(start + i) % len(queries)] for i in range(count)]


def is_usable(v: dict) -> bool:
    text = " ".join([v["title"], v["description"][:500], " ".join(v["tags"])])
    return (
        CFG["min_minutes"] * 60 <= v["seconds"] <= CFG["max_minutes"] * 60
        and v["views"] >= CFG["min_views"]
        and v["category"] not in BLOCKED_CATEGORIES
        and bool(RELEVANT.search(text))
        and not UNWANTED.search(v["title"])
        and _language_ok(v)
    )


def _language_ok(v: dict) -> bool:
    want = CFG["language"]
    if not want:
        return True
    if v["language"]:
        return v["language"].lower().startswith(want)
    from langdetect import DetectorFactory, detect
    from langdetect.lang_detect_exception import LangDetectException
    DetectorFactory.seed = 0
    try:
        # Titles alone are too short to detect reliably.
        return detect(f"{v['title']} {v['description'][:300]}") == want
    except LangDetectException:
        return True


def rank(videos: list, now: datetime) -> list:
    if not videos:
        return []
    raw = {k: [] for k in WEIGHTS}
    for v in videos:
        published = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
        days = max((now - published).days, 1)
        raw["reach"].append(math.log10(max(v["views"], 1)))
        raw["engagement"].append((v["likes"] + 2 * v["comments"]) / max(v["views"], 1))
        raw["breakout"].append(math.log10(1 + v["views"] / max(v["subscribers"], 1000)))
        raw["momentum"].append(math.log10(1 + v["views"] / days))
    for v in videos:
        v["score"] = 0.0
    for key, values in raw.items():
        lo, hi = min(values), max(values)
        for v, x in zip(videos, values):
            v["score"] += WEIGHTS[key] * (50.0 if hi <= lo else (x - lo) / (hi - lo) * 100)
    out, per_channel = [], {}
    for v in sorted(videos, key=lambda v: -v["score"]):
        n = per_channel.get(v["channel_id"], 0)
        if n < CFG["max_per_channel"]:
            per_channel[v["channel_id"]] = n + 1
            v["score"] = round(v["score"], 1)
            out.append(v)
    return out


def _chunks(items: list, size: int = 50):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def discover(queries=None, creative_commons: bool = False) -> list:
    from .youtube import client
    yt = client()
    now = datetime.now(timezone.utc)
    queries = queries or todays_queries(CFG["queries"], CFG["queries_per_run"], now.toordinal())

    # search.list is capped at 100 calls/day per Google project: 2 per query here.
    ids = set()
    for q in queries:
        for order in ("relevance", "viewCount"):
            params = dict(part="snippet", q=q, type="video", order=order, maxResults=CFG["results_per_query"])
            if CFG["language"]:
                params["relevanceLanguage"] = CFG["language"]
            if creative_commons:
                params["videoLicense"] = "creativeCommon"
            for item in yt.search().list(**params).execute().get("items", []):
                ids.add(item["id"]["videoId"])
    used = {p.name for p in WORK.iterdir()} if WORK.exists() else set()
    ids = sorted(ids - used)
    print(f"[discover] {len(queries)} queries, {len(ids)} new candidates")

    videos = []
    for batch in _chunks(ids):
        resp = yt.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(batch)).execute()
        for it in resp.get("items", []):
            s, st = it["snippet"], it.get("statistics", {})
            videos.append({
                "video_id": it["id"], "url": f"https://www.youtube.com/watch?v={it['id']}",
                "title": s["title"], "description": s.get("description", ""), "tags": s.get("tags", []),
                "channel": s["channelTitle"], "channel_id": s["channelId"], "category": s.get("categoryId", ""),
                "published_at": s["publishedAt"],
                "language": s.get("defaultAudioLanguage") or s.get("defaultLanguage") or "",
                "seconds": parse_duration(it.get("contentDetails", {}).get("duration", "")),
                "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
                "license": it.get("status", {}).get("license", "youtube"), "subscribers": 0,
            })
    videos = [v for v in videos if is_usable(v)]

    subs = {}
    for batch in _chunks(sorted({v["channel_id"] for v in videos})):
        for it in yt.channels().list(part="statistics", id=",".join(batch)).execute().get("items", []):
            subs[it["id"]] = int(it["statistics"].get("subscriberCount", 0))
    for v in videos:
        v["subscribers"] = subs.get(v["channel_id"], 0)

    ranked = rank(videos, now)
    out = DATA / f"discovery_{now:%Y-%m-%d}.json"
    write_json(out, ranked)
    for i, v in enumerate(ranked[:10], 1):
        lic = "Creative Commons" if v["license"] == "creativeCommon" else "standard licence"
        print(f"\n#{i}  {v['score']}  {v['title']}\n     {v['channel']} | {v['views']:,} views | "
              f"{v['seconds'] // 60} min | {lic}\n     {v['url']}")
    print(f"\n[discover] {len(ranked)} ranked -> {out}")
    return ranked
