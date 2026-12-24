"""Decide which moments are worth clipping.

The model judges; code enforces. The transcript is given to the model as
numbered sentences and it answers with sentence numbers, so a clip can never
start or stop mid-sentence and timestamps can't be invented. The model rates
each moment on six criteria, but the final score, the minimum bars, clip
length, overlap and variety are all computed here.
"""
import json
import re

from .config import SETTINGS, WORK, env, read_json, write_json

CFG = SETTINGS["clips"]
WEIGHTS = {"hook": 0.25, "value": 0.20, "standalone": 0.15, "emotion": 0.15, "quotable": 0.15, "payoff": 0.10}
MINIMUMS = {"hook": 6, "standalone": 7, "payoff": 6}  # one weak spot here kills a clip
WINDOW_SECONDS, OVERLAP_SECONDS = 1200, 90
HOOK_TEXT_MAX, TITLE_MAX = 45, 80

PROMPT = """You choose clips for Inspirefy, a motivational channel on YouTube Shorts and Instagram Reels.
The audience is scrolling, often on mute, and stops for a line that feels like it was said to them.
Find the moments in this transcript that could change how someone acts or thinks today.

SOURCE: {title} ({channel})

WHAT TO LOOK FOR
- quote (5-15s): one complete line strong enough to screenshot
- lesson (15-35s): one clear idea, principle or instruction, with its reasoning
- story (30-60s): a struggle, a turning point, and what it taught

RATE EACH MOMENT 0-10. Be harsh: 5 is ordinary, 8 is rare, most videos have only a few good moments.
- hook: would the FIRST sentence alone stop a stranger scrolling? A bold claim, hard truth, question or "you" statement. Greetings, "so", "and then" score low.
- value: does it give the viewer something to do, or a new way to see their life? Generic "believe in yourself" scores 4 or less.
- standalone: does it make full sense without the rest of the video? Unexplained "he", "that", "as I said" score low.
- emotion: conviction, vulnerability or intensity in what is said.
- quotable: does it contain a line people would save or send to a friend?
- payoff: does the LAST sentence land, instead of trailing off into the next topic?

NEVER PICK
- sponsor reads, course or book selling, "subscribe", intros, outros, audience housekeeping
- anything that needs the picture to make sense
- medical, financial or legal advice; insults or hate toward a group; partisan politics
- a passage that changes the speaker's meaning once cut from its context

HOW TO CUT
- Start on the strongest sentence, not on the wind-up before it. End right after the payoff.
- Length must be {min_s}-{max_s} seconds. Use the times shown to check.
- Choose different ideas, not one idea repeated. Return up to {count}, fewer if fewer deserve it.

WRITE FOR EACH
- hook_text: at most {hook_max} characters, shown on screen for the first seconds. Create curiosity; never misquote the speaker.
- title: at most {title_max} characters, plain and specific, no hashtags.
- speaker: only if the source title or transcript makes it certain, otherwise "".
- theme: one or two words, such as discipline, failure, purpose, confidence.
- reason: one sentence on why it works.

Reply with JSON only:
{{"clips":[{{"first":12,"last":15,"type":"quote|lesson|story","theme":"","speaker":"","hook_text":"","title":"","reason":"","ratings":{{"hook":0,"value":0,"standalone":0,"emotion":0,"quotable":0,"payoff":0}}}}]}}

TRANSCRIPT (each line: [number] start-end seconds, sentence)
{transcript}
"""


def build_sentences(words: list) -> list:
    """Group words into sentences on punctuation or a clear pause."""
    out, cur = [], []

    def flush():
        if cur:
            out.append({"id": len(out), "start": cur[0]["start"], "end": cur[-1]["end"],
                        "text": " ".join(w["word"] for w in cur)})
            cur.clear()

    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 0
        ended = re.search(r"[.?!…।][\"'”’)]*$", w["word"]) and not re.fullmatch(r"(Mr|Mrs|Ms|Dr|St|vs)\.", w["word"])
        if ended or gap > 1.2 or (len(cur) >= 30 and gap > 0.4):
            flush()
    flush()
    return out


def windows(sentences: list, size: float = WINDOW_SECONDS) -> list:
    """Overlapping slices, so a long podcast gets even attention throughout."""
    if not sentences or sentences[-1]["end"] <= size * 1.5:
        return [sentences] if sentences else []
    out, start = [], 0.0
    while start < sentences[-1]["end"]:
        part = [s for s in sentences if start <= s["start"] < start + size]
        if part:
            out.append(part)
        if start + size >= sentences[-1]["end"]:
            break
        start += size - OVERLAP_SECONDS
    return out


def build_prompt(sentences: list, meta: dict) -> str:
    lines = "\n".join(f"[{s['id']}] {s['start']:.1f}-{s['end']:.1f} {s['text']}" for s in sentences)
    return PROMPT.format(
        title=meta.get("title", ""), channel=meta.get("channel", ""), transcript=lines,
        count=CFG["count"] * 2, min_s=CFG["min_seconds"], max_s=CFG["max_seconds"],
        hook_max=HOOK_TEXT_MAX, title_max=TITLE_MAX,
    )


def parse_reply(text: str) -> list:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    data = json.loads(text[text.find("{"):text.rfind("}") + 1])
    clips = data.get("clips")
    if not isinstance(clips, list):
        raise ValueError('reply has no "clips" list')
    return clips


def judge(raw: dict, sentences: list):
    """Return (clip, None) if it passes every rule, else (None, reason)."""
    try:
        first, last = int(raw["first"]), int(raw["last"])
        ratings = {k: max(0.0, min(10.0, float(raw["ratings"][k]))) for k in WEIGHTS}
    except (KeyError, TypeError, ValueError):
        return None, "incomplete answer"
    if not 0 <= first <= last < len(sentences):
        return None, "sentence numbers out of range"

    # A little air at each side, without touching the neighbouring sentences.
    start = sentences[first]["start"] - 0.12
    if first:
        start = max(start, min(sentences[first - 1]["end"], sentences[first]["start"]))
    end = sentences[last]["end"] + 0.35
    if last + 1 < len(sentences):
        end = min(end, max(sentences[last + 1]["start"], sentences[last]["end"]))
    start = max(0.0, start)
    seconds = end - start
    if not CFG["min_seconds"] <= seconds <= CFG["max_seconds"]:
        return None, f"{seconds:.0f}s is outside {CFG['min_seconds']}-{CFG['max_seconds']}s"
    for key, bar in MINIMUMS.items():
        if ratings[key] < bar:
            return None, f"{key} {ratings[key]:g} is below {bar}"
    score = round(sum(ratings[k] * w for k, w in WEIGHTS.items()) * 10, 1)
    if score < CFG["min_score"]:
        return None, f"score {score} is below {CFG['min_score']}"

    hook, title = str(raw.get("hook_text") or "").strip(), str(raw.get("title") or "").strip()
    if not title or not hook:
        return None, "missing title or hook_text"
    if len(hook) > HOOK_TEXT_MAX or len(title) > TITLE_MAX:
        return None, "title or hook_text too long"
    return {
        "start": round(start, 2), "end": round(end, 2), "seconds": round(seconds, 1), "score": score,
        "type": str(raw.get("type") or ""), "theme": str(raw.get("theme") or "").strip().lower(),
        "speaker": str(raw.get("speaker") or "").strip(), "hook_text": hook, "title": title,
        "reason": str(raw.get("reason") or ""), "ratings": ratings,
        "text": " ".join(s["text"] for s in sentences[first:last + 1]),
    }, None


def choose(raw_clips: list, sentences: list) -> tuple:
    """Apply the rules, then keep the best non-overlapping, varied set."""
    passed, rejected = [], []
    for raw in raw_clips:
        clip, why = judge(raw, sentences) if isinstance(raw, dict) else (None, "incomplete answer")
        if clip:
            passed.append(clip)
        else:
            rejected.append({"title": raw.get("title", "?") if isinstance(raw, dict) else "?", "why": why})
    kept, themes = [], {}
    for c in sorted(passed, key=lambda c: -c["score"]):
        if any(c["start"] < k["end"] and k["start"] < c["end"] for k in kept):
            why = "overlaps a stronger clip"
        elif c["theme"] and themes.get(c["theme"], 0) >= CFG["max_per_theme"]:
            why = f"already have {CFG['max_per_theme']} on {c['theme']}"
        elif len(kept) >= CFG["count"]:
            why = "enough stronger clips"
        else:
            kept.append(c)
            themes[c["theme"]] = themes.get(c["theme"], 0) + 1
            continue
        rejected.append({"title": c["title"], "why": why})
    return kept, rejected


def _ask(prompt: str, provider: str) -> str:
    if provider == "gemini":
        from google import genai
        client = genai.Client(api_key=env("GEMINI_API_KEY"))
        r = client.models.generate_content(
            model=env("GEMINI_MODEL", "gemini-2.5-flash"), contents=prompt,
            config={"temperature": 0.2, "response_mime_type": "application/json"},
        )
        return r.text or ""
    if provider == "openai":
        from openai import OpenAI
        r = OpenAI(api_key=env("OPENAI_API_KEY")).chat.completions.create(
            model=env("OPENAI_MODEL", "gpt-4o-mini"), messages=[{"role": "user", "content": prompt}],
        )
        return r.choices[0].message.content or ""
    raise ValueError(f"unknown LLM_PROVIDER {provider!r}: use manual, gemini or openai")


def pick(vid: str, words: list) -> list:
    """Manual mode writes prompt.txt and expects reply.json; API modes do both."""
    folder = WORK / vid
    meta = read_json(folder / "meta.json")
    sentences = build_sentences(words)
    provider = env("LLM_PROVIDER", "manual").lower()
    reply = folder / "reply.json"
    if provider == "manual":
        if not reply.exists():
            (folder / "prompt.txt").write_text(build_prompt(sentences, meta), encoding="utf-8")
            print(f"[pick] read:  {folder / 'prompt.txt'}\n[pick] write the JSON answer to: {reply}\n"
                  f"[pick] then run this command again")
            return []
        raw = parse_reply(reply.read_text(encoding="utf-8"))
    else:
        raw = []
        for part in windows(sentences):
            raw += parse_reply(_ask(build_prompt(part, meta), provider))
        write_json(reply, {"clips": raw})
    kept, rejected = choose(raw, sentences)
    write_json(folder / "picks.json", kept)
    for c in kept:
        print(f"[pick] KEEP {c['score']:5.1f}  {c['seconds']:4.1f}s  {c['title']}")
    for r in rejected:
        print(f"[pick] drop  {r['title']}: {r['why']}")
    return kept
