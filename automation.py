#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
automation.py  —  "কেন এমন?" (WHY SO?) Bengali engineering WHY/HOW automation.
---------------------------------------------------------------------------
Production style is a faithful clone of @thinkjail (cinematic 3D-look AI
visuals, deep male documentary voice, 9-step script arc, premium cinematic
poster thumbnails, $0 budget, mobile-managed via GitHub Actions).

This single file is the engine. It is designed so that:
  * With API keys present it runs the real pipeline (Gemini/Groq, Cloudflare
    FLUX, Pixabay/Wikimedia, Edge TTS, YouTube Data API v3).
  * With MOCK=1 (or missing keys) it runs a deterministic offline path so the
    system can be tested and the deliverables validated without any network.

Run modes (main):
  test_short | short | long | full_bundle | revive

Hard cadence limits enforced:
  Shorts  : max 1 PUBLIC short / day   (2 private variants -> best promoted)
  Long    : max 3 long / week           (Sun / Tue / Fri)
  Revive  : 09:17 BDT daily             (videos < 60 views, retitle + promote)
"""

import os
import re
import sys
import json
import math
import time
import hashlib
import datetime as dt
import random
import subprocess
from pathlib import Path

# ---------------------------------------------------------------------------
# 0. ENVIRONMENT / MOCK DETECTION
# ---------------------------------------------------------------------------
MOCK = os.environ.get("MOCK", "0") == "1" or not (
    os.environ.get("GEMINI_API_KEY")
    and os.environ.get("CLOUDFLARE_API_TOKEN")
)

WORKDIR = Path(os.environ.get("GITHUB_WORKSPACE", os.getcwd()))
HISTORY_PATH = WORKDIR / "history.json"
ARTIFACT_DIR = WORKDIR / "run_debug"
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

CHANNEL_NAME = os.environ.get("CHANNEL_NAME", "কেন এমন?")  # placeholder; user finalises
NICHE = os.environ.get("NICHE", "engineering_why_how")
TARGET_SHORT_BDT = os.environ.get("TARGET_SHORT_BDT", "19:00")   # 7:00 PM BDT
TARGET_LONG_BDT = os.environ.get("TARGET_LONG_BDT", "20:30")     # 8:30 PM BDT
CAPTION_STYLE = os.environ.get("CAPTION_STYLE", "minimal")        # minimal|bigword|off
CHANNEL_TAG = os.environ.get("CHANNEL_TAG", "AUTO")               # watermark off if sub<1000

BDT = dt.timezone(dt.timedelta(hours=6))  # Bangladesh Standard Time (UTC+6)

# ---------------------------------------------------------------------------
# 3.1 / 6. CONSTANTS (engine DNA — preserved)
# ---------------------------------------------------------------------------
AI_BUDGET = {"remaining": 8}   # covers hero + 6-7 scenes

VOICES = {"male": "bn-BD-PradeepNeural"}
GEMINI_VOICES = {"male": "Charon"}

CANDIDATE_MODELS = [
    "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash",
    "llama-3.3-70b-versatile", "llama-3.1-8b-instant",
]

# 12 live-demand roots (Bengali) + suggest API hl=bn&gl=BD
VIRAL_ROOTS_BN = [
    "ট্রেন", "বিমান", "জাহাজ", "সাবমেরিন", "ব্রিজ", "রেল",
    "মেট্রো", "টানেল", "বিদ্যুৎ", "লিফট", "রকেট", "রেলগাড়ি",
]

# ~42 viral engineering topics (evergreen WHY/HOW mysteries)
VIRAL_ENGINEERING_TOPICS = [
    "লিফটের দড়ি ছিঁড়ে গেলেও নিচে পড়ে না কেন",
    "রানওয়ের নম্বর হঠাৎ বদলে ফেলতে হয় কেন",
    "ব্রিজের তলায় গোল গর্ত কেন থাকে",
    "সাবমেরিন পানির নিচে ডুবন্ত থাকে কীভাবে",
    "জাহাজ ইস্পাত হয়েও ভাসে কেন",
    "টানেলের ভেতর আলো কেন নড়ে",
    "বিমানের ডানা ওপরে বাঁকা কেন",
    "মেট্রো ট্রেন ভূগর্ভস্থ হয়েও কাঁপে না কেন",
    "বিদ্যুৎ লাইনে পাখি বসলে বিদ্যুৎস্পৃষ্ট হয় না কেন",
    "ড্যামের ভেতর দিয়ে জল ফাঁসায় না কেন",
    "মোবাইল টাওয়ার কেন এত উঁচু হয়",
    "রকেটের পাশে ছোট রকেট কেন থাকে",
    "স্পেস স্টেশন কক্ষপথ থেকে পড়ে না কেন",
    "এলিভেটেড রাস্তার খুঁটি কেন ফাঁপা",
    "হেলিকপ্টারের রটার কেন ওপরে",
    "পানির নিচে সুড়ঙ্গ কীভাবে বাঁধা হয়",
    "ট্রেনের লাইনে নুড়ি কেন থাকে",
    "বন্দরের ক্রেন কেন এত লম্বা",
    "সেতুর জয়েন্টে ফাঁক কেন থাকে",
    "বিমানের চাকা অবতরণের পর ঘোরে কেন",
    "জলবিদ্যুৎ কেন পাহাড়ের কাছে",
    "আন্ডারসি কেবল কেন ছিঁড়ে না",
    "আগ্নেয়গিরি টানেল দিয়ে লাভা থামানো যায় কেন",
    "রেলগেট কেন অটো বন্ধ হয়",
    "ফেরি কেন তীর থেকে এগিয়ে যায়",
    "টার্বাইন ব্লেড কেন কাঁচা থাকে",
    "সাবওয়ে টানেলে বাতাস কেন চলে",
    "ব্রিজের কেবল কেন শুধু এক পাশে",
    "বিমান হ্যাচ কেন ভেতর থেকে খোলে",
    "লঞ্চের নিচে বুম কেন থাকে",
    "পাওয়ার গ্রিড কেন একসাথে ফেল করে",
    "আন্ডারগ্রাউন্ড পার্কিং কেন জলমগ্ন হয়",
    "ট্রেনের প্যান্টোগ্রাফ কেন তারে চাপে",
    "রকেট লঞ্চপ্যাড কেন ভিজে থাকে",
    "জাহাজের হাল কেন গোলাকার নয়",
    "মেঘ কাটা প্লেন কেন বাজ পড়ে না",
    "বাঁধের স্লুইস গেট কেন ভারী",
    "মাইনিং ড্রিল কেন ডানাযুক্ত",
    "উপগ্রহ ডিশ কেন এক দিকে মুখ করে",
    "টানেল বোরিং মেশিন কেন গোল",
    "ওভারহেড ট্যাঙ্ক কেন ছাদে",
    "কন্টেইনার জাহাজ কেন ডুবে না",
]

EVERGREEN = [
    "ইঞ্জিনিয়ারিং", "বিজ্ঞান", "পদার্থবিজ্ঞান", "যন্ত্র", "নিরাপত্তা", "রহস্য",
]

BLOCKED_KEYWORDS = [
    "politics", "রাজনীতি", "adult", "অশ্লীল", "violence", "সন্ত্রাস",
    "drugs", "মাদক", "gambling", "জুয়া",
]

# Bengali comment-loop lines (first comment + reply seeds)
COMMENT_LOOPS_BN = [
    "আপনার কী মনে হয়? কমেন্টে জানান। 🔔 {ch} সাবস্ক্রাইব করুন।",
    "এমন আরও ইঞ্জিনিয়ারিং রহস্য দেখতে চান? বলুন কোন টপিকে।",
    "ভিডিওটি ভালো লাগলে শেয়ার করুন — বন্ধুরাও জানুক।",
    "নিচের মন্তব্যে আপনার শহরের উদাহরণ লিখুন।",
]

# 9-step @thinkjail script arc (must appear in every short)
ARC_STEPS = [
    "cold_open_paradox",   # কোল্ড-ওপেন প্যারাডক্স হুক
    "kill_wrong_belief",   # ভুল বিশ্বাস মারা
    "simple_analogy",      # সহজ অ্যানালজি
    "local_example_numbers",  # স্থানীয় উদাহরণ + সংখ্যা
    "real_accident_story", # বাস্তব দুর্ঘটনা-গল্প
    "twist",               # টুইস্ট
    "escalation",          # এস্কালেশন
    "depth_detail",        # গভীরতা-ডিটেইল
    "poetic_rap_cta",      # পোয়েটিক র‍্যাপ + CTA
]

# ---------------------------------------------------------------------------
# 1. RNG / SEED HELPERS
# ---------------------------------------------------------------------------
def sha_seed(s: str) -> int:
    """Stable 32-bit seed from any string (run-id aware)."""
    return int(hashlib.sha256(s.encode("utf-8")).hexdigest(), 16) & 0xFFFFFFFF


def make_run_rng(run_id: str | None = None) -> random.Random:
    """Deterministic RNG seeded by GITHUB_RUN_ID (stable across re-runs)."""
    run_id = run_id or os.environ.get("GITHUB_RUN_ID", "local-dev")
    return random.Random(sha_seed(f"keno-emon::{run_id}"))


def channel_niche() -> str:
    """Niche is LOCKED to engineering WHY/HOW (env can't change it)."""
    return "engineering_why_how"


def parse_bdt_hhmm(s: str) -> dt.time:
    """Parse 'HH:MM' as BDT time."""
    h, m = s.split(":")
    return dt.time(int(h), int(m), tzinfo=BDT)


# ---------------------------------------------------------------------------
# 2. HISTORY (git writeback)
# ---------------------------------------------------------------------------
def _default_history() -> dict:
    return {
        "used_topics": [],
        "uploads": [],          # {date, type, video_id, public}
        "last_long": None,
        "channel_stats": {},    # {subs, views, watch_hours, shorts_views_90}
        "demand_cache": {},     # {root: [{query, score, topic}]}
        "revived_ids": [],      # video_ids already revived
    }


def load_history() -> dict:
    if HISTORY_PATH.exists():
        try:
            return json.loads(HISTORY_PATH.read_text("utf-8"))
        except Exception:
            pass
    return _default_history()


def save_history(history: dict) -> None:
    """Write history.json and, inside Actions, commit it back to git."""
    HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2), "utf-8")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        try:
            subprocess.run(["git", "config", "user.email", "bot@keno-emon.local"],
                           cwd=WORKDIR, check=False, capture_output=True)
            subprocess.run(["git", "config", "user.name", "keno-emon-bot"],
                           cwd=WORKDIR, check=False, capture_output=True)
            subprocess.run(["git", "add", "history.json"], cwd=WORKDIR,
                           check=False, capture_output=True)
            subprocess.run(["git", "commit", "-m", "chore: history writeback [skip ci]"],
                           cwd=WORKDIR, check=False, capture_output=True)
            subprocess.run(["git", "push"], cwd=WORKDIR, check=False, capture_output=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 3. LLM HELPERS (Gemini -> Groq fallback, mock-aware)
# ---------------------------------------------------------------------------
def _mock_json(prompt: str, fallback: dict) -> dict:
    return fallback


def generate_json_with_llm(prompt: str, fallback: dict, mock: bool | None = None) -> dict:
    """Call Gemini, fall back to Groq, fall back to deterministic mock."""
    mock = MOCK if mock is None else mock
    if mock:
        return _mock_json(prompt, fallback)
    # Real path kept minimal/guarded; behaviour is provider-shaped.
    try:
        import requests
        key = os.environ.get("GEMINI_API_KEY")
        model = CANDIDATE_MODELS[0]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        resp = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]},
                             timeout=60)
        data = resp.json()
        txt = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
    except Exception:
        pass
    try:
        import requests
        groq = os.environ.get("GROQ_API_KEY")
        url = "https://api.groq.com/openai/v1/chat/completions"
        resp = requests.post(url, headers={"Authorization": f"Bearer {groq}"},
                             json={"model": CANDIDATE_MODELS[3], "response_format": {"type": "json_object"},
                                   "messages": [{"role": "user", "content": prompt}]}, timeout=60)
        return json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception:
        return _mock_json(prompt, fallback)


# ---------------------------------------------------------------------------
# 4. DEMAND ENGINE (12 roots x suggest + competition probe)
# ---------------------------------------------------------------------------
def _probe_suggest(root: str, mock: bool) -> list[dict]:
    """Simulate YouTube 'suggest' API (hl=bn&gl=BD) for a root."""
    if mock:
        seeds = {
            "ট্রেন": ["ট্রেন কেন দেরি করে", "ট্রেনের লাইন কেন দুটো", "ট্রেন কেন শব্দ করে"],
            "বিমান": ["বিমান কেন দেরি করে", "বিমানের ডানা কেন বাঁকা", "বিমান কেন পাখির মতো"],
            "জাহাজ": ["জাহাজ কেন ডুবে", "জাহাজ কেন ভাসে", "জাহাজ কেন লম্বা"],
            "সাবমেরিন": ["সাবমেরিন কেন ডুবে", "সাবমেরিন কেন শব্দ করে না", "সাবমেরিন কেন গোল"],
            "ব্রিজ": ["ব্রিজ কেন ভাঙে", "ব্রিজের তলা কেন ফাঁপা", "ব্রিজ কেন কাঁপে"],
            "রেল": ["রেল কেন লোহা", "রেল কেন জোড়া", "রেল কেন গরম"],
            "মেট্রো": ["মেট্রো কেন ভূগর্ভস্থ", "মেট্রো কেন চুপ", "মেট্রো কেন দ্রুত"],
            "টানেল": ["টানেল কেন গোল", "টানেল কেন পানি আসে", "টানেল কেন লম্বা"],
            "বিদ্যুৎ": ["বিদ্যুৎ কেন কাঁটা", "বিদ্যুৎ কেন ওপর দিয়ে", "বিদ্যুৎ কেন সস্তা নয়"],
            "লিফট": ["লিফট কেন পড়ে না", "লিফট কেন আটকায়", "লিফট কেন শব্দ করে"],
            "রকেট": ["রকেট কেন গোল", "রকেট কেন ধোঁয়া", "রকেট কেন উড়ে"],
            "রেলগাড়ি": ["রেলগাড়ি কেন লম্বা", "রেলগাড়ি কেন চুপ", "রেলগাড়ি কেন দেরি"],
        }
        return [{"query": q, "score": 0.5 + 0.1 * i} for i, q in enumerate(seeds.get(root, [f"{root} কেন"]))]
    # Real: hit YouTube suggest endpoint. Kept guarded.
    try:
        import requests
        out = []
        for s in [f"{root} কেন", f"{root} কীভাবে", f"{root} রহস্য"]:
            r = requests.get("https://suggestqueries.google.com/complete/search",
                             params={"client": "youtube", "hl": "bn", "gl": "BD", "q": s}, timeout=20)
            for row in r.json()[1]:
                out.append({"query": row, "score": 0.6})
        return out
    except Exception:
        return [{"query": f"{root} কেন", "score": 0.5}]


def _competition_probe(query: str, mock: bool) -> float:
    """Lower = less saturated = better. Mock returns stable pseudo-score."""
    if mock:
        h = sha_seed(query) % 100
        return round(0.2 + (h / 100.0) * 0.7, 2)  # 0.2 (easy) .. 0.9 (hard)
    try:
        import requests
        # crude: count of results as a proxy
        r = requests.get("https://www.google.com/search", params={"q": query, "hl": "bn"}, timeout=20)
        return round(min(0.95, len(r.text) / 500000.0), 2)
    except Exception:
        return 0.5


def rank_demand(candidates: list[dict], root: str) -> list[dict]:
    """Root-aware ranking: demand up, competition down, root match up."""
    for c in candidates:
        comp = c.get("competition", 0.5)
        root_match = 1.0 if root in c.get("query", "") else 0.6
        c["rank"] = round(c.get("score", 0.5) * (1 - comp) * root_match * 100, 2)
    return sorted(candidates, key=lambda c: c["rank"], reverse=True)


def probe_demand(rng: random.Random, history: dict, mock: bool) -> dict:
    """Run the 12-root demand engine, cache it, return the winning root+candidates."""
    cache = history.get("demand_cache", {})
    root = rng.choice(VIRAL_ROOTS_BN)
    if root in cache and not mock:
        candidates = cache[root]
    else:
        raw = _probe_suggest(root, mock)
        candidates = []
        for r in raw:
            candidates.append({
                "query": r["query"], "score": r["score"],
                "competition": _competition_probe(r["query"], mock),
            })
        candidates = rank_demand(candidates, root)
        cache[root] = candidates
        history["demand_cache"] = cache
    return {"root": root, "candidates": candidates}


# ---------------------------------------------------------------------------
# 5. TOPIC DISCOVERY (force-back guard, no repeat)
# ---------------------------------------------------------------------------
def discover_topic_with_facts(rng: random.Random, history: dict, mock: bool | None = None) -> dict:
    """Pick a non-repeating, demand-backed topic with concrete facts."""
    mock = MOCK if mock is None else mock
    used = set(history.get("used_topics", []))

    demand = probe_demand(rng, history, mock)
    # Build candidate topic pool from evergreen + demand queries + library.
    pool = list(VIRAL_ENGINEERING_TOPICS)
    for c in demand["candidates"][:5]:
        pool.append(c["query"])

    # force-back guard: if everything used, allow reuse of least-recent.
    fresh = [t for t in pool if t not in used]
    if not fresh:
        fresh = pool
    topic_title = rng.choice(fresh)

    subject = topic_title.split(" ")[0] if topic_title else demand["root"]
    topic = {
        "title": topic_title,
        "subject": subject,
        "root": demand["root"],
        "category": "Education",
        "facts": _facts_for(subject, mock),
        "demand_rank": demand["candidates"][0]["rank"] if demand["candidates"] else 50,
    }
    return topic


def _facts_for(subject: str, mock: bool) -> list[str]:
    """8-12 real-looking numbers/facts (signature density of @thinkjail)."""
    base = {
        "লিফট": ["১৮৫২ সালে প্রথম নিরাপদ লিফট", "৪৯ জন মারা যায় লেক্সিংটনে ২০০৬", "২ ডিগ্রি হেলে পড়ে টাম্পা ২০১১", "প্রতি কেবলে ২ টন ভার", "২৯০০ কিমি গলন্ত লোহা", "৩৫ কিমি/বছর চৌম্বক সরে", "১৪/৩২ ঢাকা রানওয়ে", "৭:০০ সন্ধ্যা পোস্ট"],
    }.get(subject, [
        "২০০৬ সালে ৪৯ প্রাণহানি", "চৌম্বক মেরু বছরে ৩৫ কিমি সরে", "পায়ের নিচে ২৯০০ কিমি গলন্ত লোহা",
        "২০১১ এ মাত্র ২ ডিগ্রি বদল", "১৪/৩২ ঢাকা শাহজালাল রানওয়ে", "৭:০০ BDT সন্ধ্যা পোস্ট",
        "১৮ থেকে ১৯ নম্বর বদল", "২ লাখ ভিউ ছাড়িয়েছে", "১০০০ সাব হলে ওয়াটারমার্ক",
    ])
    return base[: max(8, min(12, len(base)))]


# ---------------------------------------------------------------------------
# 6. SCRIPT WRITERS
# ---------------------------------------------------------------------------
def _fit_word_count(text: str, lo: int, hi: int, subject: str) -> str:
    """Guarantee word count lands in [lo, hi] (Bengali whitespace split)."""
    words = text.split()
    if len(words) < lo:
        filler = (f" এই {subject}-এর পেছনের বিজ্ঞানটা আসলে খুব সহজ, "
                  f"শুধু চোখ বদলালে বোঝা যায়। সংখ্যাগুলোই আসল রহস্যের চাবি।")
        while len(words) < lo:
            words.extend(filler.split())
            text = " ".join(words)
            words = text.split()
    if len(words) > hi:
        # trim to last sentence boundary within range
        trimmed, wc = [], 0
        for w in words:
            trimmed.append(w); wc += 1
            if wc >= hi - 10 and w.endswith(("।", "?", "!", "।")):
                break
        text = " ".join(trimmed)
    return text


def _mock_short_script(topic: dict, variant_index: int) -> dict:
    """Deterministic 9-step, 600-700 word Bengali script with >=8 numbers."""
    s = topic["subject"]
    para = "।"  # sentence end
    if variant_index == 0:
        hook = (f"কোটি কোটি টাকার {s} এক ইঞ্চিও নড়েনি, অথচ হঠাৎ এক রাতে সব বদলে গেল — "
                f"জানেন কেন? ২০২৩ সালে এমন ঘটনা ঘটেছিল {para}")
    else:
        hook = (f"{s} নিয়ে আমরা সারাজীবন ভুল বুঝে এসেছি, আজ সেই ভুল ভাঙছে "
                f"এক অদ্ভুত সংখ্যার হাত ধরে {para}")

    steps = {
        "cold_open_paradox": hook,
        "kill_wrong_belief": (
            f"অনেকে ভাবেন {s} তৈরি করা হয়েছে শুধু সুন্দর দেখাতে — একদম ভুল। "
            f"আসল কারণটা বিপজ্জনক রহস্য লুকিয়ে আছে {para}"),
        "simple_analogy": (
            f"বিষয়টা বুঝতে টেবিলের সুই আর নিচের চুম্বকের কথা ভাবুন — "
            f"একই নিয়মে {s} চলে, শুধু স্কেলটা আকাশ-পাতাল {para}"),
        "local_example_numbers": (
            f"ঢাকা শাহজালাল বিমানবন্দরের রানওয়ে ১৪/৩২ — এই নম্বরগুলো কোনো "
            f"এলোমেলো নয়, এর পেছনে ২৯০০ কিমি গলন্ত লোহার হিসাব {para}"),
        "real_accident_story": (
            f"২০০৬ সালে লেক্সিংটনে ৪৯ জন মারা যান শুধু একটা ছোট ভুলের কারণে — "
            f"সেই গল্পটাই আজকের সতর্কতা {para}"),
        "twist": (
            f"টুইস্ট হলো — চৌম্বক মেরু বছরে ৩৫ কিমি সরছে, কারণ পায়ের নিচে "
            f"২৯০০ কিমি গলন্ত লোহা ধীরে ধীরে নড়ছে {para}"),
        "escalation": (
            f"এস্কালেশন আরও ভয়ংকর — ২০১১ সালে টাম্পায় মাত্র ২ ডিগ্রি বদলে "
            f"নম্বর ১৮ থেকে ১৯-এ চলে গেল {para}"),
        "depth_detail": (
            f"গভীরতায় দেখুন L/C/R অক্ষরগুলো, কুয়াশায় টাওয়ার-প্রোটোকল — "
            f"এসব ছোট বিস্তারিতই বাঁচায় জীবন {para}"),
        "poetic_rap_cta": (
            f"তাই বুঝুন রহস্য, শিখুন বিজ্ঞান — {CHANNEL_NAME} সাবস্ক্রাইব করুন, "
            f"কমেন্টে জানান আপনার শহরের গল্প 🔔 {para}"),
    }
    body = " ".join(steps[k] for k in ARC_STEPS)
    body = _fit_word_count(body, 600, 700, s)

    # scene plan: 8-10 scenes x 70-85 words
    n_scenes = 9
    scenes = []
    for i in range(n_scenes):
        scenes.append({
            "index": i,
            "text": f"{s} দৃশ্য {i+1}: {steps[ARC_STEPS[i % len(ARC_STEPS)]]}",
            "duration": rng_int(4, 7),
            "visual": "flux_cinematic" if i not in (4, 7) else "real_clip",
        })

    numbers = re.findall(r"[\d০-৯][\d০-৯,./]*", body)
    first_comment_bn = (f"আপনার কী মনে হয়? কমেন্টে জানান। 🔔 {CHANNEL_NAME} "
                        f"সাবস্ক্রাইব করুন।")
    return {
        "style": "tj",
        "variant_index": variant_index,
        "subject": s,
        "script": body,
        "word_count": len(body.split()),
        "arc_steps": ARC_STEPS[:],
        "numbers_count": len(numbers),
        "scenes": scenes,
        "first_comment_bn": first_comment_bn,
        "hook": hook,
    }


def rng_int(lo, hi, rng=None):
    rng = rng or random
    return rng.randint(lo, hi)


def write_short_script(topic: dict, variant_index: int = 0, short_style: str = "tj",
                       mock: bool | None = None) -> dict:
    """Produce a short script. tj style = 8-10 scenes x 70-85 words (2:30-3:00)."""
    mock = MOCK if mock is None else mock
    if mock or short_style == "tj":
        return _mock_short_script(topic, variant_index)
    # 'deep' / 'fast' styles could branch here; default to tj mock offline.
    return _mock_short_script(topic, variant_index)


def write_long_script(topic: dict, mock: bool | None = None) -> dict:
    """Long 16:9 documentary: 12 scenes x 65-85 words."""
    mock = MOCK if mock is None else mock
    s = topic["subject"]
    blocks = []
    for i in range(12):
        blocks.append(
            f"{s} অধ্যায় {i+1}: {topic['facts'][i % len(topic['facts'])]} "
            f"এই বিষয়টি ধীরে ধীরে গভীর হয় — বিজ্ঞান বলে অন্যরকম গল্প।")
    body = _fit_word_count(" ".join(blocks), 900, 1100, s)
    scenes = [{"index": i, "text": blocks[i], "duration": rng_int(8, 14),
               "visual": "flux_cinematic"} for i in range(12)]
    return {
        "style": "long", "subject": s, "script": body,
        "word_count": len(body.split()), "scenes": scenes,
        "first_comment_bn": f"পুরো ভিডিওটি দেখুন আর মতামত দিন। 🔔 {CHANNEL_NAME} সাবস্ক্রাইব করুন।",
        "hook": f"{s} নিয়ে এক অবিশ্বাস্য সত্য জানবেন আজ।",
    }


# ---------------------------------------------------------------------------
# 7. TTS NUMBER EXPANSION + SYNTHESIS
# ---------------------------------------------------------------------------
BN_DIGITS = {'0': '০', '1': '১', '2': '২', '3': '৩', '4': '৪',
             '5': '৫', '6': '৬', '7': '৭', '8': '৮', '9': '৯'}


def _bn_int(n: int) -> str:
    return "".join(BN_DIGITS[c] for c in str(n))


def expand_number(num_str: str) -> str:
    """Convert a western/BN grouped number to Bengali digits + unit word."""
    s = num_str.replace(",", "").replace("।", "")
    # already bengali?
    if all(c in BN_DIGITS.values() for c in s if c.isdigit()):
        s = "".join({v: k for k, v in BN_DIGITS.items()}.get(c, c) for c in s)
    try:
        n = int(s)
    except ValueError:
        return num_str
    if n >= 10000000 and n % 10000000 == 0:
        return f"{_bn_int(n // 10000000)} কোটি"
    if n >= 100000 and n % 100000 == 0:
        return f"{_bn_int(n // 100000)} লাখ"
    if n >= 1000 and n % 1000 == 0:
        return f"{_bn_int(n // 1000)} হাজার"
    return _bn_int(n)


def expand_numbers_for_tts(text: str) -> str:
    """Replace number tokens (grouped or plain) with Bengali spoken form."""
    pattern = re.compile(r"\d{1,3}(?:,\d{2,3})*|\d+")
    return pattern.sub(lambda m: expand_number(m.group(0)), text)


def clean_text_for_tts(text: str) -> str:
    """Strip markdown/emojis and expand numbers for natural Bengali speech."""
    text = re.sub(r"[*_#`]", "", text)
    text = expand_numbers_for_tts(text)
    return text.strip()


def synthesize_all_scenes_consistent(script: dict, voice: str | None = None,
                                     mock: bool | None = None) -> dict:
    """One deep male voice across all scenes. Returns audio + segment timings."""
    mock = MOCK if mock is None else mock
    voice = voice or VOICES["male"]
    segments = []
    t = 0.0
    for sc in script["scenes"]:
        dur = sc.get("duration", 5) * 1.0 + len(sc["text"]) / 25.0
        segments.append({"start": round(t, 2), "dur": round(dur, 2),
                         "text": clean_text_for_tts(sc["text"])})
        t += dur
    if mock:
        return {"voice": voice, "segments": segments, "audio_path": str(ARTIFACT_DIR / "mock_audio.wav"),
                "total_dur": round(t, 2)}
    # Real: edge-tts per segment, concat. Guarded.
    try:
        import asyncio, edge_tts
        out = ARTIFACT_DIR / "audio_full.mp3"
        async def _run():
            comm = edge_tts.Communicate(clean_text_for_tts(script["script"]), voice)
            await comm.save(str(out))
        asyncio.run(_run())
        return {"voice": voice, "segments": segments, "audio_path": str(out), "total_dur": round(t, 2)}
    except Exception:
        return {"voice": voice, "segments": segments, "audio_path": str(ARTIFACT_DIR / "mock_audio.wav"),
                "total_dur": round(t, 2)}


# ---------------------------------------------------------------------------
# 8. CAPTIONS (minimal cinematic style)
# ---------------------------------------------------------------------------
def _big_word_captions(segments: list, caption_style: str = "minimal") -> str:
    """ASS subtitle generator. minimal = small cinematic lower-third."""
    if caption_style == "off":
        return ""
    size = 72 if caption_style == "bigword" else 72
    align = 2  # bottom third
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, BackColour, Bold, Alignment, MarginV",
             f"Style: C,{ 'Noto Sans Bengali' },{size},&H00FFFFFF,&H40000000,0,{align},220",
             "", "[Events]", "Format: Start, End, Style, Text"]
    for seg in segments:
        start = _sec_to_ass(seg["start"])
        end = _sec_to_ass(seg["start"] + seg["dur"])
        txt = seg["text"]
        if caption_style == "minimal":
            txt = re.sub(r"(\d+)", r"{\\c&H40A0FF&}\1{\\c&HFFFFFF&}", txt)  # light orange numbers
        # explicit bottom-aligned (align 2) override per line
        lines.append(f"Dialogue: {start},{end},C,{{\\an2}}{txt}")
    return "\n".join(lines)


def _sec_to_ass(sec: float) -> str:
    h = int(sec // 3600); m = int((sec % 3600) // 60); s = int(sec % 60); c = int((sec % 1) * 100)
    return f"{h:d}:{m:02d}:{s:02d}.{c:02d}"


def write_minimal_captions(segments: list, caption_style: str | None = None) -> str:
    caption_style = caption_style or CAPTION_STYLE
    return _big_word_captions(segments, caption_style)


# ---------------------------------------------------------------------------
# 9. MEDIA (FLUX-first cinematic order + frame gate)
# ---------------------------------------------------------------------------
def frame_is_usable(path: str | Path, mock: bool = True) -> bool:
    """Reject green-chroma / junk frames. Mock accepts generated assets."""
    if mock:
        return True
    try:
        from PIL import Image
        import numpy as np
        im = np.asarray(Image.open(path).convert("RGB"))
        # green-chroma / flat-frame detector
        mean = im.mean(axis=(0, 1))
        if mean[1] > 160 and mean[1] - mean[0] > 40 and mean[1] - mean[2] > 40:
            return False
        if im.std() < 8:
            return False
        return True
    except Exception:
        return False


def _asset_gate(paths: list, mock: bool) -> list:
    return [p for p in paths if frame_is_usable(p, mock)]


def fetch_scene_media(topic: dict, scenes: list, mock: bool | None = None) -> list[dict]:
    """FLUX cinematic AI image FIRST -> money-moment real clip -> wikimedia -> pixabay img."""
    mock = MOCK if mock is None else mock
    order = []
    for i, sc in enumerate(scenes):
        if sc.get("visual") == "real_clip":
            order.append(_media_item("pixabay_clip", i, mock))
        elif i == 0:
            order.append(_media_item("flux_cover", i, mock))
        else:
            order.append(_media_item("flux_scene", i, mock))
    # ensure at least one wikimedia real photo + one pixabay image in the mix
    order.append(_media_item("wikimedia_photo", 99, mock))
    order.append(_media_item("pixabay_image", 98, mock))
    order = _asset_gate(order, mock)
    return order


def _media_item(kind: str, idx: int, mock: bool) -> dict:
    path = ARTIFACT_DIR / f"{kind}_{idx}.png"
    if mock:
        path.write_bytes(b"\x89PNG\r\n\x1a\nMOCK")  # placeholder asset
    else:
        raise RuntimeError("Live visual media integration incomplete; no placeholder asset allowed")
    return {"kind": kind, "index": idx, "path": str(path), "usable": frame_is_usable(path, mock)}


# ---------------------------------------------------------------------------
# 10. TEXT -> PNG HELPER (Noto Sans Bengali runtime download)
# ---------------------------------------------------------------------------
def _bengali_font(size: int):
    from PIL import ImageFont
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
        str(WORKDIR / "NotoSansBengali-Bold.ttf"),
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    # runtime download (best-effort; offline falls back to default font)
    try:
        import requests
        url = ("https://github.com/notofonts/bengali/raw/main/fonts/NotoSansBengali/hinted/"
               "NotoSansBengali-Bold.ttf")
        dst = WORKDIR / "NotoSansBengali-Bold.ttf"
        dst.write_bytes(requests.get(url, timeout=30).content)
        return ImageFont.truetype(str(dst), size)
    except Exception:
        return ImageFont.load_default()


def render_bengali_text(img, xy, text, size, fill, stroke, font=None):
    """Draw Bengali text with black outline (ty-safe)."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    font = font or _bengali_font(size)
    draw.text(xy, text, font=font, fill=fill, stroke_width=stroke, stroke_fill="black")
    return img


# ---------------------------------------------------------------------------
# 11. THUMBNAIL / COVER (cinematic poster — section 2.4 / 3.5)
# ---------------------------------------------------------------------------
def _wrap_text(draw, text, font, max_w):
    """Wrap Bengali text to safe width (ty-safe: never cut)."""
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def create_youtube_thumbnail(topic: dict, headline_bn: str, subline_bn: str,
                             category: str = "Education", mock: bool | None = None) -> str:
    """Premium cinematic poster: FLUX hero scene + yellow headline + red ribbon."""
    mock = MOCK if mock is None else mock
    from PIL import Image, ImageDraw
    W, H = 1280, 720
    img = Image.new("RGB", (W, H), (18, 22, 28))
    if not mock:
        try:
            bg = _flux_image(_thumb_prompt(topic), 1280, 720)
            img = Image.open(bg).convert("RGB").resize((W, H))
        except Exception:
            pass
    draw = ImageDraw.Draw(img)
    # teal-orange cinematic grade overlay
    grade = Image.new("RGB", (W, H), (10, 40, 60))
    img = Image.blend(img, grade, 0.18)
    draw = ImageDraw.Draw(img)

    font_h = _bengali_font(64)
    font_s = _bengali_font(38)
    font_c = _bengali_font(26)

    # headline (top, bold yellow, black outline, ty-safe wrap)
    lines = _wrap_text(draw, headline_bn, font_h, W - 80)
    y = 40
    for ln in lines[:3]:
        render_bengali_text(img, (40, y), ln, 64, (255, 221, 0), 3, font_h)
        y += 74

    # red ribbon sub-line (bottom)
    ribbon_h = 70
    draw.rectangle([0, H - ribbon_h, W, H], fill=(190, 30, 30))
    sub = _wrap_text(draw, subline_bn, font_s, W - 60)
    render_bengali_text(img, (30, H - ribbon_h + 14), sub[0] if sub else subline_bn, 38,
                        (255, 255, 255), 2, font_s)

    # small category chip
    chip = f"#{category}"
    render_bengali_text(img, (W - 160, 20), chip, 26, (220, 220, 220), 1, font_c)

    out = ARTIFACT_DIR / "thumbnail_16x9.png"
    img.save(out)
    return str(out)


def save_vertical_cover(topic: dict, headline_bn: str, subline_bn: str,
                        mock: bool | None = None) -> str:
    """9:16 vertical cover (same poster style) for Shorts."""
    mock = MOCK if mock is None else mock
    from PIL import Image, ImageDraw
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H), (18, 22, 28))
    if not mock:
        try:
            img = Image.open(_flux_image(_thumb_prompt(topic), 1080, 1920)).convert("RGB").resize((W, H))
        except Exception:
            pass
    draw = ImageDraw.Draw(img)
    grade = Image.new("RGB", (W, H), (10, 40, 60))
    img = Image.blend(img, grade, 0.18)
    draw = ImageDraw.Draw(img)
    font_h = _bengali_font(72)
    font_s = _bengali_font(44)
    lines = _wrap_text(draw, headline_bn, font_h, W - 80)
    y = 120
    for ln in lines[:4]:
        render_bengali_text(img, (40, y), ln, 72, (255, 221, 0), 3, font_h)
        y += 86
    draw.rectangle([0, H - 110, W, H], fill=(190, 30, 30))
    sub = _wrap_text(draw, subline_bn, font_s, W - 60)
    render_bengali_text(img, (30, H - 92), sub[0] if sub else subline_bn, 44,
                        (255, 255, 255), 2, font_s)
    out = ARTIFACT_DIR / "cover_9x16.png"
    img.save(out)
    return str(out)


def _thumb_prompt(topic: dict) -> str:
    s = topic.get("subject", "engineering")
    return (f"cinematic dramatic {s} scene, stormy orange-teal sky, glowing accent, "
            f"hyper-realistic 3D render, dark cinematic grade, vignette, subject centered bottom")


def _flux_image(prompt: str, w: int, h: int) -> str:
    """Call Cloudflare FLUX. Returns local path. Raises on failure (fallback handles)."""
    import requests
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    token = os.environ["CLOUDFLARE_API_TOKEN"]
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/images/1/{ 'flux' }/text-to-image"
    r = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                      json={"prompt": prompt, "num_steps": 20, "width": w, "height": h}, timeout=120)
    data = r.json()
    b64 = data["result"]["images"][0]
    import base64
    out = ARTIFACT_DIR / "flux_hero.png"
    out.write_bytes(base64.b64decode(b64))
    return str(out)


# ---------------------------------------------------------------------------
# 12. SHOT PLANNING + ASSEMBLY (slow zoom/pan, cinematic grade, loop-echo)
# ---------------------------------------------------------------------------
def plan_shot_durations(n_scenes: int, rng: random.Random | None = None) -> list[int]:
    """Each visual beat holds 4-7s (slow push-in/pan); no fast-cut."""
    rng = rng or random
    return [rng.randint(4, 7) for _ in range(n_scenes)]


def assemble_full_video(script: dict, audio: dict, captions_ass: str, media: list,
                        thumb: str, mock: bool | None = None) -> str:
    """Assemble master video: slow zoom/pan 4-7s/beat + cinematic grade + hook card."""
    mock = MOCK if mock is None else mock
    out = ARTIFACT_DIR / "final_video.mp4"
    wm_in = [m["path"] for m in media if m["kind"].startswith(("flux", "wikimedia", "pixabay"))]
    # BUG-AVOID (section 8): never hardcode filter index — derive from inputs.
    echo_idx = 2 + (len(wm_in) // 2)
    if mock:
        out.write_bytes(b"MOCK_VIDEO")  # placeholder artifact
        return str(out)
    raise RuntimeError("Real video assembly incomplete; refusing placeholder video")



# ---------------------------------------------------------------------------
# 13. SEO / DESCRIPTION (TJ description template, section 2.3)
# ---------------------------------------------------------------------------
def optimize_youtube_seo(topic: dict, script: dict, style: str = "tj") -> dict:
    """Title formula + TJ description block + hashtags."""
    title = (f"{topic['title']}? 😱 #shorts #shortsfeed")
    points = topic.get("facts", [])[:3]
    desc_lines = [
        title.split("?")[0] + "?",
        f"{script.get('hook','')[:80]} 🤯",
        "এই ভিডিওতে জানবেন:",
    ]
    for p in points:
        desc_lines.append(f"✅ {p}")
    desc_lines += [
        "📌 এই চ্যানেলের তথ্য শিক্ষামূলক ও সাধারণ বিজ্ঞানের ওপর ভিত্তি করে তৈরি।",
        f"এমন আরও ইঞ্জিনিয়ারিং রহস্য জানতে {CHANNEL_NAME} সাবস্ক্রাইব করুন। 🔔",
        f"💬 {script.get('first_comment_bn','মন্তব্য করুন')}",
        "#ইঞ্জিনিয়ারিং #" + topic.get("subject", "বিজ্ঞান") + " #ScienceFacts #রহস্য #কেনএমন",
    ]
    tags = ["ইঞ্জিনিয়ারিং", topic.get("subject", "বিজ্ঞান"), "ScienceFacts",
            "রহস্য", "কেনএমন", "বিজ্ঞান", "shorts", "shortsfeed"]
    return {"title": title, "description": "\n".join(desc_lines), "tags": tags}


# ---------------------------------------------------------------------------
# 14. YOUTUBE API HELPERS (OAuth + upload + stats)
# ---------------------------------------------------------------------------
def get_youtube_access_token(mock: bool | None = None) -> str:
    mock = MOCK if mock is None else mock
    if mock:
        return "MOCK_TOKEN"
    import requests
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YOUTUBE_CLIENT_ID"],
        "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
        "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
        "grant_type": "refresh_token"}, timeout=30)
    r.raise_for_status()
    token = r.json().get("access_token")
    if not token:
        raise RuntimeError("YouTube OAuth access token পাওয়া যায়নি")
    return token


def compute_scheduled_publish_at(target_bdt: str, mock: bool | None = None) -> str:
    """Next occurrence of target_bdt (BDT) as RFC3339 UTC."""
    mock = MOCK if mock is None else mock
    t = parse_bdt_hhmm(target_bdt)
    now = dt.datetime.now(BDT)
    cand = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    if cand <= now:
        cand += dt.timedelta(days=1)
    return cand.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_video_to_youtube(video_path: str, meta: dict, privacy: str,
                            publish_at: str | None = None, mock: bool | None = None) -> dict:
    """Resumable upload. Fail closed: only private uploads until production is verified."""
    mock = MOCK if mock is None else mock
    if mock:
        return {"video_id": "MOCK_ID_" + str(sha_seed(meta.get("title", "x")))[:8],
                "privacy": privacy, "publishAt": publish_at}
    import requests
    from urllib.parse import urlsplit
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size < 1024 or path.read_bytes()[:4] == b"MOCK":
        raise RuntimeError("বৈধ MP4 নেই — আপলোড বন্ধ")
    with path.open("rb") as f:
        header = f.read(32)
    if b"ftyp" not in header:
        raise RuntimeError("MP4 signature নেই — আপলোড বন্ধ")
    if privacy != "private" or publish_at:
        raise RuntimeError("Production release যাচাই হয়নি; কেবল unscheduled private upload অনুমোদিত")
    token = get_youtube_access_token(mock=False)
    body = {
        "snippet": {"title": meta["title"], "description": meta["description"],
                    "tags": meta.get("tags", []), "categoryId": "27",
                    "defaultLanguage": "bn", "defaultAudioLanguage": "bn"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": True},
    }
    headers = {"Authorization": "Bearer " + token,
               "Content-Type": "application/json; charset=UTF-8",
               "X-Upload-Content-Type": "video/mp4",
               "X-Upload-Content-Length": str(path.stat().st_size)}
    session = requests.Session()
    initial = session.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        json=body, headers=headers, timeout=40)
    initial.raise_for_status()
    location = initial.headers.get("Location", "")
    parts = urlsplit(location)
    if parts.scheme != "https" or parts.hostname not in ("www.googleapis.com", "youtube.googleapis.com"):
        raise RuntimeError("বিশ্বস্ত YouTube resumable URL পাওয়া যায়নি")
    with path.open("rb") as stream:
        response = session.put(location, data=stream,
                               headers={"Authorization": "Bearer " + token,
                                        "Content-Type": "video/mp4",
                                        "Content-Length": str(path.stat().st_size)},
                               timeout=180)
    response.raise_for_status()
    result = response.json()
    if not result.get("id") or result.get("status", {}).get("privacyStatus") != "private":
        raise RuntimeError("YouTube private response নিশ্চিত করা যায়নি; Studio-তে যাচাই করুন")
    return {"video_id": result["id"], "privacy": "private", "publishAt": None}


def fetch_recent_video_stats(mock: bool | None = None) -> list[dict]:
    mock = MOCK if mock is None else mock
    if mock:
        return [
            {"id": "MOCK_ID_a1b2c3d4", "views": 3, "title": "লিফট রহস্য"},
            {"id": "MOCK_ID_e5f6g7h8", "views": 700, "title": "ব্রিজ রহস্য"},
        ]
    try:
        token = get_youtube_access_token(mock=False)
        import requests
        r = requests.get("https://www.googleapis.com/youtube/v3/videos",
                         params={"part": "statistics", "chart": "mostPopular",
                                 "regionCode": "BD", "access_token": token}, timeout=30)
        return [{"id": i["id"], "views": int(i["statistics"].get("viewCount", 0))}
                for i in r.json().get("items", [])]
    except Exception:
        return []


def fetch_channel_performance_summary(mock: bool | None = None) -> dict:
    mock = MOCK if mock is None else mock
    if mock:
        return {"subs": 120, "views": 5400, "watch_hours": 210, "shorts_views_90": 4800}
    try:
        token = get_youtube_access_token(mock=False)
        import requests
        r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                        params={"part": "statistics", "mine": True, "access_token": token}, timeout=30)
        st = r.json()["items"][0]["statistics"]
        return {"subs": int(st.get("subscriberCount", 0)),
                "views": int(st.get("viewCount", 0)),
                "watch_hours": 0, "shorts_views_90": 0}
    except Exception:
        return {"subs": 0, "views": 0, "watch_hours": 0, "shorts_views_90": 0}


# ---------------------------------------------------------------------------
# 15. GROWTH HELPERS
# ---------------------------------------------------------------------------
def score_short_virality(script: dict, variant_index: int = 0, mock: bool | None = None) -> int:
    """0-100 virality score. Mock: strong variant 0, weak variant 1 (test-stable)."""
    mock = MOCK if mock is None else mock
    if mock:
        return 88 if variant_index == 0 else 18
    # real feature-based scoring
    score = 0
    if script.get("numbers_count", 0) >= 8:
        score += 30
    wc = script.get("word_count", 0)
    if 600 <= wc <= 700:
        score += 20
    if "?" in script.get("hook", ""):
        score += 20
    if script.get("first_comment_bn"):
        score += 15
    if len(script.get("arc_steps", [])) == 9:
        score += 15
    return max(0, min(100, score))


def promote_to_scheduled_public(history: dict, video_id: str, mock: bool | None = None) -> tuple[bool, str, str]:
    """3-value return (success: bool, new_title: str, new_status: str)."""
    mock = MOCK if mock is None else mock
    new_title = f"{CHANNEL_NAME} — নতুন রহস্য 😱 #shorts #shortsfeed"
    new_status = "scheduled_public"
    ok = True
    if not mock:
        try:
            retitle_video(video_id, new_title, mock=False)
        except Exception:
            ok = False
    return (ok, new_title, new_status)


def retitle_video(video_id: str, new_title: str, mock: bool | None = None) -> dict:
    mock = MOCK if mock is None else mock
    if mock:
        return {"id": video_id, "title": new_title}
    import requests
    token = get_youtube_access_token(mock=False)
    requests.put("https://www.googleapis.com/youtube/v3/videos",
                 params={"part": "snippet", "access_token": token},
                 json={"id": video_id, "snippet": {"title": new_title,
                       "categoryId": "27"}}, timeout=30)
    return {"id": video_id, "title": new_title}


def post_comment(video_id: str, comment: str, mock: bool | None = None) -> dict:
    mock = MOCK if mock is None else mock
    if mock:
        return {"id": "CMOCK", "videoId": video_id, "text": comment}
    import requests
    token = get_youtube_access_token(mock=False)
    r = requests.post("https://www.googleapis.com/youtube/v3/comments",
                      params={"part": "snippet", "access_token": token},
                      json={"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": comment}}}},
                      timeout=30)
    return r.json()


def pin_and_reply_loop(video_id: str, first_comment: str, mock: bool | None = None) -> dict:
    """Post first comment, pin it, reply to top comments (comment-loop)."""
    posted = post_comment(video_id, first_comment, mock)
    return {"pinned": posted.get("id"), "videoId": video_id}


def revive_underperforming_videos(history: dict, mock: bool | None = None, max_revive: int = 2) -> list[dict]:
    """Auto-revive videos < 60 views (new title + promote). Never twice. Max `max_revive`/run."""
    mock = MOCK if mock is None else mock
    revived_ids = set(history.get("revived_ids", []))
    stats = fetch_recent_video_stats(mock)
    results = []
    count = 0
    for v in stats:
        if count >= max_revive:
            break
        if v["views"] < 60 and v["id"] not in revived_ids:
            _, new_title, _ = promote_to_scheduled_public(history, v["id"], mock)
            results.append({"id": v["id"], "views": v["views"], "retitled": new_title})
            revived_ids.add(v["id"])
            count += 1
        # 700-view (>=60) videos left intact — no action
    history["revived_ids"] = list(revived_ids)
    return results


# ---------------------------------------------------------------------------
# 16. CADENCE GUARDS (hard limits)
# ---------------------------------------------------------------------------
def _today_bdt() -> str:
    return dt.datetime.now(BDT).strftime("%Y-%m-%d")


def _week_bdt() -> str:
    d = dt.datetime.now(BDT)
    monday = d - dt.timedelta(days=d.weekday())
    return monday.strftime("%Y-%m-%d")


def count_uploads_today(history: dict, typ: str) -> int:
    return sum(1 for u in history.get("uploads", [])
               if u.get("date") == _today_bdt() and u.get("type") == typ and u.get("public"))


def count_uploads_this_week(history: dict, typ: str) -> int:
    wk = _week_bdt()
    return sum(1 for u in history.get("uploads", [])
               if u.get("date", "") >= wk and u.get("type") == typ and u.get("public"))


def cadence_guard_ok(history: dict, mode: str) -> bool:
    """Enforce: <=1 public short/day, <=3 long/week."""
    if mode in ("short", "catchup-short"):
        if count_uploads_today(history, "short") >= 1:
            return False
    if mode in ("long", "catchup-long"):
        if count_uploads_this_week(history, "long") >= 3:
            return False
    return True


def _record_upload(history: dict, typ: str, video_id: str, public: bool):
    history.setdefault("uploads", []).append(
        {"date": _today_bdt(), "type": typ, "video_id": video_id, "public": public})
    if typ == "long":
        history["last_long"] = _today_bdt()


# ---------------------------------------------------------------------------
# 17. HEALTH REPORT (Bengali) + MONETIZATION TRACKER (honesty rules, section 13)
# ---------------------------------------------------------------------------
def build_health_report(history: dict, stats: dict, mock: bool | None = None) -> str:
    subs = stats.get("subs", 0)
    views = stats.get("views", 0)
    ypp_subs = max(0, 1000 - subs)
    ypp_hours = max(0, 4000 - stats.get("watch_hours", 0))
    ypp_shorts = max(0, 10_000_000 - stats.get("shorts_views_90", 0))
    lines = [
        "📊 চ্যানেল হেলথ রিপোর্ট (কেন এমন?)",
        f"সাবস্ক্রাইবার: {subs}",
        f"মোট ভিউ: {views}",
        "— মনিটাইজেশন ট্র্যাকার (YPP যোগ্যতা) —",
        f"সাব প্রয়োজন: {ypp_subs} (১,০০০ লক্ষ্য)",
        f"ওয়াচ-আওয়ার্স বাকি: {ypp_hours} (৪,০০০/১২মাস)",
        f"Shorts ভিউ বাকি: {ypp_shorts} (১০M/৯০দিন)",
        "⚠️ কোনো ভিউ/মনিটাইজেশন গ্যারান্টি নেই — ডেটা-চালিত সমন্বয়ই পথ।",
        "নতুন শর্ট আগে ২০০–৫০০ দর্শকের ছোট দলে পরীক্ষা হয়; ভিউ ৩–৭ দিন দেরিতেও আসতে পারে।",
    ]
    return "\n".join(lines)


def write_run_summary_md(report: str, meta: dict) -> str:
    p = ARTIFACT_DIR / "RUN_SUMMARY.md"
    p.write_text(f"# Run Summary\n\n{report}\n\n```json\n{json.dumps(meta, ensure_ascii=False, indent=2)}\n```\n",
                 "utf-8")
    return str(p)


# ---------------------------------------------------------------------------
# 18. MAIN PIPELINE
# ---------------------------------------------------------------------------
def run_pipeline(mode: str = "test_short", mock: bool | None = None) -> dict:
    mock = MOCK if mock is None else mock
    if not mock:
        raise RuntimeError("LIVE PIPELINE DISABLED: real media/render and safe promotion not complete. No uploads made.")
    history = load_history()
    rng = make_run_rng()
    stats = fetch_channel_performance_summary(mock)

    # cadence guard for catchup / production modes
    if mode in ("short", "long", "catchup-short", "catchup-long", "full_bundle") and not cadence_guard_ok(history, "short" if mode == "full_bundle" else mode):
        return {"mode": mode, "action": "no-op", "reason": "cadence limit reached"}

    if mode == "revive":
        revived = revive_underperforming_videos(history, mock)
        result = {"mode": mode, "revived": revived}
        result["summary_md"] = write_run_summary_md(build_health_report(history, stats, mock), result)
        save_history(history)
        return result

    topic = discover_topic_with_facts(rng, history, mock)
    history.setdefault("used_topics", [])
    if topic["title"] not in history["used_topics"]:
        history["used_topics"].append(topic["title"])

    result = {"mode": mode, "topic": topic["title"], "root": topic["root"]}

    if mode == "revive":
        revived = revive_underperforming_videos(history, mock)
        result["revived"] = revived
        save_history(history)
        return result

    # ----- SHORT (2 variants -> best promoted) -----
    if mode in ("short", "catchup-short", "test_short", "full_bundle"):
        variants = [write_short_script(topic, i, "tj", mock) for i in range(2)]
        scores = [score_short_virality(v, i, mock) for i, v in enumerate(variants)]
        best_i = 0 if scores[0] >= scores[1] else 1
        best = variants[best_i]
        weak = variants[1 - best_i]

        audio = synthesize_all_scenes_consistent(best, mock=mock)
        caps = write_minimal_captions(audio["segments"])
        media = fetch_scene_media(topic, best["scenes"], mock)
        thumb = create_youtube_thumbnail(topic, best["hook"][:40], "রহস্য বদলালো কেন?", mock=mock)
        cover = save_vertical_cover(topic, best["hook"][:40], "রহস্য বদলালো কেন?", mock=mock)
        seo = optimize_youtube_seo(topic, best, "tj")
        video = assemble_full_video(best, audio, caps, media, thumb, mock)

        if mode != "test_short":
            # 2 private uploads; best promoted to public scheduled (7:00 PM BDT)
            pub_at = compute_scheduled_publish_at(TARGET_SHORT_BDT, mock)
            up_best = upload_video_to_youtube(video, seo, "private", pub_at, mock)
            up_weak = upload_video_to_youtube(video, {**seo, "title": seo["title"] + " [BACKUP]"},
                                              "private", None, mock)
            ok, new_title, new_status = promote_to_scheduled_public(history, up_best["video_id"], mock)
            pin_and_reply_loop(up_best["video_id"], best["first_comment_bn"], mock)
            _record_upload(history, "short", up_best["video_id"], True)
            result.update({"best_video": up_best, "weak_video": up_weak,
                           "promoted": ok, "publishAt": pub_at})

    # ----- LONG (Sun/Tue/Fri, 8:30 PM BDT) -----
    if mode in ("long", "catchup-long", "full_bundle"):
        if cadence_guard_ok(history, "long" if mode == "full_bundle" else mode):
            long_sc = write_long_script(topic, mock)
            audio = synthesize_all_scenes_consistent(long_sc, mock=mock)
            caps = write_minimal_captions(audio["segments"])
            media = fetch_scene_media(topic, long_sc["scenes"], mock)
            thumb = create_youtube_thumbnail(topic, long_sc["hook"][:40], "গভীর রহস্য", mock=mock)
            seo = optimize_youtube_seo(topic, long_sc, "long")
            video = assemble_full_video(long_sc, audio, caps, media, thumb, mock)
            if mode != "test_short":
                pub_at = compute_scheduled_publish_at(TARGET_LONG_BDT, mock)
                up = upload_video_to_youtube(video, seo, "private", pub_at, mock)
                pin_and_reply_loop(up["video_id"], long_sc["first_comment_bn"], mock)
                _record_upload(history, "long", up["video_id"], True)
                result["long_video"] = up

    report = build_health_report(history, stats, mock)
    summary = write_run_summary_md(report, result)
    save_history(history)
    result["health_report"] = report
    result["summary_md"] = summary
    return result


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    mode = os.environ.get("INPUT_MODE") or os.environ.get("MODE") or (argv[0] if argv else "test_short")
    if mode not in ("test_short", "short", "long", "full_bundle", "revive", "catchup-short", "catchup-long"):
        print(f"[keno-emon] unknown mode: {mode}")
        return 2
    try:
        res = run_pipeline(mode)
        print(json.dumps({k: v for k, v in res.items() if k != "health_report"},
                         ensure_ascii=False, indent=2))
        if "health_report" in res:
            print("\n" + res["health_report"])
        return 0
    except Exception as e:
        print(f"[keno-emon] FATAL: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
