#!/usr/bin/env python3
"""
Bangla AI Documentary Automation (YouTube Long + Shorts)
-----------------------------------------------------------------------
100% Free ($0/month) cloud automation pipeline designed for GitHub Actions.

Niche: কেন এমন? — বাংলা ইঞ্জিনিয়ারিং WHY/HOW ভিডিও (শুধু এই নীশ)
       (Monetization-safe, fact-grounded, mixed real archival + AI visuals)

Required GitHub Secrets:
  - GEMINI_API_KEY
  - GROQ_API_KEY
  - PIXABAY_API_KEY
  - YOUTUBE_CLIENT_ID
  - YOUTUBE_CLIENT_SECRET
  - YOUTUBE_REFRESH_TOKEN

Optional GitHub Secrets (add anytime later):
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import html
import io
import json
import hashlib
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import wave
from pathlib import Path
from typing import Any

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# Constants & Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent
HISTORY_FILE = ROOT_DIR / "history.json"
MUSIC_DIR = ROOT_DIR / "assets" / "music"
OUTPUT_DIR = ROOT_DIR / "output"
SHORTS_DIR = OUTPUT_DIR / "shorts_ready"

USER_AGENT = "BanglaDocAuto/1.0 (Educational Bangla Documentary Pipeline)"
DEFAULT_TIMEOUT = 45

# Per-run scratch (seeded RNG for deterministic hook variants + scarce FLUX budget shared by the whole run)
RUN_RNG: random.Random = random.Random(0)
RUN_T0 = time.time()
AI_BUDGET: dict[str, int] = {"remaining": 10}

VOICES = {
    "male": "bn-BD-PradeepNeural",
    "female": "bn-BD-NabanitaNeural",
    "male_crisp": "bn-IN-BashkarNeural",
    "female_crisp": "bn-IN-TanishaaNeural",
}

GEMINI_VOICES = {
    "male": "Charon",       # Deep, crisp, authoritative documentary male narrator
    "female": "Kore",       # Clear, warm, articulate documentary female narrator
    "male_crisp": "Fenrir",
    "female_crisp": "Zephyr",
}

GEMINI_TTS_MODELS = [
    "gemini-3.8-flash-lite-tts",
    "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview",
]

GEMINI_CANDIDATE_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-4-hydrogen",
    "gemini-2.5-flash",
]

# Real-footage b-roll keywords per engineering theme -> grounds Pixabay HD video search
# in the ACTUAL subject (InfoBangala = 100% authentic live footage, zero stills).
BROLL_KEYWORD_BANK_RAW: dict[str, list[str]] = {
    "রেল": ["train side view", "train wheels close up", "railway tracks aerial", "electric train cab", "locomotive driving", "railway signal", "train station platform", "freight train passing"],
    "মেট্রো": ["subway train arriving", "metro station platform", "metro driver cab", "tube train tunnel", "escalator metro"],
    "এভিয়েশন": ["airplane taking off", "aircraft engine close up", "airplane landing runway", "cockpit pilot view", "airport terminal night", "wing view clouds"],
    "মেরিন": ["cargo ship at sea aerial", "ship propeller underwater", "submarine surfacing", "container port cranes", "boat bow waves ocean"],
    "ইলেকট্রিক্যাল": ["high voltage power lines", "electric substation", "power transformer closeup", "sparks electricity lines", "pylon sunset"],
    "সিভিল": ["bridge construction aerial", "tunnel boring machine", "dam water release", "crane construction site", "river bridge traffic"],
    "ইঞ্জিনিয়ারিং": ["elevator safety brake working", "engineering machines working", "mechanical engineering close up"],
    "মহাকাশ": ["rocket launch real footage", "spacecraft landing footage", "reusable rocket engineering"],
}


def _bn_norm(text: str) -> str:
    """Normalise Bangla text so NFC/ZWJ/ya-phala variants never break keyword matching."""
    import unicodedata
    t = unicodedata.normalize("NFC", str(text or ""))
    return t.replace("\u200c", "").replace("\u200d", "").replace("\ufeff", "")


BROLL_KEYWORD_BANK: dict[str, list[str]] = {_bn_norm(k): v for k, v in BROLL_KEYWORD_BANK_RAW.items()}


def get_broll_keywords(category_bn: str, topic_en: str) -> list[str]:
    """Pick real-footage search keywords for the current video topic (Unicode-robust matching)."""
    cat = _bn_norm(category_bn)
    needles = [
        ("রেল", "রেল"), ("মেট্রো", "মেট্রো"),
        ("এভি", "এভিয়েশন"), ("উড়োজাহাজ", "এভিয়েশন"), ("বিমান", "এভিয়েশন"),
        ("মেরিন", "মেরিন"), ("জাহাজ", "মেরিন"), ("সাবমেরিন", "মেরিন"),
        ("ইলেক", "ইলেকট্রিক্যাল"), ("বিদ্যুৎ", "ইলেকট্রিক্যাল"),
        ("সিভিল", "সিভিল"), ("সেতু", "সিভিল"), ("টানেল", "সিভিল"),
        ("মহাকাশ", "মহাকাশ"), ("ইতিহাস", "ইতিহাস"), ("সভ্যতা", "ইতিহাস"),
        ("রহস্য", "রহস্য"),
    ]
    for needle, bank_key in needles:
        if needle in cat:
            return list(BROLL_KEYWORD_BANK[bank_key])
    low = str(topic_en or "").lower()
    if any(k in low for k in ("train", "rail", "metro", "shinkansen", "tunnel boring")):
        return BROLL_KEYWORD_BANK["রেল"]
    if any(k in low for k in ("aircraft", "airplane", "aviation", "flight", "ejection", "arresting gear")):
        return BROLL_KEYWORD_BANK["এভিয়েশন"]
    if any(k in low for k in ("ship", "submarine", "marine", "harbor", "port")):
        return BROLL_KEYWORD_BANK["মেরিন"]
    if any(k in low for k in ("power", "voltage", "electric", "transformer", "rail")):
        return BROLL_KEYWORD_BANK["ইলেকট্রিক্যাল"]
    if any(k in low for k in ("bridge", "dam", "tunnel", "canal", "borehole")):
        return BROLL_KEYWORD_BANK["সিভিল"]
    if any(k in low for k in ("space", "moon", "mars", "voyager", "apollo", "saturn", "hubble", "webb", "nasa", "rocket")):
        return BROLL_KEYWORD_BANK["মহাকাশ"]
    return [f"{topic_en} working", f"{topic_en} close up", f"{topic_en} engineering"]


GROQ_CANDIDATE_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]

# Curated VIRAL Everyday Engineering & "How Does It Work / Why Doesn't It..." topics
# (Proven highest CTR & watch-time across Bangladesh + West Bengal audiences — Wikipedia-verified!)
VIRAL_ENGINEERING_TOPICS = [
    # Trains, Metro & Railways
    ("Dead man's switch", "রেল ইঞ্জিনিয়ারিং", "ড্রাইভার অজ্ঞান হয়ে গেলে চলন্ত ট্রেন কীভাবে নিজেই থেমে যায় (VCD / Vigilance Control Device)"),
    ("Track ballast", "রেল ইঞ্জিনিয়ারিং", "রেললাইনের নিচে ধারালো পাথর কেন বিছানো থাকে, সমান কংক্রিট নয় কেন?"),
    ("Railway electrification", "রেল ইঞ্জিনিয়ারিং", "ইলেকট্রিক ট্রেনে একটিই ২৫,০০০ ভোল্টের তার — দ্বিতীয় তার কোথায় থাকে?"),
    ("Third rail", "মেট্রো ইঞ্জিনিয়ারিং", "মেট্রো রেলের নিচে ৭৫০ ভোল্টের গোপন থার্ড রেল কীভাবে বিদ্যুৎ দেয় ও নিরাপত্তা রাখে?"),
    ("Continuous welded rail", "রেল ইঞ্জিনিয়ারিং", "রেললাইনে ফাঁকা না থাকলেও প্রচণ্ড গরমে লাইন বেঁকে যায় না কেন?"),
    ("Guard rail (rail transport)", "রেল ইঞ্জিনিয়ারিং", "রেল ব্রিজের ওপর বাড়তি ২টি লোহার লাইন কেন লাগানো থাকে?"),
    ("Dynamic braking", "রেল ইঞ্জিনিয়ারিং", "৫,০০০ টনের চলন্ত ট্রেন ব্রেক ফেল করলে কীভাবে থামানো হয়?"),
    ("Wheelset (rail transport)", "রেল ইঞ্জিনিয়ারিং", "স্টিয়ারিং ছাড়াই বাঁকা রেললাইনে ট্রেন কীভাবে নিরাপদে মোড় নেয়?"),
    ("Shinkansen", "রেল ইঞ্জিনিয়ারিং", "বুলেট ট্রেনের নাক হাঁসের ঠোঁটের মতো লম্বা কেন ও ৩২০ কিমি গতিতে টানেল বুম কীভাবে ঠেকায়?"),
    ("Tunnel boring machine", "ইঞ্জিনিয়ারিং", "নদীর ১০০ ফুট নিচে বিশাল TBM মেশিন কীভাবে পানি না ঢুকিয়ে মেট্রোর সুড়ঙ্গ কাটে?"),
    # Aviation & Airplanes
    ("Aircraft tire", "এভিয়েশন", "৫০০ টনের বিমান ৩০০ কিমি/ঘণ্টা গতিতে রানওয়েতে নামলেও টায়ার ফাটে না কেন? (নাইট্রোজেন ও ২৪-প্লাই রাবার)"),
    ("Fuel tank", "এভিয়েশন", "বিমানের হাজার হাজার লিটার জ্বালানি পেটের বদলে পাতলা ডানার ভেতর রাখা হয় কেন?"),
    ("Plug door", "এভিয়েশন", "মাঝ আকাশে কেউ চেষ্টা করলেও বিমানের দরজা খোলা অসম্ভব কেন?"),
    ("Bird strike", "এভিয়েশন", "পাখি ধাক্কা মারলেও বিমানের ককপিটের কাচ ভেঙে যায় না কেন?"),
    ("Thrust reversal", "এভিয়েশন", "রানওয়েতে নামার পর বিমানের ইঞ্জিন হঠাৎ উল্টো দিকে খুলে যায় কেন?"),
    ("Lightning strike", "এভিয়েশন", "আকাশে বজ্রপাত লাগলেও বিমানে আগুন লাগে না ও যাত্রীরা নিরাপদ থাকে কেন? (Faraday Cage)"),
    ("Arresting gear", "এভিয়েশন", "সমুদ্রের মাঝে ছোট জাহাজে ৩০০ কিমি গতির যুদ্ধবিমান ২ সেকেন্ডে থামে কীভাবে?"),
    ("Flight recorder", "এভিয়েশন", "ভয়াবহ বিমান দুর্ঘটনা, আগুন ও সমুদ্রের গভীরেও ব্ল্যাক বক্স নষ্ট হয় না কেন?"),
    ("Ejection seat", "এভিয়েশন", "১০০০ কিমি গতিতে যুদ্ধবিমান থেকে পাইলট কীভাবে কাচ ভেঙে সেকেন্ডের মধ্যে বেরিয়ে আসে?"),
    # Ships & Submarines
    ("Submarine", "মেরিন ইঞ্জিনিয়ারিং", "কোনো জানলা ছাড়াই ঘন অন্ধকার সমুদ্রের নিচে নিউক্লিয়ার সাবমেরিন পথ চেনে কীভাবে? (SONAR ও Ballast Tank)"),
    ("Nuclear marine propulsion", "মেরিন ইঞ্জিনিয়ারিং", "সমুদ্রের নিচে মাসের পর মাস থাকা সাবমেরিনে অক্সিজেন ও খাবার পানি তৈরি হয় কীভাবে?"),
    ("Stuffing box", "মেরিন ইঞ্জিনিয়ারিং", "জাহাজের প্রপেলারের ছিদ্র দিয়ে সমুদ্রের পানি ভেতরে ঢুকে জাহাজ ডুবে যায় না কেন? (স্টাফিং বক্স ও সিক্রেট সিল)"),
    ("Anti-fouling paint", "মেরিন ইঞ্জিনিয়ারিং", "বিশ্বের প্রায় সব বড় জাহাজের নিচের অংশ লাল রং করা হয় কেন?"),
    ("Ship stability", "মেরিন ইঞ্জিনিয়ারিং", "বিশাল ঢেউ ও হাজার হাজার কনটেইনার নিয়েও কার্গো জাহাজ উল্টে যায় না কেন?"),
    ("Anchor", "মেরিন ইঞ্জিনিয়ারিং", "জাহাজে কোনো ব্রেক নেই — তবুও মাঝ সমুদ্রে লাখ টনের জাহাজ থামে কীভাবে?"),
    ("Nuclear-powered icebreaker", "মেরিন ইঞ্জিনিয়ারিং", "১০ ফুট পুরু কঠিন বরফ ভেঙে নিউক্লিয়ার আইসব্রেকার জাহাজ সামনে এগোয় কীভাবে?"),
    ("Bulbous bow", "মেরিন ইঞ্জিনিয়ারিং", "বড় জাহাজের সামনের নিচে বাল্বের মতো ফোলা অংশটা কেন থাকে?"),
    # Electricity, Power Grid & Mega-Civil Engineering
    ("Live-line working", "ইলেকট্রিক্যাল", "৪,০০,০০০ ভোল্টের খোলা হাই-ভোল্টেজ তারে হেলিকপ্টারে বসে মানুষ শক না খেয়ে কাজ করে কীভাবে?"),
    ("Overhead power line", "ইলেকট্রিক্যাল", "হাই-ভোল্টেজ ইলেকট্রিক টাওয়ারে পাখি বসলে বা বৃষ্টির সময় নিচে শক লাগে না কেন?"),
    ("Transformer", "ইলেকট্রিক্যাল", "পাড়ার ট্রান্সফরমার সবসময় গুনগুন শব্দ করে কেন আর এর ভেতরের বিশেষ তেল কী কাজ করে?"),
    ("Stockbridge damper", "ইলেকট্রিক্যাল", "হাই-ভোল্টেজ তারে ডাম্বেলের মতো ওজন আর কমলা রঙের বড় বল ঝোলানো থাকে কেন?"),
    ("Cofferdam", "সিভিল ইঞ্জিনিয়ারিং", "প্রচণ্ড স্রোতের গভীর নদীর নিচে কীভাবে ব্রিজের কংক্রিট পিলার তৈরি করা হয়? (Padma-style Tremie Pipe ও Cofferdam)"),
    ("Padma Bridge", "সিভিল ইঞ্জিনিয়ারিং", "প্রমত্তা পদ্মার প্রচণ্ড স্রোত ও কাদার ভেতর ১২০ মিটার গভীর পাইলিং কীভাবে করা হয়েছিল?"),
    ("Tuned mass damper", "সিভিল ইঞ্জিনিয়ারিং", "ভয়াবহ ভূমিকম্প ও ঝড়েও আকাশচুম্বী ভবন ভেঙে পড়ে না কেন? (ভেতরের বিশাল স্টিলের গোলক)"),
    ("Submarine communications cable", "টেকনোলজি", "আমাদের মোবাইলের ৯৯% ইন্টারনেট স্যাটেলাইট নয়, সমুদ্রের নিচের চুলের মতো তার দিয়ে আসে কীভাবে?"),
    ("Elevator", "ইঞ্জিনিয়ারিং", "লিফটের সব তার ছিঁড়ে গেলেও ভেতরের মানুষ বেঁচে যায় কীভাবে? (Elisha Otis সেফটি ব্রেক)"),
    ("Hoover Dam", "সিভিল ইঞ্জিনিয়ারিং", "বিশাল বাঁধের কংক্রিট জমতে ১০০ বছর লাগত — ইঞ্জিনিয়াররা বরফপানি দিয়ে কীভাবে তা জমালেন?"),
    ("Oil platform", "মেরিন ইঞ্জিনিয়ারিং", "কয়েক হাজার ফুট গভীর উত্তাল সমুদ্রের মাঝখানে বিশাল তেল খনি দাঁড়িয়ে থাকে কীভাবে?"),
    ("Lightning rod", "ইলেকট্রিক্যাল", "আকাশচুম্বী ভবনে বাজ পড়লে সেটি কীভাবে মাটির নিচে নিরাপদে পাঠিয়ে দেওয়া হয়?"),
    ("Expansion joint", "সিভিল ইঞ্জিনিয়ারিং", "বড় ব্রিজ ও ফ্লাইওভারের মাঝখানে লোহার দাঁতের মতো ফাঁকা রাখা হয় কেন?"),
    ("SpaceX reusable launch system", "মহাকাশ টেক", "মহাকাশে যাওয়ার পর বিশাল রকেট আবার উল্টো হয়ে সোজা হয়ে পৃথিবীতে ল্যান্ড করে কীভাবে?"),
    ("Air conditioning", "বিজ্ঞান ও টেক", "একটি ছোট্ট AC মেশিন ঘরের গরম বাতাসকে কীভাবে মুহূর্তেই বরফের মতো ঠান্ডা করে?"),
]

# Curated evergreen, monetization-safe, Wikipedia-verified real topics
# (History, Space, Deep Sea, Ancient Civilizations, Engineering, Science)
EVERGREEN_TOPICS = []  # excluded: engineering WHY/HOW only

# ---- 12 proven one-word Bangla roots used to measure REAL YouTube search demand (0 quota, 0 key) ----
VIRAL_ROOTS_BN = [
    "ট্রেন", "বিমান", "জাহাজ", "সাবমেরিন", "ব্রিজ", "রেল", "মেট্রো", "টানেল",
    "বিদ্যুৎ", "লিফট", "রকেট", "রেলগাড়ি",
]

# Top comment on every video = a debate/bait question. Comments are a direct "recommend wider" signal.
COMMENT_LOOPS_BN = [
    "🤔 তোমার কি মনে হয় — এই ব্যবস্থাটা ছাড়া কী হতো? কমেন্টে বলো!",
    "🚆 তুমি কি এটা জানতে? 'হ্যাঁ' বা 'না' লিখে জানাও!",
    "😱 কোন তথ্যটা তোমাকে সবচেয়ে বেশি অবাক করেছে? নম্বর দিয়ে বলো — ১, ২ নাকি ৩?",
    "⚡ পরের ভিডিও কোনটার ওপর চাও? ট্রেন, বিমান, জাহাজ নাকি ব্রিজ — লিখে দাও!",
    "🤯 এটা কি স্কুল-কলেজে কখনো পড়ানো হয়েছে? সত্যি বলো 👇",
    "📢 তোমার বন্ধুকে পাঠাও — সে কি এটা জানে? ট্যাগ করে দেখো!",
    "🧠 একটা প্রশ্ন: তুমি হলে কী সমাধান করতে? মজার উত্তর দাও 👇",
    "👀 ভিডিওটা শেষ পর্যন্ত দেখেছ? 'দেখেছি' লিখো — দেখি কতজন পৌঁছায়!",
]


def comment_loop_for(topic_key: str) -> str:
    """Deterministic pick so two hook-variants of one topic share the same comment bait."""
    return COMMENT_LOOPS_BN[sha_seed(topic_key) % len(COMMENT_LOOPS_BN)]


BDT_TZ = dt.timezone(dt.timedelta(hours=6))

BLOCKED_KEYWORDS = [
    "crypto", "bitcoin", "stock tip", "invest", "forex", "cure cancer",
    "medical diagnosis", "weight loss pill", "election", "lawsuit",
    "animal rescue", "abused puppy", "politics", "gambling", "casino",
]

# ---------------------------------------------------------------------------
# Logging & Utility Helpers
# ---------------------------------------------------------------------------


def log(msg: str) -> None:
    ts = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def sha_seed(text: str) -> int:
    """Stable (not salted like hash()) 31-bit seed so hook variants render bit-identically."""
    return int(hashlib.sha1(str(text).encode("utf-8")).hexdigest()[:8], 16)


def channel_niche() -> str:
    """'eng' (engineering WHY/HOW — the proven winner on this channel) or 'mix'."""
    v = os.getenv("CHANNEL_NICHE", "eng").strip().lower()
    return "eng"  # this channel never switches to history/mystery topics


def parse_bdt_hhmm(hhmm: str) -> dt.datetime | None:
    """'19:00' -> aware Asia/Dhaka datetime for today."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(hhmm or ""))
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return dt.datetime.now(BDT_TZ).replace(hour=hh, minute=mm, second=0, microsecond=0)


def run_cmd(cmd: list[str], check: bool = True, capture: bool = True) -> subprocess.CompletedProcess[str]:
    if capture:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    else:
        res = subprocess.run(cmd, text=True)
    if check and res.returncode != 0:
        err_tail = (res.stderr or "")[-1200:]
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd[:6])}...\n{err_tail}")
    return res


def probe_media_duration_strict(path: Path) -> float | None:
    """Strict probe: returns None when ffprobe cannot read a valid container (truncated/HTML file)."""
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=40,
        )
        val = (res.stdout or "").strip()
        if res.returncode != 0 or not val:
            return None
        dur = float(val)
        return dur if dur > 0.25 else None
    except Exception:
        return None


def get_media_duration(path: Path) -> float:
    res = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    val = res.stdout.strip()
    try:
        dur = float(val)
        return max(0.5, dur)
    except ValueError:
        return 3.0


def load_history() -> dict[str, Any]:
    if HISTORY_FILE.exists():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("used_topics", [])
                data.setdefault("uploads", [])
                data.setdefault("channel_stats", [])
                data.setdefault("demand_cache", {})
                return data
        except Exception as exc:
            raise RuntimeError("history.json invalid; refusing duplicate upload") from exc
    return {"used_topics": [], "uploads": [], "channel_stats": [], "demand_cache": {}}


def save_history(history: dict[str, Any]) -> None:
    HISTORY_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def sanitize_youtube_text(text: str, max_len: int, single_line: bool = False) -> str:
    cleaned = str(text or "").replace("<", "").replace(">", "").strip()
    if single_line:
        cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def sanitize_youtube_tags(tags: list[str]) -> list[str]:
    """Pack maximum unique SEO tags while strictly obeying YouTube API's 500-char quote-aware tag limit."""
    out: list[str] = []
    total = 0
    seen: set[str] = set()
    for raw in tags:
        t = re.sub(r"[<>\"#,]", "", str(raw or "")).strip()
        if not t or len(t) > 60:
            continue
        key = t.lower()
        if key in seen:
            continue
        # YouTube Data API v3 wraps multi-word tags in quotes (+2) when enforcing its 500-char limit!
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if total + cost > 480:
            continue
        seen.add(key)
        out.append(t)
        total += cost
    return out


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (s[:40] or "video")


def format_timestamp_yt(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_timestamp_ass(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    s, cs = divmod(cs, 100)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def detect_bangla_font() -> tuple[str, str | None]:
    """Return (font_family_name, optional_ttf_path) with strong Bangla support."""
    preferred = [
        "Hind Siliguri",
        "Noto Sans Bengali",
        "Kalpurush",
        "SolaimanLipi",
        "Mukti",
        "Lohit Bengali",
        "FreeSans",
    ]
    available: dict[str, str] = {}
    try:
        res = run_cmd(["fc-list", ":lang=bn", "-f", "%{family}|%{file}\n"], check=False)
        for line in res.stdout.splitlines():
            if "|" not in line:
                continue
            fam_part, fpath = line.split("|", 1)
            fpath = fpath.strip()
            for fam in fam_part.split(","):
                fam_clean = fam.strip()
                if fam_clean:
                    if fam_clean not in available or ("Bold" in fpath and "Bold" not in available[fam_clean]):
                        available[fam_clean] = fpath
    except Exception:
        pass

    for pref in preferred:
        for fam, fpath in available.items():
            if pref.lower() == fam.lower() or pref.lower() in fam.lower():
                log(f"Detected Bangla font: {fam} ({fpath or 'system'})")
                return fam, (fpath if fpath and Path(fpath).exists() else None)

    if available:
        fam, fpath = next(iter(available.items()))
        log(f"Detected fallback Bangla font: {fam} ({fpath})")
        return fam, (fpath if fpath and Path(fpath).exists() else None)

    log("Warning: no Bengali font found in fc-list; defaulting to 'Noto Sans Bengali'")
    return "Noto Sans Bengali", None


# ---------------------------------------------------------------------------
# Multi-Provider LLM Client (Gemini primary + Groq fallback + auto-discovery)
# ---------------------------------------------------------------------------


def extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    # Strip markdown fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]

    # Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Remove common trailing commas before } or ]
        repaired = re.sub(r",\s*([}\]])", r"\1", text)
        # Escape raw control newlines inside string values cautiously
        return json.loads(repaired)


def _discover_gemini_models(api_key: str) -> list[str]:
    try:
        r = requests.get(
            f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
            timeout=20,
        )
        if r.status_code != 200:
            return []
        models = r.json().get("models", [])
        found: list[str] = []
        for m in models:
            name = str(m.get("name", "")).replace("models/", "")
            methods = m.get("supportedGenerationMethods", [])
            if "generateContent" not in methods:
                continue
            low = name.lower()
            if any(bad in low for bad in ("image", "tts", "audio", "embedding", "vision", "pro", "argon", "carbon")):
                continue
            if "flash" in low or "hydrogen" in low or "gemma" in low:
                found.append(name)
        return sorted(found, reverse=True)[:6]
    except Exception:
        return []


_WORKING_GEMINI_MODEL: str | None = None


def _call_gemini(prompt: str, system: str, api_key: str, max_tokens: int = 8192) -> str:
    global _WORKING_GEMINI_MODEL
    tried: set[str] = set()
    candidates = list(GEMINI_CANDIDATE_MODELS)
    if _WORKING_GEMINI_MODEL:
        candidates = [_WORKING_GEMINI_MODEL] + [m for m in candidates if m != _WORKING_GEMINI_MODEL]

    for attempt_round in range(2):
        for model in candidates:
            if model in tried:
                continue
            tried.add(model)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            payload = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.72,
                    "maxOutputTokens": max_tokens,
                    "responseMimeType": "application/json",
                },
            }
            try:
                resp = requests.post(url, json=payload, timeout=90)
                if resp.status_code == 200:
                    data = resp.json()
                    cands = data.get("candidates", [])
                    if cands:
                        parts = cands[0].get("content", {}).get("parts", [])
                        txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                        if txt:
                            _WORKING_GEMINI_MODEL = model
                            log(f"LLM response received from Gemini ({model})")
                            return txt
                elif resp.status_code == 429:
                    log(f"Gemini ({model}) rate-limited (429), trying next model...")
                    time.sleep(2)
                elif resp.status_code in (400, 403, 404):
                    err_msg = resp.text[:180].replace("\n", " ")
                    log(f"Gemini ({model}) unavailable ({resp.status_code}): {err_msg}")
                else:
                    log(f"Gemini ({model}) HTTP {resp.status_code}")
            except Exception as exc:
                log(f"Gemini ({model}) request error: {exc}")

        if attempt_round == 0:
            discovered = _discover_gemini_models(api_key)
            if discovered:
                candidates = [m for m in discovered if m not in tried]
            else:
                break

    raise RuntimeError("All Gemini free-tier models failed.")


def _discover_groq_models(api_key: str) -> list[str]:
    try:
        r = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        found = []
        for m in r.json().get("data", []):
            mid = str(m.get("id", ""))
            low = mid.lower()
            if any(b in low for b in ("whisper", "guard", "tts", "orpheus", "safeguard", "vision")):
                continue
            found.append(mid)
        return found[:6]
    except Exception:
        return []


def _call_groq(prompt: str, system: str, api_key: str, max_tokens: int = 7500) -> str:
    tried: set[str] = set()
    candidates = list(GROQ_CANDIDATE_MODELS)

    for attempt_round in range(2):
        for model in candidates:
            if model in tried:
                continue
            tried.add(model)
            payload = {
                "model": model,
                "temperature": 0.72,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=90,
                )
                if resp.status_code == 200:
                    txt = resp.json()["choices"][0]["message"]["content"].strip()
                    if txt:
                        log(f"LLM response received from Groq ({model})")
                        return txt
                elif resp.status_code == 400 and "response_format" in resp.text:
                    # Retry without strict json_object flag
                    payload.pop("response_format", None)
                    resp2 = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                        timeout=90,
                    )
                    if resp2.status_code == 200:
                        txt = resp2.json()["choices"][0]["message"]["content"].strip()
                        if txt:
                            log(f"LLM response received from Groq ({model})")
                            return txt
                else:
                    log(f"Groq ({model}) HTTP {resp.status_code}: {resp.text[:160]}")
            except Exception as exc:
                log(f"Groq ({model}) request error: {exc}")

        if attempt_round == 0:
            discovered = _discover_groq_models(api_key)
            candidates = [m for m in discovered if m not in tried]
            if not candidates:
                break

    raise RuntimeError("All Groq free-tier models failed.")


def generate_json_with_llm(prompt: str, system: str, max_tokens: int = 8192) -> dict[str, Any]:
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not gemini_key and not groq_key:
        raise RuntimeError("Missing both GEMINI_API_KEY and GROQ_API_KEY!")

    errors: list[str] = []
    for retry in range(2):
        full_prompt = prompt if retry == 0 else (
            prompt + "\n\nCRITICAL: Return ONLY one valid, properly escaped RFC-8259 JSON object. No markdown, no comments."
        )
        if gemini_key:
            try:
                raw = _call_gemini(full_prompt, system, gemini_key, max_tokens=max_tokens)
                return extract_json_object(raw)
            except Exception as exc:
                errors.append(f"Gemini(try {retry+1}): {exc}")
                log(f"Gemini parse/call error: {exc}")

        if groq_key:
            try:
                raw = _call_groq(full_prompt, system, groq_key, max_tokens=min(max_tokens, 7000))
                return extract_json_object(raw)
            except Exception as exc:
                errors.append(f"Groq(try {retry+1}): {exc}")
                log(f"Groq parse/call error: {exc}")

        time.sleep(2)

    raise RuntimeError("LLM JSON generation failed:\n" + "\n".join(errors))


# ---------------------------------------------------------------------------
# YouTube OAuth & Data API v3 (Pure Requests — No Heavy SDK Needed)
# ---------------------------------------------------------------------------


def _clean_secret(name: str) -> str:
    val = os.getenv(name, "").strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1].strip()
    return re.sub(r"\s+", "", val)


def get_youtube_access_token() -> str:
    client_id = _clean_secret("YOUTUBE_CLIENT_ID")
    client_secret = _clean_secret("YOUTUBE_CLIENT_SECRET")
    refresh_token = _clean_secret("YOUTUBE_REFRESH_TOKEN")
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Missing YouTube OAuth secrets (YOUTUBE_CLIENT_ID / SECRET / REFRESH_TOKEN).")

    resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        err_body = resp.text[:350]
        if "invalid_grant" in err_body:
            hint = (
                "FIX (7-day rule): a refresh token created while the Google OAuth app was in 'Testing' mode expires "
                "after exactly 7 days. 1) Google Cloud Console -> Google Auth Platform / OAuth consent screen -> "
                "Publishing status -> click 'Publish app' so it becomes 'In production' (unverified is fine for your own app). "
                "2) Then mint a NEW refresh token with Google OAuth Playground (gear icon -> 'Use your own OAuth credentials' "
                "-> paste the SAME YOUTUBE_CLIENT_ID & SECRET -> authorize youtube.upload scope -> exchange for tokens) "
                "and update the YOUTUBE_REFRESH_TOKEN secret in GitHub. Tokens created while 'In production' do NOT expire "
                "after 7 days. NOTE: publishing the app alone does NOT extend an old token - you MUST create a new one."
            )
        elif "unauthorized_client" in err_body:
            hint = (
                "In OAuth Playground (developers.google.com/oauthplayground), open the gear icon (⚙️), "
                "check 'Use your own OAuth credentials', paste the EXACT SAME YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET, "
                "and THEN re-authorize to generate a matching YOUTUBE_REFRESH_TOKEN."
            )
        else:
            hint = "Check that YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN are correct and not expired."
        raise RuntimeError(f"YouTube OAuth token refresh failed ({resp.status_code}): {err_body}\nTip: {hint}")
    return resp.json()["access_token"]


def fetch_recent_video_stats(history: dict[str, Any], max_ids: int = 24) -> list[dict[str, Any]]:
    """One YouTube call -> live stats of every recent upload + a snapshot row stored in history.

    This is the ONLY way to know WHY one Short gets 700 views and another gets 0:
    we compare like-rate + views-per-day + velocity BETWEEN our own videos and feed the
    winner's traits (category, hook shape, duration) back into the next topic & script.
    """
    rows = [u for u in history.get("uploads", []) if isinstance(u, dict) and u.get("youtube_id")][-max_ids:]
    ids = [str(u["youtube_id"]) for u in rows]
    if not ids:
        return []
    try:
        token = get_youtube_access_token()
        r = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet,statistics,status,contentDetails", "id": ",".join(ids)},
            headers={"Authorization": f"Bearer {token}"},
            timeout=25,
        )
        if r.status_code != 200:
            log(f"⚠️ Stats pull failed ({r.status_code}): {r.text[:160]}")
            return []
        items = r.json().get("items", [])
    except Exception as exc:
        log(f"Stats pull skipped: {exc}")
        return []

    pub_map = {str(u.get("youtube_id")): u for u in rows}
    now_d = dt.datetime.now(dt.timezone.utc)
    snap: list[dict[str, Any]] = []
    for it in items:
        vid = str(it.get("id", ""))
        u = pub_map.get(vid, {})
        st = it.get("statistics", {}) or {}
        views = int(st.get("viewCount", 0) or 0)
        likes = int(st.get("likeCount", 0) or 0)
        comments = int(st.get("commentCount", 0) or 0)
        raw = str(u.get("date_utc", "") or "")
        try:
            d0 = dt.datetime.strptime(raw[:8], "%Y%m%d").replace(tzinfo=dt.timezone.utc)
            age = max(0.25, (now_d - d0).total_seconds() / 86400.0)
        except Exception:
            age = 3.0
        priv = str((it.get("status") or {}).get("privacyStatus", "") or "")
        snap.append({
            "video_id": vid,
            "title": str((it.get("snippet") or {}).get("title", ""))[:90],
            "type": str(u.get("type", "")),
            "topic_en": str(u.get("topic_en", "")),
            "category_bn": str(u.get("category_bn", "")),
            "hook_overlay_bn": str(u.get("hook_overlay_bn", "")),
            "duration_sec": u.get("duration_sec", 0),
            "views": views,
            "likes": likes,
            "comments": comments,
            "like_rate": round((likes / views) * 100, 2) if views > 0 else 0.0,
            "age_days": round(age, 2),
            "views_per_day": round(views / age, 1),
            "velocity": round(views / (age ** 0.55), 2),
            "privacy": priv,
            "video_url": ("https://youtube.com/shorts/" if u.get("type") != "long" else "https://youtu.be/") + vid,
        })

    if snap:
        history.setdefault("channel_stats", []).append({
            "ts_utc": now_d.strftime("%Y%m%d%H%M"),
            "videos": snap,
        })
        history["channel_stats"] = history["channel_stats"][-40:]
        # Winning categories -> niche lock learns from REAL results, not guesses
        by_cat: dict[str, float] = {}
        for s in snap:
            c = str(s.get("category_bn", "")).strip()
            if c:
                by_cat[c] = by_cat.get(c, 0.0) + float(s["velocity"])
        if by_cat:
            history["winning_categories"] = [c for c, _ in sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)][:4]
        tot_views = sum(s["views"] for s in snap)
        tot_vpd = sum(s["views_per_day"] for s in snap)
        log(f"📊 Channel snapshot: {len(snap)} videos | মোট ভিউ {tot_views} | গড়ে দিনে {tot_vpd:.0f} ভিউ")
        for s in sorted(snap, key=lambda x: x["velocity"], reverse=True)[:6]:
            log(f"   · {s['views']:>6} ভিউ ({s['views_per_day']}/দিন, লাইক-রেট {s['like_rate']}%) — {s['title'][:52]}")
    return snap


def fetch_channel_performance_summary(history: dict[str, Any]) -> str:
    """Feedback loop: tell the LLM which of OUR videos actually spread and which died, and why."""
    snap = fetch_recent_video_stats(history)
    if not snap:
        return ("এখনো চ্যানেলে ভরসাযোগ্য ভিউ-ডেটা নেই। এই চ্যানেলের প্রমাণিত জয়ী ধরন হলো দৈনন্দিন ইঞ্জিনিয়ারিং "
                "'কেন / কীভাবে' — ট্রেন, বিমান, জাহাজ, সেতু, বিদ্যুৎ। ওই ধাঁচেই সবচেয়ে ধাক্কা দেওয়া প্রশ্ন বাছো।")

    ranked = sorted(snap, key=lambda x: x["velocity"], reverse=True)
    winners = [s for s in ranked if s["views"] >= max(120, ranked[0]["views"] * 0.25)][:4]
    losers = [s for s in ranked if s["views"] <= max(15, ranked[0]["views"] * 0.03)][:4]
    lines: list[str] = [
        "📊 আমার চ্যানেলের আসল ফলাফল (ভিউ-ভেলোসিটি = ভিউ / বয়স^0.55) — এটাই একমাত্র সত্য, অনুমান নয়:",
    ]
    for s in ranked[:6]:
        lines.append(
            f"- {s['title'][:60]} | টপিক: {s['topic_en']} [{s['category_bn']}] | ভিউ {s['views']} "
            f"(দিনে {s['views_per_day']}), লাইক {s['likes']} ({s['like_rate']}%), কমেন্ট {s['comments']}, বয়স {s['age_days']} দিন"
        )
    if winners:
        wcats = ", ".join(sorted({w["category_bn"] for w in winners if w["category_bn"]}))
        lines.append(
            f"✅ জিতেছে এইগুলো — ক্যাটাগরি: {wcats}। এদের প্রশ্ন-ধাঁচ/হুক কাঠামো কপি করো, টপিক নতুন হবে।"
        )
    if losers:
        lcat = ", ".join(sorted({l["category_bn"] for l in losers if l["category_bn"]}))
        lines.append(
            f"❌ মরে গেছে এইগুলো — ক্যাটাগরি: {lcat or 'বিবিধ'}। এই ধাঁচ এড়িয়ে চলো।"
        )
    lines.append(
        "সিদ্ধান্ত: জয়ী ভিডিওর **ধাঁচ ও ক্যাটাগরির কাছাকাছি কিন্তু একদম নতুন টপিক** বাছো — একই টপিক কখনো রিপিট নয়।"
    )
    return "\n".join(lines)


def compute_scheduled_publish_at(
    delay_min: int = 5,
    target_bdt_hhmm: str = "",
    now_utc: dt.datetime | None = None,
) -> tuple[str, str]:
    """
    Compute RFC-3339 UTC `status.publishAt` timestamp so YouTube gets >=5 minutes to finish
    HD encoding, Shorts classification & custom thumbnail attachment BEFORE going Public!
      - If `target_bdt_hhmm` (e.g. '19:00') is 5..45 minutes ahead in Asia/Dhaka (UTC+6),
        lock to that EXACT peak minute!
      - Otherwise (late cron or manual run), schedule `now + max(5, delay_min)` minutes
        (with a small +35s buffer for upload time, rounded to clean :00 seconds).
    Returns: (iso_utc_z, human_bdt_str)
    """
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    bdt_tz = dt.timezone(dt.timedelta(hours=6))
    min_delay = max(5, int(delay_min))

    chosen_utc: dt.datetime | None = None
    tstr = str(target_bdt_hhmm or "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", tstr):
        hh, mm = (int(x) for x in tstr.split(":"))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            now_bdt = now.astimezone(bdt_tz)
            cand_bdt = now_bdt.replace(hour=hh, minute=mm, second=0, microsecond=0)
            diff_sec = (cand_bdt.astimezone(dt.timezone.utc) - now).total_seconds()
            # Handle midnight rollover cleanly if ever scheduled near 00:00 BDT
            if diff_sec < -43200:
                cand_bdt += dt.timedelta(days=1)
                diff_sec = (cand_bdt.astimezone(dt.timezone.utc) - now).total_seconds()
            if (min_delay * 60) <= diff_sec <= (45 * 60):
                chosen_utc = cand_bdt.astimezone(dt.timezone.utc)

    if chosen_utc is None:
        raw = now + dt.timedelta(minutes=min_delay, seconds=35)
        # Round cleanly up to the next whole minute so seconds are :00 and always >= min_delay
        if raw.second > 0 or raw.microsecond > 0:
            raw = raw.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        else:
            raw = raw.replace(microsecond=0)
        chosen_utc = raw

    iso_z = chosen_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    bdt_label = chosen_utc.astimezone(bdt_tz).strftime("%Y-%m-%d %I:%M %p BDT")
    return iso_z, bdt_label


def verify_uploaded_video_status(token: str, video_id: str) -> dict[str, str]:
    """Read back REAL YouTube server visibility/processing status right after upload (never guess!)."""
    out = {"privacyStatus": "?", "publishAt": "", "uploadStatus": "?", "processingStatus": "?", "reason": ""}
    try:
        r = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "status,processingDetails", "id": video_id},
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if r.status_code == 200:
            items = r.json().get("items", [])
            if items:
                st = items[0].get("status", {})
                pd = items[0].get("processingDetails", {})
                out["privacyStatus"] = str(st.get("privacyStatus", "?"))
                out["publishAt"] = str(st.get("publishAt", ""))
                out["uploadStatus"] = str(st.get("uploadStatus", "?"))
                out["processingStatus"] = str(pd.get("processingStatus", "?"))
                out["reason"] = str(st.get("rejectionReason") or st.get("failureReason") or "")
    except Exception as exc:
        log(f"⚠️ Status read-back skipped: {exc}")
    return out


def upload_video_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    privacy_status: str = "unlisted",
    thumbnail_path: Path | None = None,
    is_short: bool = False,
    publish_delay_min: int = 5,
    target_bdt_time: str = "",
) -> tuple[str, dict[str, str]]:
    """
    Upload video to YouTube via resumable Data API v3.
    When privacy_status == 'public' and publish_delay_min > 0:
      -> Uploads as SCHEDULED (privacyStatus='private' + status.publishAt) so YouTube finishes
         HD processing, Shorts 9:16 indexing & custom thumbnail BEFORE going Public!
    Returns (video_id, info_dict).
    """
    token = get_youtube_access_token()
    file_size = video_path.stat().st_size
    req_privacy = "private"  # never insert directly as public/unlisted
    if req_privacy not in ("public", "unlisted", "private"):
        req_privacy = "unlisted"

    clean_title = sanitize_youtube_text(title, 98, single_line=True)
    if is_short and "#shorts" not in clean_title.lower():
        if len(clean_title) <= 78:
            clean_title = f"{clean_title} #shorts #shortsfeed"
        elif len(clean_title) <= 90:
            clean_title = f"{clean_title} #shorts"
    clean_desc = sanitize_youtube_text(description, 4900, single_line=False)
    clean_tags = sanitize_youtube_tags(tags)

    use_schedule = False  # publishAt only AFTER successful upload
    publish_at_utc = ""
    publish_at_bdt = ""
    if use_schedule:
        publish_at_utc, publish_at_bdt = compute_scheduled_publish_at(
            delay_min=int(publish_delay_min), target_bdt_hhmm=target_bdt_time
        )

    def _init_session(include_synthetic_flag: bool, sched_iso: str) -> str:
        eff_privacy = "private" if sched_iso else req_privacy
        status_obj: dict[str, Any] = {
            "privacyStatus": eff_privacy,
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
            "publicStatsViewable": True,
        }
        if sched_iso:
            status_obj["publishAt"] = sched_iso
        if include_synthetic_flag:
            status_obj["containsSyntheticMedia"] = True

        metadata = {
            "snippet": {
                "title": clean_title,
                "description": clean_desc,
                "tags": clean_tags,
                "categoryId": "27",  # Education (matches top viral Bangla engineering/facts channels!)
                "defaultLanguage": "bn",
                "defaultAudioLanguage": "bn",
            },
            "status": status_obj,
        }
        init_resp = requests.post(
            "https://www.googleapis.com/upload/youtube/v3/videos",
            params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": "true"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(file_size),
                "X-Upload-Content-Type": "video/mp4",
            },
            json=metadata,
            timeout=45,
        )
        if init_resp.status_code not in (200, 201):
            raise RuntimeError(f"YouTube upload init failed ({init_resp.status_code}): {init_resp.text[:400]}")
        loc = init_resp.headers.get("Location")
        if not loc:
            raise RuntimeError("YouTube resumable upload did not return Location header.")
        return loc

    active_sched = publish_at_utc
    try:
        upload_url = _init_session(include_synthetic_flag=True, sched_iso=active_sched)
    except RuntimeError as exc:
        msg = str(exc)
        if "invalidPublishAt" in msg or "publishAt" in msg:
            log("⚠️ publishAt retry with +8 min safety buffer...")
            active_sched, publish_at_bdt = compute_scheduled_publish_at(delay_min=max(8, int(publish_delay_min) + 3))
            try:
                upload_url = _init_session(include_synthetic_flag=True, sched_iso=active_sched)
            except RuntimeError:
                raise RuntimeError("publishAt unsupported; upload remains private")
        elif "containsSyntheticMedia" in msg or "400" in msg:
            log("Retrying YouTube upload init without containsSyntheticMedia flag...")
            upload_url = _init_session(include_synthetic_flag=False, sched_iso=active_sched)
        else:
            raise

    chunk_size = 8 * 1024 * 1024  # 8 MiB (multiple of 256 KiB)
    mode_lbl = f"SCHEDULED -> {publish_at_bdt}" if active_sched else req_privacy
    log(f"Uploading {video_path.name} ({file_size / (1024*1024):.1f} MB) to YouTube [{mode_lbl}]...")
    video_id = ""
    with video_path.open("rb") as fh:
        offset = 0
        while offset < file_size:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            end = offset + len(chunk) - 1
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Length": str(len(chunk)),
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {offset}-{end}/{file_size}",
            }
            resp = None
            for attempt in range(4):
                try:
                    resp = requests.put(upload_url, headers=headers, data=chunk, timeout=180)
                    if resp.status_code in (200, 201, 308):
                        break
                    log(f"Upload chunk retry {attempt+1} (HTTP {resp.status_code})")
                except Exception as exc:
                    log(f"Upload chunk network retry {attempt+1}: {exc}")
                time.sleep(3 * (attempt + 1))

            if resp is None or resp.status_code not in (200, 201, 308):
                code = resp.status_code if resp is not None else "no-response"
                body = resp.text[:300] if resp is not None else ""
                raise RuntimeError(f"YouTube chunk upload failed at byte {offset}: {code} {body}")

            offset = end + 1
            pct = (offset / file_size) * 100
            log(f"  Upload progress: {pct:.0f}%")
            if resp.status_code in (200, 201):
                video_id = resp.json().get("id", "")

    if not video_id:
        raise RuntimeError("Upload finished without returning a YouTube video ID.")

    log(f"✅ Uploaded to YouTube: https://youtu.be/{video_id} ({mode_lbl})")

    # Upload custom thumbnail — now supports BOTH Long 16:9 AND Short 9:16 covers (Nov 2026 YouTube API update!)
    thumb_ok = False
    if thumbnail_path and thumbnail_path.exists():
        if is_short:
            # Brief processing wait (max ~40s) so Shorts custom 9:16 thumbnail attaches cleanly before publishAt!
            log("⏳ Waiting briefly for Shorts processing before attaching clean 9:16 cover...")
            for _ in range(4):
                time.sleep(10)
                st_chk = verify_uploaded_video_status(token, video_id)
                if st_chk.get("processingStatus") == "succeeded":
                    break
        try:
            thumb_bytes = thumbnail_path.read_bytes()
            tr = requests.post(
                "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                params={"videoId": video_id, "uploadType": "media"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "image/jpeg",
                },
                data=thumb_bytes,
                timeout=60,
            )
            if tr.status_code in (200, 201):
                thumb_ok = True
                log(f"✅ Custom {'9:16 Shorts cover' if is_short else '16:9 thumbnail'} uploaded to YouTube!")
            else:
                log(f"⚠️ Thumbnail skipped ({tr.status_code}): {tr.text[:220]} "
                    "(Phone/intermediate verification or processing wait may be required.)")
        except Exception as exc:
            log(f"⚠️ Thumbnail upload error (non-fatal): {exc}")

    # Read back ACTUAL YouTube server status so RUN_SUMMARY.md confirms visibility 100%
    srv = verify_uploaded_video_status(token, video_id)
    log(f"🔍 Verified YouTube status: privacy={srv['privacyStatus']} | upload={srv['uploadStatus']} | proc={srv['processingStatus']} | publishAt={srv['publishAt'] or '-'}")
    info = {
        "scheduled_bdt": publish_at_bdt if active_sched else "",
        "publish_at_utc": srv["publishAt"] or active_sched,
        "server_privacy": srv["privacyStatus"],
        "upload_status": srv["uploadStatus"],
        "processing_status": srv["processingStatus"],
        "reason": srv["reason"],
        "thumb_uploaded": "yes" if thumb_ok else "no",
    }
    return video_id, info


# ---------------------------------------------------------------------------
# No other platform delivery
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Fact & Real-Photo Research Engine (Wikipedia + Wikimedia + NASA)
# ---------------------------------------------------------------------------


def _wiki_headers() -> dict[str, str]:
    return {"User-Agent": USER_AGENT, "Accept": "application/json"}


def fetch_wikipedia_facts(topic_title: str) -> dict[str, Any]:
    """Fetch verified summary, extract, source URL, and real public images from Wikipedia."""
    encoded = urllib.parse.quote(topic_title.replace(" ", "_"))
    info: dict[str, Any] = {
        "title": topic_title,
        "extract": "",
        "url": f"https://en.wikipedia.org/wiki/{encoded}",
        "images": [],
    }
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}",
            headers=_wiki_headers(),
            timeout=20,
        )
        if r.status_code == 200:
            data = r.json()
            info["title"] = data.get("title", topic_title)
            info["extract"] = data.get("extract", "")
            page_url = data.get("content_urls", {}).get("desktop", {}).get("page")
            if page_url:
                info["url"] = page_url
            orig = data.get("originalimage", {})
            if orig.get("source") and orig.get("width", 0) >= 600:
                if not orig["source"].lower().endswith((".svg", ".gif", ".tif", ".tiff")):
                    info["images"].append({
                        "url": orig["source"],
                        "credit": f"Wikimedia Commons / Wikipedia ({info['title']})",
                    })
    except Exception as exc:
        log(f"Wikipedia summary warning ({topic_title}): {exc}")

    # Longer plain-text intro/sections (up to ~4000 chars for deep long-form accuracy)
    try:
        r2 = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "titles": info["title"],
                "prop": "extracts",
                "explaintext": 1,
                "exchars": 4200,
                "redirects": 1,
            },
            headers=_wiki_headers(),
            timeout=20,
        )
        if r2.status_code == 200:
            pages = r2.json().get("query", {}).get("pages", {})
            for p in pages.values():
                ext = p.get("extract", "")
                if len(ext) > len(info["extract"]):
                    info["extract"] = ext
    except Exception:
        pass

    # Pull real article media images
    try:
        enc2 = urllib.parse.quote(info["title"].replace(" ", "_"))
        rm = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/media-list/{enc2}",
            headers=_wiki_headers(),
            timeout=20,
        )
        if rm.status_code == 200:
            for item in rm.json().get("items", []):
                if item.get("type") != "image":
                    continue
                srcset = item.get("srcset", [])
                best_url = ""
                if srcset:
                    best_url = srcset[-1].get("src", "")
                if not best_url:
                    continue
                if best_url.startswith("//"):
                    best_url = "https:" + best_url
                low = best_url.lower()
                if any(bad in low for bad in (".svg", ".gif", "icon", "logo", "flag_of", "commons-logo", "diagram", "locator_map", "wikisource")):
                    continue
                if best_url not in [x["url"] for x in info["images"]]:
                    info["images"].append({
                        "url": best_url,
                        "credit": f"Wikimedia Commons ({info['title']})",
                    })
                if len(info["images"]) >= 12:
                    break
    except Exception:
        pass

    return info


def fetch_on_this_day_candidates() -> list[tuple[str, str, str]]:
    """Fetch fascinating real historical events happening on today's date from Wikipedia."""
    now = dt.datetime.now(dt.timezone.utc)
    url = f"https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/{now.month:02d}/{now.day:02d}"
    out: list[tuple[str, str, str]] = []
    try:
        r = requests.get(url, headers=_wiki_headers(), timeout=15)
        if r.status_code != 200:
            return []
        events = r.json().get("events", [])
        random.shuffle(events)
        for ev in events:
            text = str(ev.get("text", ""))
            low = text.lower()
            if any(b in low for b in BLOCKED_KEYWORDS + ["war", "massacre", "assassin", "killed", "suicide", "parliament", "president elected", "prime minister"]):
                continue
            pages = ev.get("pages", [])
            if not pages:
                continue
            title = pages[0].get("titles", {}).get("normalized") or pages[0].get("title", "")
            year = ev.get("year", "")
            if title and len(text) > 40:
                out.append((title, "অজানা ইতিহাস", f"On this day ({year}): {text[:160]}"))
            if len(out) >= 4:
                break
    except Exception:
        pass
    return out


def fetch_nasa_images(query: str, limit: int = 5) -> list[dict[str, str]]:
    """Zero-key official NASA Image and Video Library search."""
    results: list[dict[str, str]] = []
    try:
        r = requests.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "image", "page_size": limit},
            headers={"User-Agent": USER_AGENT},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        for it in r.json().get("collection", {}).get("items", []):
            links = it.get("links", [])
            if not links:
                continue
            href = links[0].get("href", "")
            if href and href.lower().endswith((".jpg", ".jpeg", ".png")):
                # Request larger version if available
                orig = href.replace("~thumb.jpg", "~medium.jpg")
                title = (it.get("data", [{}])[0]).get("title", query)
                results.append({"url": orig, "credit": f"NASA Image Library ({title[:60]})"})
    except Exception:
        pass
    return results


# ---------------------------------------------------------------------------
# LIVE DEMAND ENGINE — YouTube autocomplete = real Bangladesh search demand (free, no key)
# ---------------------------------------------------------------------------

_DEMAND_CACHE: dict[str, list[str]] = {}
_SEARCH_COMP_CACHE: dict[str, int] = {}


def yt_suggest(query: str) -> list[str]:
    """Real Bangladeshi YouTube search suggestions for a query (Google's public suggest endpoint)."""
    key = str(query or "").strip().lower()
    if not key:
        return []
    if key in _DEMAND_CACHE:
        return _DEMAND_CACHE[key]
    out: list[str] = []
    try:
        r = requests.get(
            "https://suggestqueries.google.com/complete/search",
            params={"client": "firefox", "ds": "yt", "hl": "bn", "gl": "BD", "q": query},
            headers={"User-Agent": USER_AGENT},
            timeout=6,
        )
        if r.status_code == 200:
            arr = r.json()
            if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], list):
                out = [str(s).strip() for s in arr[1][:10] if str(s).strip()]
    except Exception:
        out = []
    _DEMAND_CACHE[key] = out
    return out


def harvest_root_suggestions() -> dict[str, list[str]]:
    """One pass over the 12 proven Bangla roots -> what Bangladesh is ACTUALLY typing into YouTube today."""
    table: dict[str, list[str]] = {}
    for root in VIRAL_ROOTS_BN:
        sug = yt_suggest(root)
        if sug:
            table[root] = sug
    log(f"🔎 Live YouTube BD demand map: {len(table)}/{len(VIRAL_ROOTS_BN)} Bangla roots responded")
    return table


def _hint_tokens(hint: str) -> list[str]:
    return [w for w in re.split(r"[^\w\u0980-\u09FF]+", _bn_norm(hint)) if len(w) >= 3]


def _candidate_roots(cand: tuple[str, str, str]) -> list[str]:
    """Which of the 12 measured Bangla roots does this topic actually belong to?"""
    cat = _bn_norm(cand[1])
    hint = _bn_norm(cand[2])
    table = [
        (("রেল",), ["ট্রেন", "রেল", "রেলগাড়ি"]),
        (("মেট্রো",), ["মেট্রো", "ট্রেন"]),
        (("এভি", "এভিয়"), ["বিমান"]),
        (("মেরিন",), ["জাহাজ", "সাবমেরিন"]),
        (("ইলেক", "বিদ্যুৎ"), ["বিদ্যুৎ"]),
        (("সিভিল", "সেতু", "টানেল"), ["ব্রিজ", "টানেল"]),
        (("ইঞ্জিনিয়ারিং", "ইঞ্জিনিয়ারিং"), ["লিফট", "ব্রিজ", "টানেল"]),
        (("মহাকাশ",), ["রকেট"]),
    ]
    out: list[str] = []
    for keys, roots in table:
        if any(k in cat for k in keys):
            out.extend(roots)
    for r in VIRAL_ROOTS_BN:
        if r in hint and r not in out:
            out.append(r)
    seen: list[str] = []
    for r in out:
        if r in VIRAL_ROOTS_BN and r not in seen:
            seen.append(r)
    return seen


def topic_demand_score(cand: tuple[str, str, str], root_map: dict[str, list[str]]) -> tuple[float, list[str]]:
    """(demand_score 0..100, live Bangla phrases) for a topic candidate, measured from real suggestions."""
    title, _cat, hint = cand
    toks = _hint_tokens(hint)
    roots = _candidate_roots(cand)
    phrases_own: list[str] = []   # suggestions from this topic's OWN root -> best for title/tags
    phrases_other: list[str] = []
    score = 0.0
    for root, sug in root_map.items():
        # a suggestion that starts with one of THIS topic's own roots = the closest real demand
        root_match = root in roots
        for s in sug:
            ns = _bn_norm(s)
            hits = sum(1 for t in toks if t in ns)
            if root_match:
                score += 4.0 + 2.0 * min(hits, 3)
                if s not in phrases_own:
                    phrases_own.append(s)
            elif hits:
                score += 6.0 + 4.0 * min(hits, 3)
                if s not in phrases_other:
                    phrases_other.append(s)
    # direct check of the topic's own headline question (strongest possible demand proof)
    probe = _bn_norm(str(hint or ""))[:26].strip()
    if probe:
        own = yt_suggest(probe)
        if own:
            score += 10.0 + 3.0 * min(len(own), 5)
            for s in own:
                if s not in phrases_own:
                    phrases_own.append(s)
    phrases = phrases_own + [x for x in phrases_other if x not in phrases_own]
    # a question-shaped hint ("কেন/কীভাবে") is what Shorts viewers actually tap
    if "কেন" in str(hint) or "কীভাবে" in str(hint):
        score += 8.0
    return min(100.0, score), phrases[:6]


def youtube_search_competition(query: str) -> int:
    """How crowded is this topic in bn YouTube search? (1 unit; cached; -1 = unknown)."""
    key = str(query or "").strip().lower()[:60]
    if not key:
        return -1
    if key in _SEARCH_COMP_CACHE:
        return _SEARCH_COMP_CACHE[key]
    n = -1
    try:
        token = get_youtube_access_token()
        r = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={"part": "snippet", "q": query, "type": "video", "maxResults": 10,
                    "regionCode": "BD", "relevanceLanguage": "bn"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if r.status_code == 200:
            n = len(r.json().get("items", []))
        else:
            log(f"⚠️ Competition probe skipped ({r.status_code}): {r.text[:120]}")
    except Exception as exc:
        log(f"⚠️ Competition probe skipped: {exc}")
    _SEARCH_COMP_CACHE[key] = n
    return n


def rank_candidates_by_live_demand(
    candidates: list[tuple[str, str, str]], history: dict[str, Any]
) -> tuple[list[tuple[str, str, str, float, list[str]]], dict[str, list[str]]]:
    """Rank topic candidates by MEASURED Bangladesh search demand; prefer proven winner niche."""
    root_map = harvest_root_suggestions()
    niche = channel_niche()
    ranked: list[tuple[str, str, str, float, list[str]]] = []
    for cand in candidates:
        dscore, phrases = topic_demand_score(cand, root_map)
        eng = 1.0 if cand in VIRAL_ENGINEERING_TOPICS else 0.0
        niche_bonus = 18.0 if (niche == "eng" and eng) else 0.0
        # reward categories that already brought this channel its best views
        hist_bonus = 0.0
        best_cats = history.get("winning_categories") or []
        if best_cats and any(str(cand[1]).startswith(str(bc)[:4]) for bc in best_cats[:2]):
            hist_bonus = 12.0
        ranked.append((cand[0], cand[1], cand[2], round(dscore + niche_bonus + hist_bonus, 1), phrases))
    ranked.sort(key=lambda x: x[3], reverse=True)
    for t, c, h, s, ph in ranked[:8]:
        log(f"   📈 demand {s:5.1f} | {t} [{c}]" + (f" | 🔍 {ph[0]}" if ph else ""))
    try:
        history["demand_cache"] = {k: v for k, v in root_map.items()}
        history["demand_updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M")
    except Exception:
        pass
    return ranked, root_map


def discover_topic_with_facts(history: dict[str, Any], custom_topic: str = "") -> dict[str, Any]:
    """Select an unused, high-retention, monetization-safe topic grounded in real facts."""
    used = {str(t).strip().lower() for t in history.get("used_topics", [])}
    try:
        used |= {str(t).strip().lower() for t in json.loads(os.getenv("RETRY_EXCLUDED_TOPICS", "[]"))}
    except (ValueError,TypeError):
        raise RuntimeError("Retry topic exclusions invalid")

    if custom_topic.strip():
        raise RuntimeError("Custom topics disabled: curated engineering WHY/HOW only")
        chosen_title = custom_topic.strip()
        chosen_cat = "অজানা রহস্য"
        wiki = fetch_wikipedia_facts(chosen_title)
        if not wiki["extract"]:
            wiki["extract"] = f"User requested documentary topic: {chosen_title}."
        return {
            "topic_en": chosen_title,
            "category_bn": chosen_cat,
            "facts": wiki["extract"],
            "source_url": wiki["url"],
            "real_images": wiki["images"],
            "broll_keywords": get_broll_keywords(chosen_cat, chosen_title),
        }

    # Niche lock: this channel's ONLY proven winners are everyday "কেন / কীভাবে?" engineering videos,
    # so engineering dominates (CHANNEL_NICHE=mix restores the old 75/25 blend).
    eng_pool = [t for t in VIRAL_ENGINEERING_TOPICS if t[0].lower() not in used]
    if not eng_pool:
        raise RuntimeError("নতুন engineering WHY/HOW বিষয় নেই; পুরনো বিষয় পুনরায় নয়")
    evg_pool = []  # no history, mystery or unrelated evergreen topics


    if channel_niche() == "eng":
        sample = random.sample(eng_pool, min(18, len(eng_pool)))
    else:
        sample = random.sample(eng_pool, min(10, len(eng_pool)))
    otd = []  # do not introduce unrelated on-this-day history

    # LIVE DEMAND RANKING: measure what Bangladesh is searching for RIGHT NOW, then let the LLM
    # choose from the measured top-8 only (random topic picking was the #1 reason for 0-view videos).
    ranked, root_map = rank_candidates_by_live_demand(sample, history)
    top8 = ranked[:8]
    candidates = [(t, c, h) for t, c, h, _s, _ph in top8]
    live_phrases: list[str] = []
    for _t, _c, _h, _s, ph in top8:
        for phx in ph:
            if phx not in live_phrases:
                live_phrases.append(phx)
    if otd and channel_niche() == "mix":
        candidates.append(otd[0])
    demand_lines = {
        t: (s, ph) for t, c, h, s, ph in top8
    }

    perf_summary = fetch_channel_performance_summary(history)
    cand_text = "\n".join(
        f"{i+1}. {title} [{cat}] — {hint}"
        + (f"  || লাইভ BD সার্চ ডিমান্ড স্কোর: {demand_lines[title][0]}"
           + (f" | মানুষ আসলে যা সার্চ করছে: {', '.join(demand_lines[title][1][:3])}" if demand_lines[title][1] else "")
           if title in demand_lines else "")
        for i, (title, cat, hint) in enumerate(candidates)
    )
    live_demand_block = ("; ".join(live_phrases[:14]) or "(আজ suggest ডেটা পাওয়া যায়নি)")

    system = (
        "You are a #1 viral YouTube growth strategist for a Bangla Facts & Engineering channel targeting "
        "BOTH Bangladesh and West Bengal (like 50M+-view Bangla explainer channels). "
        "Strongly prefer universal everyday 'HOW / WHY' engineering marvels people see in daily life "
        "(trains, metro, airplanes, ships, submarines, river bridges, high-voltage power lines, tunnels, dams) "
        "because they trigger instant curiosity across ALL ages. "
        "Never choose topics involving medical advice, finance, legal advice, politics, or fake drama."
    )
    prompt = f"""
{perf_summary}

আজ বাংলাদেশে YouTube-এ মানুষ আসলে যা সার্চ করছে (লাইভ ডেটা): {live_demand_block}

নিচের তালিকা থেকে আজকের ভিডিওর জন্য **১টি টপিক** বেছে নাও। এগুলো লাইভ সার্চ ডিমান্ড মেপে সাজানো — **১ নম্বর থেকে ৩ নম্বরের ভেতর থেকেই বেছে নাও**, যেটার প্রশ্ন শুনলেই বাংলাদেশ ও পশ্চিমবঙ্গের সাধারণ দর্শক (ছাত্র, তরুণ, বড় সবাই) না দেখে স্ক্রল করতে পারবে না:

{cand_text}

Return strictly JSON:
{{
  "index": 1,
  "topic_en": "exact topic title from list",
  "category_bn": "short 1-2 word Bangla badge like রেল ইঞ্জিনিয়ারিং / এভিয়েশন / মেরিন ইঞ্জিনিয়ারিং / ইলেকট্রিক্যাল / সিভিল ইঞ্জিনিয়ারিং / মহাকাশ / বাস্তব রহস্য",
  "angle_bn": "one ultra-curious everyday 'কেন / কীভাবে?' question in Bangla for this video",
  "recommended_voice": "male or female (male = engineering, trains, ships, electricity, danger/mystery, bridges, aviation; female = space wonder, nature, ancient beauty, calm science)",
  "voice_reason_bn": "very short Bangla reason why this voice fits the video mood"
}}
"""
    chosen_idx = 0
    angle_bn = ""
    chosen_cat = candidates[0][1]
    comp_n = -1
    rec_voice = ""
    voice_reason = ""
    try:
        pick = generate_json_with_llm(prompt, system, max_tokens=600)
        idx = int(pick.get("index", 1)) - 1
        if 0 <= idx < len(candidates):
            chosen_idx = idx
        chosen_cat = str(pick.get("category_bn") or candidates[chosen_idx][1]).strip()
        angle_bn = str(pick.get("angle_bn") or "").strip()
        rv = str(pick.get("recommended_voice") or "").strip().lower()
        if rv in ("male", "female"):
            rec_voice = rv
        voice_reason = str(pick.get("voice_reason_bn") or "").strip()
    except Exception as exc:
        log(f"Topic selector fallback to random candidate ({exc})")

    # Guard: never let the LLM wander to a low-demand candidate — keep it inside the measured top-4.
    if chosen_idx > 3:
        log(f"↩️ LLM picked low-demand candidate #{chosen_idx+1}; forcing back to measured top-3 for real demand.")
        chosen_idx = random.randrange(min(3, len(candidates)))
        chosen_cat = candidates[chosen_idx][1]

    topic_en, default_cat, hint = candidates[chosen_idx]
    chosen_cat = default_cat
    sel_demand, sel_phrases = demand_lines.get(topic_en, (0.0, []))
    comp_n = youtube_search_competition((sel_phrases[0] if sel_phrases else topic_en + " bangla"))
    log(f"🎯 Selected Topic: {topic_en} [{chosen_cat}] | live demand={sel_demand} | bn-search crowding={comp_n}/10")

    wiki = fetch_wikipedia_facts(topic_en)
    real_images = list(wiki["images"])
    if chosen_cat == "মহাকাশ" or any(w in topic_en.lower() for w in ("voyager", "apollo", "nasa", "moon", "mars", "saturn", "hubble", "webb", "solar", "space", "pale blue")):
        real_images.extend(fetch_nasa_images(topic_en, limit=6))

    facts_text = wiki["extract"] or hint
    # Extra live phrases for THIS topic (used later as tags / description / first comment)
    topic_phrases = list(sel_phrases)
    for extra_q in (f"{topic_en} bangla", " ".join(str(angle_bn or hint).split()[:4])):
        for s in yt_suggest(extra_q):
            if s not in topic_phrases:
                topic_phrases.append(s)
    return {
        "topic_en": topic_en,
        "category_bn": chosen_cat,
        "live_phrases": topic_phrases[:12],
        "live_demand": sel_demand,
        "search_crowding": comp_n,
        "angle_bn": angle_bn or hint,
        "recommended_voice": rec_voice,
        "voice_reason_bn": voice_reason,
        "facts": facts_text,
        "source_url": wiki["url"],
        "real_images": real_images[:14],
        "broll_keywords": get_broll_keywords(chosen_cat, topic_en),
    }


# ---------------------------------------------------------------------------
# Bangla Documentary Scriptwriter (Long 16:9 + Short 9:16)
# ---------------------------------------------------------------------------

SCRIPT_SYSTEM_PROMPT = """You are an elite Bangladeshi Bangla (bn-BD) documentary storyteller and YouTube scriptwriter — combining the suspense of a thriller with accurate, verified history and science (like Kurzgesagt + Lemmino + top Bangla mini-documentaries).

STRICT RULES:
1. Write crisp, natural, cinematic **Bangladeshi spoken-standard Bangla (চলিত বাংলা)** — smooth to listen to when read aloud by a narrator. Avoid awkward literal English translations.
2. **VOICE CLARITY RULE (CRITICAL):** Inside `narration_bn`, write **100% pure phonetic Bangla ONLY** — NEVER put English words, English acronyms, chemical formulas, or English digits inside `narration_bn`! Always spell them clearly in Bangla so the voiceover pronounces every single word crisply (e.g., `NASA` -> `নাসা`, `Movile Cave` -> `মোভিল গুহা`, `DNA` -> `ডিএনএ`, `H2S` -> `হাইড্রোজেন সালফাইড`, `5.5` -> `পাঁচ দশমিক পাঁচ`, `20%` -> `বিশ শতাংশ`). Keep every sentence **short and crisp (8 to 14 words)** with clear commas (`,`) and dari (`।`) for natural breathing pauses. Avoid tongue-twisting compound words when a simpler, clearer Bangla word works.
3. Stay strictly faithful to the provided verified facts. Do NOT invent fake quotes, fake numbers, or misleading sensational hoaxes.
4. Monetization safety: NO medical advice, NO financial advice, NO political propaganda, NO graphic violence or distressing cruelty.
5. Every single scene MUST push the story forward with a clear narrative arc: curiosity hook -> mystery setup -> chapter escalation -> scientific/historical twist -> thoughtful human takeaway.
6. In every `ai_prompt`, write vivid English cinematic documentary art direction (moody lighting, dramatic composition, realistic texture, NO text/letters/words/watermarks/logos).
7. Every scene must use `"stock_video"` showing the real engineering subject AND the mechanism named in that scene. Never use a photo, AI art, ocean/sky atmosphere or generic scenery as filler.
8. Output ONLY valid JSON matching the exact schema requested.
"""


def write_long_script(topic_data: dict[str, Any]) -> dict[str, Any]:
    """Generate a rich ~5–6.5 minute Bangla documentary script (12 scenes, 3 chapters)."""
    prompt = f"""
নিচের বাস্তব তথ্যের ওপর ভিত্তি করে একটি দারুণ, রুদ্ধশ্বাস **৫ থেকে ৬.৫ মিনিটের বাংলা ইউটিউব মিনি-ডকুমেন্টারি (16:9 Long Video)** স্ক্রিপ্ট তৈরি করো।

Topic: {topic_data['topic_en']}
Category Badge: {topic_data['category_bn']}
Story Angle: {topic_data.get('angle_bn', '')}
Verified Source Facts:
\"\"\"
{topic_data['facts'][:3800]}
\"\"\"

Requirements:
- ঠিক **12টি scene** দাও।
- প্রতিটি scene-এর `narration_bn` হবে **৬৫ থেকে ৮৫ বাংলা শব্দ** (মোট ~৮০০–৯৫০ শব্দ = প্রায় ৫–৬ মিনিট ভয়েসওভার)।
- দৃশ্য ১ (Scene 1): প্রথম ১০ সেকেন্ডেই দর্শককে আটকে রাখার মতো রহস্যময় হুক (কোনো "হ্যালো বন্ধুরা, স্বাগতম" দিয়ে শুরু করবে না!)।
- ৪টি অধ্যায় (`chapter_bn`) রাখো:
  - Scene 1-2: "শুরুর রহস্য"
  - Scene 3-5: প্রথম মূল অধ্যায়ের আকর্ষণীয় বাংলা নাম
  - Scene 6-9: দ্বিতীয় মূল অধ্যায়ের আকর্ষণীয় বাংলা নাম
  - Scene 10-11: তৃতীয় অধ্যায় / আসল সত্য বা টুইস্ট
  - Scene 12: চিন্তাশীল সমাপ্তি, দর্শককে মতামত জানানোর ১টি আকর্ষণীয় প্রশ্ন ও চ্যানেল সাবস্ক্রাইব করার স্বাভাবিক অনুরোধ
- **রিটেনশন ওপেন-লুপ (খুব জরুরি):** প্রতি অধ্যায়ের শেষে (Scene 2, 5, 9) পরের অধ্যায়ের জন্য ছোট্ট কৌতূহল-জাগানিয়া ইঙ্গিত রাখো *(যেমন: "কিন্তু আসল চমক তখনো বাকি ছিল...")* যাতে দর্শক ভিডিও ছেড়ে না যায়!
- `hook_overlay_bn`: প্রথম ৪ সেকেন্ডে স্ক্রিনের ওপর বড় করে দেখানোর জন্য **৩ থেকে ৫ শব্দের** চোখ-ধাঁধানো বাংলা হুক লাইন *(যাতে মিউট করে স্ক্রল করা দর্শকও থেমে যায়!)*।
- `media_type`: প্রায় ৪টি `"real_photo"`, ৪টি `"stock_video"`, ৭টি `"ai_art"` — পরপর একই ধরনের না দিয়ে মিশিয়ে দাও।
- `thumb_line1_bn`: থাম্বনেইলের বড় হেডলাইন — সর্বোচ্চ **২ থেকে ৩ শব্দ**, অবশ্যই টপিকের **আসল সাবজেক্টের নাম** থাকবে (যেমন ট্রেনের টপিক হলে "ট্রেনের চাকা", বিমান হলে "বিমানের টায়ার")!
- `thumb_line2_bn`: দ্বিতীয় লাইন (সাদা) — **২ থেকে ৩ শব্দের ধাক্কা দেওয়া প্রশ্ন/তথ্য** (যেমন: "ফাটে না কেন?" / "৫০০ টন ওজন!")।
- `camera`: পর্যায়ক্রমে `"zoom_in"`, `"diag_in_right"`, `"zoom_out"`, `"pan_left"`, `"diag_in_left"`, `"pan_right"`।

Return strictly JSON:
{{
  "title_bn": "উচ্চ-CTR কিন্তু সত্যনিষ্ঠ বাংলা ইউটিউব টাইটেল (সর্বোচ্চ ৬৫ অক্ষর)",
  "hook_overlay_bn": "৩-৫ শব্দের চোখ-ধাঁধানো শুরুর হুক লাইন",
  "description_bn": "২-৩ প্যারার সুন্দর, SEO-সমৃদ্ধ বাংলা ভিডিও বিবরণ (হ্যাশট্যাগ ছাড়া)",
  "tags": ["১২-১৬টি বাংলা, বাংলিশ ও ইংরেজি SEO ট্যাগ"],
  "hashtags": ["#BanglaDocumentary", "#অজানাইতিহাস", "#মহাকাশ", "#রহস্য"],
  "thumb_badge_bn": "{topic_data['category_bn']}",
  "thumb_line1_bn": "২-৩ শব্দের বড় বাংলা শিরোনাম",
  "thumb_line2_bn": "২-৩ শব্দের হাইলাইট লাইন",
  "thumb_ai_prompt": "Ultra realistic raw 35mm DSLR documentary 16:9 YouTube thumbnail photograph related to {topic_data['topic_en']}, iconic bright dramatic real-world focal subject placed sharply on the RIGHT third (e.g. South Asian engineer in yellow/orange reflective safety vest & hard hat with flashlight inspecting massive real steel machinery, glowing red warning beacon, churning river steel cofferdam, or underwater submarine/ship propeller in god rays), deep dark moody shadowed space on the LEFT half for bold text readability, authentic natural cinema lighting, crisp mechanical detail, no cartoon, no fantasy neon, no text, no letters, no watermark",
  "scenes": [
    {{
      "scene_num": 1,
      "chapter_bn": "শুরুর রহস্য",
      "badge_bn": "সাল বা ছোট্ট ২-৪ শব্দের তথ্য ব্যাজ (যেমন: ১৯৭৭ • মহাকাশ)",
      "narration_bn": "৬৫-৮৫ শব্দের সাবলীল, নাটকীয়, খাঁটি বাংলা ভয়েসওভার (ছোট ছোট স্পষ্ট বাক্য)...",
      "media_type": "stock_video",
      "stock_query": "2-3 simple English keywords for Pixabay HD video search",
      "ai_prompt": "Hyper-realistic raw 35mm documentary photograph, dramatic real-world engineering or historical scene, authentic industrial steel/concrete/water textures, natural cinema lighting, South Asian engineer/operator where relevant, shallow depth of field, 16:9 widescreen framing, no cartoon, no fantasy neon, no text, no words, no watermark",
      "camera": "zoom_in"
    }}
  ]
}}
"""
    script = generate_json_with_llm(prompt, SCRIPT_SYSTEM_PROMPT, max_tokens=8192)
    scenes = script.get("scenes", [])
    if not isinstance(scenes, list) or len(scenes) < 6:
        raise RuntimeError(f"Long script returned too few scenes ({len(scenes)}).")
    return script


def write_short_script(
    topic_data: dict[str, Any],
    long_video_url: str = "",
    long_title_bn: str = "",
    is_test: bool = False,
    variant_index: int = 1,
    short_style: str = "deep",
) -> dict[str, Any]:
    """
    Generate a viral 9:16 YouTube Short script:
      - deep (default): ~125-150s (~2.2-2.5 min, 14 scenes) high-watch-time explainer (proven 1M-3.6M view Shorts sweet spot!)
      - fast: ~45-55s (9 scenes) punchy teaser Short
      - test: ~22-26s (4 scenes) quick pipeline smoke test
    """
    is_deep = (not is_test) and (short_style == "deep") and (not long_video_url)
    if is_test:
        scene_count = 4
        words_per_scene = "12 থেকে 15"
        target_sec = "২০-২৫ সেকেন্ডের দ্রুত টেস্ট"
        arc_rules = "- Scene 1: তীব্র বাস্তব প্রশ্ন/হুক। Scene 2-3: মূল প্রযুক্তি ব্যাখ্যা। Scene 4: সমাপ্তি।"
        max_tok = 2800
    elif is_deep:
        scene_count = 14
        words_per_scene = "18 থেকে 22"
        target_sec = "২ মিনিট ১০ সেকেন্ড থেকে ২ মিনিট ৩০ সেকেন্ডের (Deep Short — সর্বোচ্চ ওয়াচ-টাইম!) ভাইরাল ইঞ্জিনিয়ারিং/ফ্যাক্টস"
        arc_rules = """- **ভাইরাল ৫-ধাপের স্টোরিটেলিং ফর্মুলা (খুব জরুরি!):**
  - **Scene 1-2 (০–১৮ সেকেন্ড — ভয়ংকর/অবাক বাস্তব হুক):** সরাসরি দৈনন্দিন জীবনের নাটকীয় দৃশ্য ও সংখ্যা দাও *(যেমন: "৫০০ টনের বিমান ৩০০ কিমি গতিতে নামলেও টায়ার ফাটে না কেন?" বা "চলন্ত ট্রেনের দুজন ড্রাইভারই হঠাৎ অজ্ঞান হয়ে গেলে কী হবে?")*। কোনো "হ্যালো বন্ধুরা" নয়!
  - **Scene 3-4 (১৮–৩৮ সেকেন্ড — সাধারণ সমাধান কেন ফেল করত):** সাধারণ জিনিস হলে কী ভয়ংকর দুর্ঘটনা ঘটত তা বলো — কৌতূহল তুঙ্গে তোলো।
  - **Scene 5-10 (৩৮–১০০ সেকেন্ড — ধাপে ধাপে আসল প্রযুক্তি ও মেকানিজম):** ১ম স্তর → ২য় স্তর → ৩য় স্তর করে সহজ বাংলায় ব্যাখ্যা করো; আসল ইংরেজি টেকনিক্যাল নাম বাংলায় স্পষ্ট উচ্চারণসহ ও বাস্তব সংখ্যা (Volt, km/h, PSI, টন, ফুট, সেকেন্ড) ব্যবহার করো *(যেমন: স্টিল কফারড্যাম, সোনার সিস্টেম, ভিসিডি ডিভাইস, নাইট্রোজেন গ্যাস)*। প্রতি ৩ সিন পরপর ছোট্ট ওপেন-লুপ দাও (*"কিন্তু আসল চমক এখনো বাকি!"*)।
  - **Scene 11-13 (১০০–১৩০ সেকেন্ড — লুকানো ব্যাকআপ সেফটি / টুইস্ট):** "কিন্তু প্রথম সিস্টেমও যদি ফেল করে?" — গোপন দ্বিতীয় সুরক্ষা বা অবিশ্বাস্য ইঞ্জিনিয়ারিং টুইস্ট দেখাও!
  - **Scene 14 (১৩০–১৪৫ সেকেন্ড — LOOP স্টাইল সমাপ্তি, বিদায় নয়!):** ১ লাইনে স্মার্ট উপসংহার, তারপর প্রথম দৃশ্যের হুক প্রশ্নটাই একটু ঘুরিয়ে আবার ফিরিয়ে দাও — যাতে দর্শকের মনে হয় আবার শুরুতে ফিরে গিয়ে দেখি (rewatch loop = দ্বিগুণ ভিউ)। **কোনো "সাবস্ক্রাইব করুন / ভিডিওটি ভালো লাগলে..." বিদায়-লাইন নয়!**"""
        max_tok = 5600
    else:
        scene_count = 9
        words_per_scene = "11 থেকে 15"
        target_sec = "৪৫-৫৫ সেকেন্ডের দ্রুত, স্ক্রল-স্টপিং"
        arc_rules = "- Scene 1: প্রথম ২ সেকেন্ডে ধাক্কা দেওয়া বাস্তব প্রশ্ন/সত্য। Scene 2-8: দ্রুত ধাপে ধাপে মূল রহস্য। Scene 9: শক্তিশালী CTA।"
        max_tok = 3500

    cta_note = (
        f'শেষ scene-এ বলো: "পুরো অবিশ্বাস্য ঘটনাটি জানতে এখনই চ্যানেলের ফুল ভিডিওটি দেখো — লিংক ডেসক্রিপশনে ও বায়োতে!" (লং ভিডিও: {long_title_bn})'
        if long_video_url
        else 'শেষ scene-এ প্রথম দৃশ্যের হুক প্রশ্নটাই ঘুরিয়ে আবার ফিরিয়ে দাও (LOOP: দর্শক যেন আবার শুরুতে ফিরে দেখতে চায়) — কোনো সাবস্ক্রাইব/ভিডিও ভালো লাগলে জাতীয় বিদায়-লাইন নয়!'
    )

    hook_angles = [
        "সরাসরি অসম্ভব-শোনানো সংখ্যা দিয়ে শুরু করো (যেমন: ৫,০০০ টন / ০.৩ সেকেন্ড / ১২ ফুট)।",
        "একটি ভয়ংকর 'কী হতো যদি...' প্রশ্ন দিয়ে শুরু করো (বিপরীতমুখী চিন্তা)।",
        "দর্শকের চোখের সামনের দৃশ্য দিয়ে শুরু করো — 'তুমি প্রতিদিন দেখো, কিন্তু এটা খেয়াল করোনি'।",
        "একদম চমক-উল্টো সত্য দিয়ে শুরু করো — 'তুমি যা ভাবো, সেটা ভুল'।",
    ]
    variant_focus = (
        (topic_data.get("angle_bn") or "সবচেয়ে অবাক করা বাস্তব 'কেন / কীভাবে?' প্রশ্ন দিয়ে শুরু করো।")
        + " || হুক-অ্যাঙ্গেল: " + hook_angles[(variant_index - 1) % len(hook_angles)]
    )

    prompt = f"""
নিচের যাচাইকৃত বাস্তব তথ্যের ওপর ভিত্তি করে একটি **{target_sec} বাংলা YouTube Shorts (9:16 Vertical)** ভিডিওর স্ক্রিপ্ট লেখো (বাংলাদেশ ও পশ্চিমবঙ্গ — দুই বাংলার সাধারণ দর্শকদের জন্য একদম সহজ, ঝরঝরে, নাটকীয় বাংলায়!)।

Topic: {topic_data['topic_en']}
Category Badge: {topic_data['category_bn']}
Focus Question: {variant_focus}
Verified Source Facts:
\"\"\"
{topic_data['facts'][:3600]}
\"\"\"

Requirements:
- ঠিক **{scene_count}টি scene** দাও (মোট ভিডিও দৈর্ঘ্য যেন কোনোভাবেই ২ মিনিট ৪০ সেকেন্ডের বেশি না হয়!)।
- প্রতিটি scene-এর `narration_bn` হবে **{words_per_scene} বাংলা শব্দ** (ছোট ছোট স্পষ্ট বাক্য, সহজ চলিত বাংলা; ইংরেজি শব্দ হলে বাংলা বানানে স্পষ্ট উচ্চারণ লেখো যাতে AI ভয়েস সুন্দর পড়ে — যেমন: "সাবমেরিন", "সোনার", "ভোল্ট", "ব্রেক")।
{arc_rules}
- {cta_note}
- **ভিজ্যুয়াল স্টাইল (সবচেয়ে গুরুত্বপূর্ণ — 3.6M-view রিয়েলিস্টিক ডকুমেন্টারি লুক!):**
  - সব scene `"stock_video"`: বিষয়ের আসল যন্ত্র/যানবাহনের বাস্তব চলমান ফুটেজ। Scene 1-এ টাইটেলে বলা মূল বস্তু দেখাবে; সেই আসল ভিডিও ফ্রেম থেকেই কভার হবে।
  - প্রতিটি `stock_query` হবে **একদম বাস্তব সিনেমাটিক ভিডিও ফুটেজের ইংরেজি কীওয়ার্ড** (যেমন: `electric train side view`, `train wheels closeup`, `power lines spark`, `cockpit dashboard`), যাতে Pixabay থেকে খাঁটি লাইভ ভিডিও পাওয়া যায় — শুধু ছবি বা অ্যানিমেশন নয়!\n- `ai_prompt`-এ **আসল DSLR ৩৫মিমি বাস্তব ক্যামেরা ফটোগ্রাফি** বর্ণনা করো: প্রয়োজনে দক্ষিণ এশিয়ান (বাংলাদেশ/ভারতীয়) ইঞ্জিনিয়ার/ড্রাইভার হলুদ বা কমলা রিফ্লেক্টিভ সেফটি ভেস্ট ও হেলমেট পরে টর্চলাইট নিয়ে যন্ত্র পরীক্ষা করছে, অথবা লাল বিপদ সংকেত লাইট জ্বলছে, অথবা নদীর ঢেউয়ের মাঝে বিশাল স্টিলের কফারড্যাম ড্রোন শট, অথবা পানির নিচে সূর্যের আলোয় বিশাল জাহাজের প্রপেলার/সাবমেরিন, অথবা যন্ত্রের ভেতরের বাস্তব ৩ডি কাটঅ্যাওয়ে মেকানিজম! **কোনো কার্টুন, অ্যানিমে, ফ্যান্টাসি নিয়ন বা লেখা/টেক্সট দেবে না!**
- `title_bn` ফর্মুলা (ভাইরাল ক্লিন স্টাইল): **৪–৮ শব্দের একটাই তীক্ষ্ণ প্রশ্ন (`কেন?` / `কীভাবে?`) + ১টি ইমোজি (`😱` বা `⚡`) + ১–২টি ইংরেজি টেক শব্দ** *(যেমন: `বিমানের টায়ার ফাটে না কেন? 😱 Aircraft Engineering` — `#shorts` লিখবে না, কোড নিজেই `#shorts #shortsfeed` যোগ করবে!)*।

- **HOOK ENGINE (সবচেয়ে গুরুত্বপূর্ণ — ২০২৬ Shorts অ্যালগরিদমের ১ নম্বর মাপকাঠি Viewed vs Swiped Away; ৭০%+ চাই!):**
  - **Scene 1-এর প্রথম বাক্যই (প্রথম ৬-৮ শব্দ) ভয়ংকর প্রশ্ন/অবিশ্বাস্য সংখ্যা/উল্টো কথা দিয়ে শুরু করো — কোনো \"হ্যালো\" \"স্বাগতম\" \"আজ আমরা জানব\" নয়!** (যেমন: \"চালক অজানা হয়ে গেলে ৫,০০০ টনের ট্রেন থামে কীভাবে?\")
  - প্রথম বাক্যে **নির্দিষ্ট সংখ্যা বা বিপরীত তথ্য** দাও (\"৫,০০০ টন\", \"০.৩ সেকেন্ড\", \"একটাই তার\") — দর্শক এক লহমায় থেমে যায়।
  - Scene 1-2-এ **কখনো সমাধান বলবে না — শুধু টানটান প্রশ্ন** (curiosity gap); উত্তর ধাপে ধাপে দেবে।
  - প্রতিটি দৃশ্যের `narration_bn` **১-২টি ছোট ঝরঝরে বাক্য**; প্রথম শব্দেই মূল কথা, ভূমিকা নয়।
- **LOOP ENGINE:** শেষ দৃশ্যের শেষ ১-২ বাক্যে প্রথম প্রশ্নটাই ঘুরিয়ে দাও, যেন ভিডিও শেষ হলেই দর্শক অটোমেটিক আবার শুরু দেখতে চায় (rewatch = নতুন ভিউ + অ্যালগরিদম বুস্ট)। শেষ বাক্যটি এমনভাবে শেষ করো যেন সেটা প্রথম বাক্যের ঠিক আগের অংশ শোনায় — শেষ থেকে শুরুতে লুকোনো জোড়া।
- **REWARD:** প্রতিটি দৃশ্যে দর্শক যেন ১টি নতুন তথ্য/'ওয়াও' মুহূর্ত পায় — ফাঁকা বাক্য নয়।
- **SPOKEN HOOK (প্রথম ৩ সেকেন্ড — সবচেয়ে জরুরি):** Scene 1-এর প্রথম বাক্য হবে **৪ থেকে ৭ শব্দের** একটি ছোট বাক্য, যাতে **একটি বাস্তব সংখ্যা** থাকবে এবং শেষে প্রশ্নবোধক বা ধাক্কা থাকবে। এই বাক্যটিই ভিডিওর প্রথম ৩ সেকেন্ড — এর বাইরে কোনো শব্দ নয়।
- **NO SLOW BUILD:** প্রথম ১২ সেকেন্ডে ভূমিকা/পটভূমি/ইতিহাস একদম নয় — শুধু ধাক্কা, প্রশ্ন ও 'কী হতো যদি'।
Return strictly JSON:
{{
  "title_bn": "৪-৮ শব্দের তীক্ষ্ণ বাংলা প্রশ্ন + 😱/⚡ + ১-২টি ইংরেজি টেক শব্দ (সর্বোচ্চ ৫৮ অক্ষর)",
  "hook_overlay_bn": "২-৪ শব্দের স্ক্রল-থামানো বাংলা হুক কার্ড — টপিকের আসল সাবজেক্ট + ধাক্কা দেওয়া শব্দ (যেমন: \"ট্রেনের চাকা!\" / \"ভয়ংকর ২৫,০০০ ভোল্ট!\") — ফ্রেমের ০.০ সেকেন্ড থেকেই দেখাবে",
  "first_comment_bn": "ভিডিওর প্রথম কমেন্ট হিসেবে পিন করার জন্য ১টি ছোট, বিতর্ক/মতামত-জাগানো বাংলা প্রশ্ন (ইমোজিসহ, সর্বোচ্চ ৯০ অক্ষর) — যেটা পড়লে দর্শক উত্তর না দিয়ে থাকতে পারে না",
  "cover_ai_prompt": "Vertical 9:16 ultra-realistic candid DSLR documentary photograph for {topic_data['topic_en']}, single dramatic real-world focal subject filling center frame (e.g. South Asian engineer in yellow/orange reflective safety vest & hard hat inspecting massive real machinery with flashlight, OR glowing red emergency alarm beacon inside dark cab, OR dramatic underwater god-rays shot of steel ship/submarine, OR aerial drone shot of giant steel cofferdam in churning river), authentic natural lighting, crisp sharp lens detail, 35mm documentary realism, NO text, NO letters, NO neon CGI, NO watermark",
  "description_bn": "২-৩ লাইনের ধারালো বাংলা বিবরণ যেখানে আসল ইংরেজি টেকনিক্যাল মেকানিজমের নাম উল্লেখ আছে",
  "tags": ["১২-১৬টি সঠিক ইংরেজি ইঞ্জিনিয়ারিং টার্ম, বাংলা ও বাংলিশ SEO ট্যাগ"],
  "thumb_badge_bn": "{topic_data['category_bn']}",
  "scenes": [
    {{
      "scene_num": 1,
      "badge_bn": "১-৩ শব্দের ছোট্ট তথ্য ট্যাগ (যেমন: ২৫,০০০ ভোল্ট)",
      "narration_bn": "ছোট স্পষ্ট ঝরঝরে বাংলা ভয়েসওভার...",
      "media_type": "stock_video",
      "stock_query": "2-3 simple English keywords for stock video",
      "ai_prompt": "Vertical 9:16 hyper-realistic raw 35mm documentary photograph, dramatic real-world engineering scene, natural cinema lighting, authentic industrial metal/water/glass textures, South Asian engineer or realistic machinery close-up where fitting, razor sharp focus, no cartoon, no fantasy neon, no text, no watermark",
      "camera": "zoom_in"
    }}
  ]
}}
"""
    script = generate_json_with_llm(prompt, SCRIPT_SYSTEM_PROMPT, max_tokens=max_tok)
    scenes = script.get("scenes", [])
    if not isinstance(scenes, list) or len(scenes) < 3:
        raise RuntimeError(f"Short script returned too few scenes ({len(scenes)}).")
    return script


# ---------------------------------------------------------------------------
# Live YouTube SEO & High-CTR Title Optimizer (Free Autocomplete + AI Pass)
# ---------------------------------------------------------------------------


def fetch_youtube_autocomplete_keywords(topic_en: str, category_bn: str, title_bn: str) -> list[str]:
    """Pull REAL live Bangladeshi YouTube search autocomplete phrases (100% free, zero API key)."""
    queries = [
        f"{topic_en} bangla",
        f"{topic_en} engineering bangla",
        f"{category_bn} কীভাবে",
        f"{topic_en}",
        " ".join(title_bn.split()[:3]),
    ]
    found: list[str] = []
    seen: set[str] = set()
    for q in queries:
        q = q.strip()
        if not q:
            continue
        try:
            r = requests.get(
                "https://suggestqueries.google.com/complete/search",
                params={"client": "firefox", "ds": "yt", "hl": "bn", "gl": "BD", "q": q},
                headers={"User-Agent": USER_AGENT},
                timeout=6,
            )
            if r.status_code == 200:
                arr = r.json()
                if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], list):
                    for sug in arr[1][:6]:
                        s = str(sug).strip()
                        key = s.lower()
                        if s and len(s) <= 60 and key not in seen:
                            seen.add(key)
                            found.append(s)
        except Exception:
            continue
        if len(found) >= 18:
            break
    if found:
        log(f"🔎 Harvested {len(found)} live YouTube BD search keywords!")
    return found[:18]


def optimize_youtube_seo(
    script: dict[str, Any],
    topic_data: dict[str, Any],
    is_short: bool,
    long_url: str = "",
) -> dict[str, Any]:
    """
    Dedicated YouTube CTR + Search SEO pass:
      - Pulls live Bangladesh YouTube autocomplete suggestions
      - Brainstorms 5 proven viral titles (curiosity gap, contrast, year/number, search hybrid) and picks #1
      - Writes mobile-safe title (<=62 chars), above-the-fold SEO hook, bullet takeaways, natural search terms
      - Packs Bangla + Banglish (Romanized Bengali!) + English tags close to the 500-char YouTube tag limit
      - Generates a ready-to-pin engagement comment question + alt A/B test titles
    """
    raw_title = str(script.get("title_bn", topic_data["topic_en"])).strip()
    raw_desc = str(script.get("description_bn", "")).strip()
    live_kw = fetch_youtube_autocomplete_keywords(
        topic_data["topic_en"], topic_data["category_bn"], raw_title
    )
    kw_block = ", ".join(live_kw) if live_kw else "No live suggestions fetched — use top Bangladeshi Bangla & Banglish search phrases."

    vtype = "YouTube Short (9:16 Vertical)" if is_short else "YouTube Long Documentary (16:9)"
    max_t = 60 if is_short else 68
    scenes_preview = " | ".join(
        str(s.get("narration_bn", ""))[:70] for s in script.get("scenes", [])[:4]
    )

    system = (
        "You are a #1 viral YouTube Growth Strategist & SEO Specialist for Bangla Engineering & Facts channels "
        "targeting BOTH Bangladesh and West Bengal. "
        "Maximize real Click-Through Rate (CTR) and YouTube Search + Suggested traffic "
        "WITHOUT deceptive clickbait, noisy pipe-separated titles, or keyword-spam policy violations."
    )
    prompt = f"""
নিচের {vtype} ভিডিওটির জন্য **সর্বোচ্চ CTR + YouTube Search SEO** অপ্টিমাইজ করো (বাংলাদেশ ও পশ্চিমবঙ্গ — দুই বাংলার দর্শকদের জন্য)।

Topic (English): {topic_data['topic_en']}
Category: {topic_data['category_bn']}
Draft Title: {raw_title}
Draft Description: {raw_desc}
Story Snippet: {scenes_preview}
Live YouTube BD Search Suggestions: {kw_block}

STRICT VIRAL SEO RULES (50M+-view Bangla Facts Channel Blueprint):
1. **টাইটেল ফর্মুলা (সবচেয়ে জরুরি!):** লম্বা `|` (পাইপ) দেওয়া ডাবল টাইটেল একদমই দেবে না! প্রথমে ৫টি ক্লিন টাইটেল ভাবো, তারপর **সবচেয়ে শক্তিশালী ১টিকে `best_title_bn`** করো:
   - ঠিক **৪–৮ শব্দের একটাই তীক্ষ্ণ বাস্তব প্রশ্ন/রহস্য (`কেন?` / `কীভাবে?`)** + **ঠিক ১টি ইমোজি (`😱` অথবা `⚡`)** + (জায়গা থাকলে) **১–২ শব্দের আসল ইংরেজি টেক কীওয়ার্ড** *(উদাহরণ: `বিমানের টায়ার ফাটে না কেন? 😱 Aircraft Engineering`, `নদীর নিচে ব্রিজ তৈরি হয় কীভাবে? 😱`, `জাহাজে Brake নেই, তবুও কীভাবে থামে? 😱`)*।
   - সর্বোচ্চ **{max_t} অক্ষর** (`#shorts` বা `#shortsfeed` লিখবে না — কোড নিজেই যোগ করবে!)।
2. `alt_titles_bn`: বাকি সেরা ২টি বিকল্প টাইটেল (১টি বাংলা-ইংরেজি হাইব্রিড, ১টি বিশুদ্ধ প্রশ্ন — YouTube Studio A/B টেস্টের জন্য)।
3. `hook_overlay_bn`: **২ থেকে ৪ শব্দের** অতি-সংক্ষিপ্ত বাংলা হুক।
4. `seo_opening_bn`: ডেসক্রিপশনের **প্রথম ২ লাইন (১৪০–১৭৫ অক্ষর)** — যেখানে তীব্র কৌতূহল + আসল ইংরেজি টেকনিক্যাল মেকানিজমের নাম (`{topic_data['topic_en']}`-এর মূল প্রযুক্তি, যেমন Steel Cofferdam / SONAR / VCD / Ballast Tank / Faraday Cage) ও মূল বাংলা কীওয়ার্ড থাকবে!
5. `seo_body_bn`: ১ ছোট প্যারা প্রাকৃতিক, আকর্ষণীয় বাংলা বিবরণ (কমা-ভর্তি স্প্যাম কোরো না!)।
6. `key_takeaways_bn`: ভিডিওতে কী কী জানবে তার **৩টি ছোট বুলেট পয়েন্ট** (লং-টেইল কীওয়ার্ডসহ)।
7. `tags`: **১৬ থেকে ২০টি শক্তিশালী ট্যাগ** — অবশ্যই ৩ ধরন মেশাবে:
   - **সঠিক ইংরেজি ইঞ্জিনিয়ারিং/টেকনিক্যাল সার্চ টার্ম** *(খুব জরুরি! YouTube অ্যালগরিদম এতেই হাই-ইন্টারেস্ট দর্শক চেনে — যেমন `aircraft tire engineering`, `underwater bridge construction`, `steel cofferdam`, `amazing engineering facts`)*
   - খাঁটি বাংলা সার্চ (যেমন: `অজানা তথ্য`, `ইঞ্জিনিয়ারিং রহস্য`, `বাংলা ডকুমেন্টারি`, টপিকের বাংলা নাম + `কেন`/`কীভাবে`)
   - **বাংলিশ / Romanized Bengali** *(বাংলাদেশে সবচেয়ে বেশি সার্চ হয়! যেমন: `bangla documentary`, `ojana itihas`, `mohakash rohosso`, `abishasho shotto`, `{topic_data['topic_en'].lower()} bangla`)*
   - ইংরেজি টপিক ও লাইভ সাজেস্টেড কীওয়ার্ড
8. `hashtags`: ঠিক **৪টি ফোকাসড হ্যাশট্যাগ** *(অতিরিক্ত হ্যাশট্যাগ SEO নষ্ট করে!)*।
9. `pinned_comment_bn`: দর্শকদের কমেন্ট করাতে **১টি মজার/চিন্তাশীল পিন্ড কমেন্ট প্রশ্ন** (ইমোজিসহ)।
11. `thumb_line1_bn` ও `thumb_line2_bn`: ২-৩ শব্দের ultra-punchy থাম্বনেইল হেডলাইন — প্রথম লাইনে অবশ্যই টপিকের **আসল সাবজেক্ট** (ট্রেন/বিমান/সাবমেরিন/সেতু...), দ্বিতীয় লাইনে ধাক্কা দেওয়া প্রশ্ন/সংখ্যা!

Return strictly JSON:
{{
  "best_title_bn": "...",
  "alt_titles_bn": ["...", "..."],
  "hook_overlay_bn": "২-৪ শব্দের হুক",
  "seo_opening_bn": "...",
  "seo_body_bn": "...",
  "key_takeaways_bn": ["...", "...", "..."],
  "search_sentence_bn": "১টি স্বাভাবিক বাংলা বাক্য যেখানে ২-৩টি জনপ্রিয় সার্চ টপিক সুন্দরভাবে বোনা আছে।",
  "tags": ["tag1", "tag2"],
  "hashtags": ["#ইঞ্জিনিয়ারিং", "#কেনএমন", "#Engineering", "#HowItWorks"],
  "pinned_comment_bn": "...",
  "first_comment_bn": "১টি মজার/বিতর্ক-জাগানো বাংলা প্রশ্ন (সর্বোচ্চ ৯০ অক্ষর, ইমোজিসহ) — প্রথম কমেন্ট হিসেবে পিন হবে",
  "thumb_line1_bn": "২-৩ শব্দ",
  "thumb_line2_bn": "২-৩ শব্দ"
}}
"""
    try:
        seo = generate_json_with_llm(prompt, system, max_tokens=2000)
        if seo.get("best_title_bn"):
            script["title_bn"] = str(seo["best_title_bn"]).strip()
        if seo.get("hook_overlay_bn"):
            script["hook_overlay_bn"] = str(seo["hook_overlay_bn"]).strip()
        if seo.get("seo_opening_bn"):
            script["seo_opening_bn"] = str(seo["seo_opening_bn"]).strip()
        if seo.get("seo_body_bn"):
            script["description_bn"] = str(seo["seo_body_bn"]).strip()
        if isinstance(seo.get("key_takeaways_bn"), list) and seo["key_takeaways_bn"]:
            script["key_takeaways_bn"] = [str(x).strip() for x in seo["key_takeaways_bn"][:4] if str(x).strip()]
        if seo.get("search_sentence_bn"):
            script["search_sentence_bn"] = str(seo["search_sentence_bn"]).strip()
        # Merge AI SEO tags + live autocomplete keywords + baseline Bangla documentary tags
        merged_tags = (
            list(seo.get("tags", []))
            + live_kw[:8]
            + list(script.get("tags", []))
            + [
                f"{topic_data['topic_en']} bangla",
                "bangla documentary",
                "বাংলা ডকুমেন্টারি",
                "বাংলা ইঞ্জিনিয়ারিং", "কেন এমন", "engineering how it works",
            ]
        )
        script["tags"] = sanitize_youtube_tags(merged_tags)
        if isinstance(seo.get("hashtags"), list) and seo["hashtags"]:
            script["hashtags"] = [
                (h if str(h).startswith("#") else f"#{h}").replace(" ", "")
                for h in seo["hashtags"][:5]
                if str(h).strip()
            ]
        if seo.get("pinned_comment_bn"):
            script["pinned_comment_bn"] = str(seo["pinned_comment_bn"]).strip()
        if seo.get("first_comment_bn"):
            script["first_comment_bn"] = str(seo["first_comment_bn"]).strip()
        if isinstance(seo.get("alt_titles_bn"), list):
            script["alt_titles_bn"] = [str(x).strip() for x in seo["alt_titles_bn"][:3] if str(x).strip()]
        if not is_short:
            if seo.get("thumb_line1_bn") and len(str(seo["thumb_line1_bn"]).split()) <= 4:
                script["thumb_line1_bn"] = str(seo["thumb_line1_bn"]).strip()
            if seo.get("thumb_line2_bn") and len(str(seo["thumb_line2_bn"]).split()) <= 4:
                script["thumb_line2_bn"] = str(seo["thumb_line2_bn"]).strip()
        log(f"📈 SEO Optimized Title: {script['title_bn']} | Tags: {len(script['tags'])}")
    except Exception as exc:
        log(f"⚠️ SEO optimizer pass skipped (using script defaults): {exc}")
        script["tags"] = sanitize_youtube_tags(
            list(script.get("tags", [])) + live_kw[:8] + [f"{topic_data['topic_en']} bangla", "bangla documentary", "বাংলা ডকুমেন্টারি"]
        )
    return script


# ---------------------------------------------------------------------------
# Bangla Text-to-Speech (Edge-TTS >=7.3 with WordBoundary + gTTS fallback)
# ---------------------------------------------------------------------------


_GEMINI_TTS_CALLS = 0
_GEMINI_TTS_LAST_TS = 0.0
_GEMINI_TTS_DISABLED = False
_EN_TO_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def _subject_bn(topic_data: dict[str, Any]) -> str:
    en = str(topic_data.get("topic_en", "")).lower()
    cat = str(topic_data.get("category_bn", ""))
    if "communications cable" in en or "fiber" in en:return "কেবল"
    for names,bn in [
        (("submarine",),"সাবমেরিন"),(("tunnel", "boring"),"টানেল"),
        (("elevator",),"লিফট"),(("metro",),"মেট্রো"),
        (("air conditioning",),"এসি"),(("rocket", "spacex"),"রকেট"),
        (("aircraft", "flight", "fuel tank", "bird strike", "ejection", "arresting"),"বিমান"),
        (("ship", "anchor", "icebreaker", "bulbous", "marine"),"জাহাজ"),
        (("train", "rail", "wheelset", "track", "shinkansen", "vigilance"),"ট্রেন"),
        (("bridge", "cofferdam", "expansion joint"),"সেতু"),
        (("transformer",),"ট্রান্সফরমার"),(("dam",),"বাঁধ"),
        (("electric", "lightning", "voltage", "stockbridge"),"বিদ্যুৎ"),
    ]:
        if any(n in en for n in names):return bn
    for name,bn in (("রেল","ট্রেন"),("এভি","বিমান"),("মেরিন","জাহাজ"),("ইলেক","বিদ্যুৎ")): 
        if name in cat:return bn
    raise RuntimeError("এই বিষয়ের নির্ভরযোগ্য বাংলা মূল কীওয়ার্ড নেই; upload বন্ধ")


def enforce_title_voice_thumbnail_alignment(script: dict[str, Any], topic_data: dict[str, Any], is_short: bool) -> dict[str, Any]:
    """Fail closed when voice hook does not name the same subject as title/cover."""
    subject = _subject_bn(topic_data)
    first = ' '.join(str(scene.get('narration_bn','')) for scene in script.get('scenes',[])[:2])
    if subject not in first and not (subject=='বিমান' and 'বিমানে' in first):
        raise RuntimeError(f"প্রথম ৩০ সেকেন্ডের ভয়েসে মূল বিষয় '{subject}' নেই; mismatch upload বন্ধ")
    old = str(script.get('title_bn','')).strip()
    # Preserve the LLM's curiosity question only when it names the same subject.
    bn = old.split('😱')[0].split('⚡')[0].strip()
    bn = re.sub(r'[A-Za-z#].*$', '', bn).strip()
    if subject not in bn[:30] or '?' not in bn and '？' not in bn:
        bn = f"{subject} কীভাবে কাজ করে?"
    if not bn.startswith(subject):bn = subject + ': ' + bn
    en = ' '.join(str(topic_data.get('topic_en','')).split()[:3])
    suffix = ' 😱 #shorts' if is_short else ' 😱'
    title = f"{bn} {en}{suffix}"
    if len(title)>70:title = f"{bn}{suffix}"
    if len(title)>70:raise RuntimeError('keyword-first শিরোনাম ৭০ অক্ষরে ধরছে না')
    script['title_bn'] = title
    script['hook_overlay_bn'] = f"{subject} কীভাবে?"
    script['thumb_line1_bn'] = subject
    script['thumb_line2_bn'] = 'কীভাবে?'
    script['seo_opening_bn'] = f"{subject}: {en} — বাস্তব প্রকৌশল ব্যাখ্যা।"
    return script


def clean_text_for_tts(text: str) -> str:
    """Normalize punctuation, symbols, and stray digits so Bangla TTS pronounces every word clearly."""
    s = str(text or "")
    s = re.sub(r"[*_#`~\[\]{}<>]", "", s)
    s = s.replace("...", ", ").replace("…", ", ")
    s = s.replace("—", ", ").replace("–", ", ").replace(";", ", ").replace(":", ", ")
    s = s.replace("(", ", ").replace(")", ", ")
    s = s.replace('"', "").replace("“", "").replace("”", "").replace("'", "")
    s = re.sub(r"(\d+)\s*%", r"\1 শতাংশ", s)
    s = re.sub(r"([০-৯]+)\s*%", r"\1 শতাংশ", s)
    s = re.sub(r"\s+km\b", " কিলোমিটার", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+m\b", " মিটার", s, flags=re.IGNORECASE)
    # Convert standalone decimal numbers like 5.5 -> ৫ দশমিক ৫
    s = re.sub(r"([0-9০-৯]+)\.([0-9০-৯]+)", r"\1 দশমিক \2", s)
    # Bangla lakh/crore grouping -> speak naturally (drop all-zero remainders, never read "০০০")
    def _num_bn(m: re.Match[str]) -> str:
        whole, tail = m.group(1), m.group(2)
        try:
            w_n, t_n = int(whole), int(tail)
        except ValueError:
            return m.group(0)
        if len(tail) == 3 and t_n == 0 and w_n > 0:
            return f"{whole} হাজার"
        if len(tail) == 3 and w_n > 0:
            return f"{whole} হাজার {t_n}"
        return m.group(0)
    s = re.sub(r"(\d+),(\d{3})(?!\d)", _num_bn, s)
    s = re.sub(r"(\d+),(\d{2}),(\d{3})", lambda m: (
        f"{m.group(1)} লাখ" if int(m.group(2)) == 0 and int(m.group(3)) == 0
        else (f"{m.group(1)} লাখ {int(m.group(2))} হাজার" if int(m.group(3)) == 0
              else f"{m.group(1)} লাখ {int(m.group(2))} হাজার {int(m.group(3))}")), s)
    s = s.translate(_EN_TO_BN_DIGITS)
    s = re.sub(r",\s*,+", ", ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s and not s.endswith(("।", "?", "!")):
        s += "।"
    return s or "।"


def _decode_gemini_audio_to_wav(raw_bytes: bytes, mime_type: str, out_wav: Path, tmp_dir: Path) -> bool:
    """Decode Gemini TTS bytes (RIFF WAV or headerless L16 PCM) into clean 48kHz stereo WAV without trailing noise."""
    if len(raw_bytes) < 2000:
        return False

    inter_wav = tmp_dir / f"{out_wav.stem}_gem_in.wav"
    if raw_bytes[:4] == b"RIFF":
        # Parse strictly nframes via wave reader to drop any trailing non-audio metadata chunk (prevents static bursts!)
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as rf:
                nch = rf.getnchannels()
                sw = rf.getsampwidth()
                sr = rf.getframerate()
                pcm_data = rf.readframes(rf.getnframes())
            if len(pcm_data) < 2000:
                return False
            with wave.open(str(inter_wav), "wb") as wf:
                wf.setnchannels(nch)
                wf.setsampwidth(sw)
                wf.setframerate(sr)
                wf.writeframes(pcm_data)
        except Exception:
            inter_wav.write_bytes(raw_bytes)
    else:
        rate_m = re.search(r"rate=(\d+)", str(mime_type or ""))
        sr = int(rate_m.group(1)) if rate_m else 24000
        # Ensure even byte length for 16-bit PCM
        usable = raw_bytes[: len(raw_bytes) - (len(raw_bytes) % 2)]
        with wave.open(str(inter_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(usable)

    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(inter_wav),
        "-ar", "48000", "-ac", "2",
        "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-46dB",
        "-c:a", "pcm_s16le",
        str(out_wav),
    ])
    inter_wav.unlink(missing_ok=True)
    return out_wav.exists() and out_wav.stat().st_size > 8000


def _call_gemini_tts_batch(
    combined_text: str,
    voice_name: str,
    out_wav: Path,
    tmp_dir: Path,
    is_short: bool,
) -> str | None:
    """Call Gemini free-tier studio TTS (respects 3 RPM / 10 RPD cap). Returns model name on success else None."""
    global _GEMINI_TTS_CALLS, _GEMINI_TTS_LAST_TS, _GEMINI_TTS_DISABLED
    api_key = _clean_secret("GEMINI_API_KEY")
    if not api_key or _GEMINI_TTS_DISABLED or _GEMINI_TTS_CALLS >= 8:
        return None

    # Respect 3 RPM free-tier limit (21.5s min spacing between TTS calls)
    if _GEMINI_TTS_LAST_TS > 0:
        wait = 21.5 - (time.time() - _GEMINI_TTS_LAST_TS)
        if wait > 0:
            log(f"⏳ Waiting {wait:.1f}s to stay safely within Gemini TTS free-tier rate limit...")
            time.sleep(wait)

    pace_desc = (
        "brisk, confident, hook-in documentary pace like a top Bangladeshi engineering channel (~150 words per minute)"
        if is_short
        else "calm, authoritative, unhurried documentary pace"
    )
    style_str = (
        f"Deep, warm, self-assured male Bangladeshi Bangla (bn-BD) documentary narrator with a {pace_desc}. "
        "Pronounce every Bengali word and consonant with crisp studio clarity, never monotone. "
        "Add subtle curiosity and a tiny suspense pause right before every 'কেন' or 'কীভাবে' reveal. "
        "Breathe naturally and pause about half a second between blank-line paragraphs."
    )

    for model in GEMINI_TTS_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

        if "3.8" in model:
            variants = [
                {
                    "contents": [{"role": "user", "parts": [{"text": combined_text, "speech_metadata": {"style": style_str}}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"voice": voice_name}},
                    },
                },
                {
                    "contents": [{"role": "user", "parts": [{"text": combined_text}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                    },
                },
            ]
        else:
            variants = [
                {
                    "contents": [{"role": "user", "parts": [{"text": f"Read the following Bangladeshi Bangla documentary script clearly and expressively, with crisp pronunciation of every word and a short pause between paragraphs:\n\n{combined_text}"}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                    },
                }
            ]

        for v_idx, payload in enumerate(variants, start=1):
            try:
                _GEMINI_TTS_LAST_TS = time.time()
                resp = requests.post(url, headers=headers, json=payload, timeout=75)
                if resp.status_code == 200:
                    data = resp.json()
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    for p in parts:
                        inline = p.get("inlineData") or p.get("inline_data")
                        if inline and inline.get("data"):
                            raw = base64.b64decode(inline["data"])
                            mime = inline.get("mimeType") or inline.get("mime_type") or ""
                            if _decode_gemini_audio_to_wav(raw, mime, out_wav, tmp_dir):
                                _GEMINI_TTS_CALLS += 1
                                return model
                elif resp.status_code == 429:
                    log(f"Gemini TTS ({model}) quota reached (429): {resp.text[:140]}")
                    _GEMINI_TTS_DISABLED = True
                    return None
                elif resp.status_code == 400 and v_idx < len(variants):
                    continue
                else:
                    log(f"Gemini TTS ({model}) HTTP {resp.status_code}: {resp.text[:150]}")
                    break
            except requests.Timeout:
                log(f"Gemini TTS ({model}) timed out (possible daily quota cap); falling back to crisp Edge-TTS.")
                _GEMINI_TTS_DISABLED = True
                return None
            except Exception as exc:
                log(f"Gemini TTS ({model}) error: {exc}")
                break
    return None


def split_wav_by_scenes(batch_wav: Path, scene_texts: list[str], out_wavs: list[Path]) -> list[float]:
    """
    Split a batched 48kHz stereo PCM WAV into per-scene WAVs by snapping proportional
    text boundaries onto the quietest real breath/pause valleys (zero mid-word cuts!).
    """
    with wave.open(str(batch_wav), "rb") as wf:
        nch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sw != 2:
        raise RuntimeError("Expected 16-bit PCM WAV for scene splitting.")
    samples = np.frombuffer(raw, dtype=np.int16).reshape(-1, nch)
    total_samples = samples.shape[0]
    total_dur = total_samples / float(sr)

    k = len(scene_texts)
    if k == 1:
        shutil.copyfile(batch_wav, out_wavs[0])
        return [total_dur]

    # Compute 10ms-hop RMS energy curve using 40ms window
    mono = samples.mean(axis=1).astype(np.float32) / 32768.0
    hop = max(1, int(sr * 0.010))
    win = max(hop, int(sr * 0.040))
    sq = mono * mono
    csum = np.concatenate([[0.0], np.cumsum(sq, dtype=np.float64)])
    n_frames = max(1, (total_samples - win) // hop + 1)
    starts = np.arange(n_frames) * hop
    rms = np.sqrt(np.maximum(0.0, (csum[starts + win] - csum[starts]) / win))
    rms_norm = rms / (float(np.percentile(rms, 90)) + 1e-6)

    weights = [
        max(8.0, len(t) + 7.0 * (t.count("।") + t.count("?") + t.count("!")) + 2.5 * t.count(","))
        for t in scene_texts
    ]
    total_w = sum(weights)

    cuts = [0]
    cum_w = 0.0
    for j in range(k - 1):
        cum_w += weights[j]
        expected_sec = total_dur * (cum_w / total_w)
        avg_seg = total_dur * (min(weights[j], weights[j + 1]) / total_w)
        search_rad = min(2.4, max(0.65, avg_seg * 0.34))

        min_sec = (cuts[-1] / float(sr)) + 0.75
        max_sec = total_dur - 0.75 * (k - 1 - j)
        lo_sec = max(min_sec, expected_sec - search_rad)
        hi_sec = min(max_sec, expected_sec + search_rad)

        if hi_sec <= lo_sec:
            best_sample = int(round(max(min_sec, min(max_sec, expected_sec)) * sr))
        else:
            lo_f = max(0, int((lo_sec * sr) // hop))
            hi_f = min(n_frames - 1, int((hi_sec * sr) // hop))
            if hi_f <= lo_f:
                best_sample = int(round(expected_sec * sr))
            else:
                f_idx = np.arange(lo_f, hi_f + 1)
                f_sec = (f_idx * hop + win * 0.5) / float(sr)
                # Prefer true silence valleys, lightly favoring proximity to expected ratio
                dist_pen = 0.14 * np.abs(f_sec - expected_sec) / max(0.2, search_rad)
                score = rms_norm[lo_f : hi_f + 1] + dist_pen
                best_f = int(f_idx[int(np.argmin(score))])
                best_sample = int(min(total_samples - 1, best_f * hop + win // 2))
        cuts.append(best_sample)
    cuts.append(total_samples)

    fade_n = int(sr * 0.015)  # 15ms click-free fade on slice boundaries
    durations: list[float] = []
    for i in range(k):
        seg = samples[cuts[i] : cuts[i + 1]].copy().astype(np.float32)
        if seg.shape[0] > fade_n * 2:
            ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)[:, None]
            seg[:fade_n] *= ramp
            seg[-fade_n:] *= ramp[::-1]
        pcm_out = np.clip(seg, -32767, 32767).astype(np.int16)
        with wave.open(str(out_wavs[i]), "wb") as wf:
            wf.setnchannels(nch)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm_out.tobytes())
        durations.append(max(0.5, seg.shape[0] / float(sr)))
    return durations


async def _edge_tts_async(text: str, voice: str, rate: str, out_mp3: Path) -> list[dict[str, Any]]:
    import edge_tts

    kwargs: dict[str, Any] = {"voice": voice, "rate": rate}
    try:
        comm = edge_tts.Communicate(text, boundary="WordBoundary", **kwargs)
    except TypeError:
        comm = edge_tts.Communicate(text, **kwargs)

    words: list[dict[str, Any]] = []
    with out_mp3.open("wb") as audio_file:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype in ("WordBoundary", "SentenceBoundary"):
                offset_sec = chunk.get("offset", 0) / 10_000_000.0
                dur_sec = chunk.get("duration", 0) / 10_000_000.0
                wtxt = str(chunk.get("text", "")).strip()
                if wtxt:
                    words.append({"text": wtxt, "start": offset_sec, "end": offset_sec + dur_sec, "type": ctype})
    return words


def synthesize_scene_audio(text: str, voice: str, rate: str, out_wav: Path, tmp_dir: Path) -> tuple[float, list[dict[str, Any]]]:
    """Generate clean 48kHz stereo WAV for one scene via Edge-TTS (with crisp fallback) and return (duration_sec, word_timings)."""
    clean_text = clean_text_for_tts(text)
    raw_mp3 = tmp_dir / f"{out_wav.stem}_raw.mp3"
    words: list[dict[str, Any]] = []
    ok = False

    # Try selected voice first; if blocked, try alternate crisp Bengali neural voice before gTTS
    fallback_voice = "bn-IN-BashkarNeural" if "Pradeep" in voice else "bn-IN-TanishaaNeural"
    voice_tries = [voice, voice, fallback_voice]
    for attempt, v_try in enumerate(voice_tries, start=1):
        try:
            words = asyncio.run(_edge_tts_async(clean_text, v_try, rate, raw_mp3))
            if raw_mp3.exists() and raw_mp3.stat().st_size > 1500:
                ok = True
                break
        except Exception as exc:
            log(f"Edge-TTS ({v_try}) retry {attempt}: {exc}")
            time.sleep(1.8 * attempt)

    if not ok:
        log("⚠️ Falling back to gTTS (Bangla) for this scene...")
        from gtts import gTTS
        tts = gTTS(text=clean_text, lang="bn", slow=False)
        tts.save(str(raw_mp3))
        words = []

    # Convert to clean uniform 48kHz stereo PCM WAV with gentle start trim (keeps final syllable intact!)
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(raw_mp3),
        "-ar", "48000", "-ac", "2",
        "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-46dB",
        "-c:a", "pcm_s16le",
        str(out_wav),
    ])
    raw_mp3.unlink(missing_ok=True)
    dur = get_media_duration(out_wav)
    return dur, words


def synthesize_all_scenes_consistent(
    narrations: list[str],
    voice_choice: str,
    is_short: bool,
    tmp_dir: Path,
) -> tuple[list[tuple[Path, float, list[dict[str, Any]]]], str]:
    """
    Synthesize all scenes using ONE consistent, ultra-clear Bangla voice engine:
      1) Primary: Google Gemini Studio AI TTS (batched: 1 call per Short, ~3 calls per Long)
         for human-like, expressive, studio-clear Bangladeshi Bangla pronunciation.
      2) Automatic fallback: Unhurried crisp Edge-TTS (-2% Short / -5% Long) so zero words slur.
    """
    cleaned = [clean_text_for_tts(t) for t in narrations]
    n = len(cleaned)
    out_wavs = [tmp_dir / f"voice_{i+1:02d}.wav" for i in range(n)]

    # --- Try 1: Batched Gemini Studio AI TTS ---
    # 14-scene Deep Short -> 2 crisp batches of 7 (only 2 RPD!), fast Short -> 1 batch, Long -> 3 batches
    gem_voice = GEMINI_VOICES.get(voice_choice, "Charon")
    batch_size = 7 if (is_short and n > 8) else (n if is_short else 5)
    gem_results: list[tuple[Path, float, list[dict[str, Any]]]] = []
    gem_model_used = ""
    gem_ok = True

    if _clean_secret("GEMINI_API_KEY") and not _GEMINI_TTS_DISABLED:
        log(f"🎙️ Attempting Gemini Studio AI TTS ({gem_voice}) in {math.ceil(n / batch_size)} batch(es)...")
        for b_start in range(0, n, batch_size):
            b_texts = cleaned[b_start : b_start + batch_size]
            b_outs = out_wavs[b_start : b_start + batch_size]
            b_wav = tmp_dir / f"gem_batch_{b_start}.wav"
            joined = "\n\n".join(b_texts)
            model_used = _call_gemini_tts_batch(joined, gem_voice, b_wav, tmp_dir, is_short=is_short)
            if not model_used:
                gem_ok = False
                break
            gem_model_used = model_used
            total_dur = get_media_duration(b_wav)
            word_cnt = max(1, sum(len(x.split()) for x in b_texts))
            if total_dur < word_cnt * 0.16 or total_dur > word_cnt * 2.1:
                log(f"⚠️ Gemini TTS batch duration sanity check failed ({total_dur:.1f}s for {word_cnt} words); switching to Edge-TTS.")
                gem_ok = False
                break
            try:
                durs = split_wav_by_scenes(b_wav, b_texts, b_outs)
            except Exception as exc:
                log(f"⚠️ Gemini batch split failed ({exc}); switching to Edge-TTS.")
                gem_ok = False
                break
            b_wav.unlink(missing_ok=True)
            for p_wav, d in zip(b_outs, durs):
                gem_results.append((p_wav, d, []))

        if gem_ok and len(gem_results) == n:
            label = f"Gemini Studio AI TTS ({gem_model_used} / {gem_voice})"
            log(f"✅ Voice synthesized with {label}!")
            return gem_results, label

    # --- Try 2: Unhurried, crisp Edge-TTS across ALL scenes (consistent voice!) ---
    edge_voice = VOICES.get(voice_choice, VOICES["male"])
    edge_rate = "-6%"
    label = f"Edge-TTS ({edge_voice}, rate={edge_rate})"
    log(f"🎙️ Synthesizing crisp voice with {label}...")
    edge_results: list[tuple[Path, float, list[dict[str, Any]]]] = []
    for i, raw_text in enumerate(narrations):
        p_wav = out_wavs[i]
        d, wt = synthesize_scene_audio(raw_text, edge_voice, edge_rate, p_wav, tmp_dir)
        edge_results.append((p_wav, d, wt))
    return edge_results, label


def build_scene_subtitle_chunks(
    text: str,
    scene_start: float,
    speech_duration: float,
    word_timings: list[dict[str, Any]],
    max_words: int = 5,
    max_chars: int = 34,
) -> list[dict[str, Any]]:
    """
    Build clean, 100%-spelling-accurate Bangla subtitle chunks synced to scene audio.
    Uses Edge-TTS WordBoundary timings when dense enough; otherwise aligns cleanly by
    Bangla punctuation & character length for rock-solid lip/voice sync.
    """
    wb = [w for w in word_timings if w.get("type") == "WordBoundary"]
    if len(wb) >= 3:
        chunks: list[dict[str, Any]] = []
        buf: list[dict[str, Any]] = []
        for w in wb:
            cand_text = " ".join(x["text"] for x in buf + [w])
            if buf and (len(buf) >= max_words or len(cand_text) > max_chars):
                chunks.append({
                    "start": scene_start + buf[0]["start"],
                    "end": scene_start + max(buf[-1]["end"], buf[0]["start"] + 0.35),
                    "text": " ".join(x["text"] for x in buf),
                })
                buf = [w]
            else:
                buf.append(w)
            if w["text"].endswith(("।", "?", "!", "—")) and buf:
                chunks.append({
                    "start": scene_start + buf[0]["start"],
                    "end": scene_start + max(buf[-1]["end"], buf[0]["start"] + 0.35),
                    "text": " ".join(x["text"] for x in buf),
                })
                buf = []
        if buf:
            chunks.append({
                "start": scene_start + buf[0]["start"],
                "end": scene_start + min(speech_duration, max(buf[-1]["end"], buf[0]["start"] + 0.35)),
                "text": " ".join(x["text"] for x in buf),
            })
        if chunks:
            return chunks

    # Proportional sentence + clause + word chunk alignment (exact Bangla spelling preserved!)
    tokens = re.findall(r"\S+", text.strip())
    if not tokens:
        return []
    grouped: list[str] = []
    cur: list[str] = []
    for tok in tokens:
        cand = " ".join(cur + [tok])
        if cur and (len(cur) >= max_words or len(cand) > max_chars):
            grouped.append(" ".join(cur))
            cur = [tok]
        else:
            cur.append(tok)
        if tok.endswith(("।", "?", "!", ",")) and len(cur) >= max(2, max_words - 2):
            grouped.append(" ".join(cur))
            cur = []
    if cur:
        grouped.append(" ".join(cur))

    weights = [max(3, len(g) + (4 if g.endswith(("।", "?", "!")) else 0)) for g in grouped]
    total_w = sum(weights)
    cursor = scene_start
    out: list[dict[str, Any]] = []
    for g, w in zip(grouped, weights):
        seg_dur = speech_duration * (w / total_w)
        out.append({
            "start": cursor,
            "end": cursor + max(0.25, seg_dur - 0.03),
            "text": g,
        })
        cursor += seg_dur
    return out


# ---- "Big Word" captions: ONE huge word at a time, alternating white / hot-yellow ----
# Fastest possible reading load on a phone -> viewers keep eyes on screen -> completion rate up.
_BN_STRIP = "।,?!\"'()—–-"


def _is_big_token(tok: str) -> bool:
    t = tok.strip(_BN_STRIP)
    if not t:
        return False
    if re.search(r"[০-৯0-9]", t):
        return True                      # numbers always deserve the huge treatment
    if any(pw in t for pw in _POWER_WORDS_BN):
        return True
    return len(t) >= 4


_POWER_WORDS_BN = (
    "অসম্ভব", "অবিশ্বাস্য", "রহস্য", "গোপন", "ভয়ংকর", "ভয়ংকর", "বিপজ্জনক",
    "নিখোঁজ", "ধ্বংস", "চমক", "সত্য", "মৃত্যু", "প্রথম", "শেষ", "কখনো", "হঠাৎ",
    "আশ্চর্য", "অদ্ভুত", "মহাকাশ", "পৃথিবী", "নাসা", "বিজ্ঞানী", "কোটি", "হাজার", "লক্ষ",
)


def _big_word_captions(chunks: list[dict[str, Any]]) -> list[str]:
    """ASS dialogue lines: one huge pop-in word per beat, white <-> gold alternating, power words in red-gold."""
    accents = ["&H00FFFFFF&", "&H003BE8FF&"]   # white, then warm yellow (BGR)
    out: list[str] = []
    beat = 0
    for ch in chunks:
        st = format_timestamp_ass(ch["start"])
        en = format_timestamp_ass(ch["end"])
        raw_txt = ch["text"].replace("\\", "").replace("{", "(").replace("}", ")").strip()
        if not raw_txt:
            continue
        words = raw_txt.split()
        # Long words-groups: show 2 words stacked, never a whole sentence wall
        if len(words) > 2:
            pairs = [" ".join(words[i:i + 2]) for i in range(0, len(words), 2)]
            span = max(0.18, (ch["end"] - ch["start"]) / len(pairs))
            for j, grp in enumerate(pairs):
                t0 = format_timestamp_ass(ch["start"] + j * span)
                t1 = format_timestamp_ass(ch["start"] + (j + 1) * span)
                strong = _is_big_token(grp)
                col = "&H003BE8FF&" if strong else accents[beat % 2]
                beat += 1
                out.append(
                    f"Dialogue: 0,{t0},{t1},BigWord,,0,0,0,,"
                    + r"{\fscx118\fscy118\t(0,70,\fscx100\fscy100)\c" + col + "}" + grp + "\n"
                )
            continue
        grp = raw_txt
        col = "&H003BE8FF&" if _is_big_token(grp) else accents[beat % 2]
        beat += 1
        out.append(
            f"Dialogue: 0,{st},{en},BigWord,,0,0,0,,"
            + r"{\fscx118\fscy118\t(0,70,\fscx100\fscy100)\c" + col + "}" + grp + "\n"
        )
    return out


def _style_short_caption_words(txt: str) -> str:
    """Highlight whole numbers/power words in glowing gold inside crisp white Shorts captions (conjunct-safe!)."""
    tokens = txt.split()
    if not tokens:
        return txt
    highlighted = 0
    out: list[str] = []
    for tok in tokens:
        clean_tok = tok.strip("।,?!—-()\"'")
        is_num = bool(re.search(r"[০-৯0-9]", clean_tok))
        is_power = any(pw in clean_tok for pw in _POWER_WORDS_BN)
        if (is_num or is_power) and highlighted < 2:
            out.append(r"{\c&H0000E6FF&}" + tok + r"{\c&H00FFFFFF&}")
            highlighted += 1
        else:
            out.append(tok)
    if highlighted == 0 and len(out) >= 2:
        # Highlight the most dramatic (longest) whole word for viral 2-tone visual punch!
        best_i = max(range(len(tokens)), key=lambda i: len(tokens[i]))
        out[best_i] = r"{\c&H0000E6FF&}" + tokens[best_i] + r"{\c&H00FFFFFF&}"
    return " ".join(out)


def write_ass_subtitles(
    chunks: list[dict[str, Any]],
    out_ass: Path,
    width: int,
    height: int,
    font_name: str,
    is_short: bool,
) -> None:
    if is_short:
        # Clean, sleek 2-tone (pure white + warm golden highlights) with subtle pop-in
        # Compact enough that photorealistic engineering visuals stay the star of the screen!
        fontsize = 62
        primary = "&H00FFFFFF"   # Crisp pure white base (power words & numbers glow gold!)
        outline_col = "&H00000000"
        back_col = "&HA8000000"
        outline = 4
        shadow = 2
        margin_l = 70
        margin_r = 70
        margin_v = 300
    else:
        # Crisp Netflix/cinema documentary subtitles at bottom center
        fontsize = 52
        primary = "&H00FFFFFF"
        outline_col = "&H0006080E"
        back_col = "&HA8000000"
        outline = 4
        shadow = 2
        margin_l = 140
        margin_r = 140
        margin_v = 56

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{fontsize},{primary},&H000000FF,{outline_col},{back_col},-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,{margin_l},{margin_r},{margin_v},1
Style: BigWord,{font_name},104,&H00FFFFFF,&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,1,7,4,5,60,60,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    if is_short:
        lines.extend(_big_word_captions(chunks))
        out_ass.write_text("".join(lines), encoding="utf-8")
        return
    for ch in chunks:
        st = format_timestamp_ass(ch["start"])
        en = format_timestamp_ass(ch["end"])
        raw_txt = ch["text"].replace("\\", "").replace("{", "(").replace("}", ")").strip()
        if not raw_txt:
            continue
        words = raw_txt.split()
        if is_short:
            if len(raw_txt) > 19 and len(words) >= 4:
                mid = len(words) // 2
                l1 = _style_short_caption_words(" ".join(words[:mid]))
                l2 = _style_short_caption_words(" ".join(words[mid:]))
                txt = r"{\fscx92\fscy92\t(0,85,\fscx100\fscy100)}" + l1 + r"\N" + l2
            else:
                txt = r"{\fscx92\fscy92\t(0,85,\fscx100\fscy100)}" + _style_short_caption_words(raw_txt)
        else:
            if len(raw_txt) > 46 and len(words) >= 7:
                mid = len(words) // 2
                txt = r"{\fad(80,60)}" + " ".join(words[:mid]) + r"\N" + " ".join(words[mid:])
            else:
                txt = r"{\fad(80,60)}" + raw_txt
        lines.append(f"Dialogue: 0,{st},{en},Default,,0,0,0,,{txt}\n")

    out_ass.write_text("".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Hybrid Media Fetcher (Wikimedia/NASA + Cloudflare FLUX AI + Pixabay HD)
# ---------------------------------------------------------------------------


def _save_verified_image(raw_bytes: bytes, dest: Path, min_dim: int = 400) -> bool:
    try:
        im = Image.open(io.BytesIO(raw_bytes))
        im.load()
        if im.width < min_dim or im.height < min_dim:
            return False
        if im.mode not in ("RGB",):
            im = im.convert("RGB")
        dest.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest, format="JPEG", quality=93)
        return True
    except Exception:
        return False


def download_image(url: str, dest: Path) -> bool:
    try:
        time.sleep(0.25)
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        if r.status_code == 200 and len(r.content) > 8000:
            return _save_verified_image(r.content, dest, min_dim=450)
    except Exception:
        pass
    return False


def generate_cloudflare_flux_image(prompt: str, dest: Path, steps: int = 6) -> bool:
    acc_id = _clean_secret("CLOUDFLARE_ACCOUNT_ID")
    token = _clean_secret("CLOUDFLARE_API_TOKEN")
    if not (acc_id and token):
        return False

    clean_prompt = (
        f"{prompt.strip()}, authentic candid raw 35mm DSLR documentary photograph, "
        "natural realistic lighting, sharp industrial and environmental textures, "
        "real camera depth of field, high clarity photorealism, BBC National Geographic visual quality, "
        "not cartoon, not anime, not glowing fantasy neon CGI, zero text, no words, no watermark, no logos"
    )[:1800]

    url = f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    payloads = [
        {"prompt": clean_prompt, "steps": max(2, min(8, steps))},
        {"prompt": clean_prompt},
    ]
    for attempt, body in enumerate(payloads, start=1):
        try:
            r = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=90,
            )
            if r.status_code == 200:
                ctype = r.headers.get("Content-Type", "").lower()
                if ctype.startswith("image/"):
                    return _save_verified_image(r.content, dest, min_dim=320)
                data = r.json()
                b64 = data.get("result", {}).get("image") or data.get("image")
                if b64:
                    return _save_verified_image(base64.b64decode(b64), dest, min_dim=320)
            else:
                log(f"Cloudflare FLUX HTTP {r.status_code} (try {attempt}): {r.text[:160]}")
                if r.status_code in (401, 403):
                    return False
        except Exception as exc:
            log(f"Cloudflare FLUX retry {attempt}: {exc}")
        time.sleep(1.5)
    return False


# Words that must NEVER count as a relevance match (they appear in almost every stock clip)
_STOP_TAGS = {
    "video", "videos", "footage", "background", "nature", "natural", "outdoor", "outdoors",
    "sky", "light", "lights", "machine", "machines", "technology", "industrial", "industry",
    "travel", "landscape", "business", "concept", "abstract", "camera", "detail", "closeup",
    "close-up", "close", "up", "shot", "clip", "real", "hd", "4k", "cinematic", "modern",
    "world", "day", "time", "life", "people", "man", "woman", "person", "power", "energy",
    "motion", "speed", "fast", "slow", "old", "new", "large", "big", "small", "city", "road",
    "water", "dark", "night", "sunset", "clouds", "cloud", "weather", "transport",
}


def _topic_relevance_terms(topic_en: str, category_bn: str) -> set[str]:
    """Specific visible subject, not broad background such as water/sky/sea."""
    title = str(topic_en).lower()
    groups = [
        (("submarine",), {"submarine", "submarines"}),
        (("train", "rail", "locomotive", "shinkansen", "wheelset", "track ballast", "vigilance control"),
         {"train", "railway", "rail", "locomotive"}),
        (("metro", "third rail"), {"metro", "subway", "train"}),
        (("aircraft", "airplane", "flight", "arresting", "bird strike", "ejection", "fuel tank"),
         {"airplane", "aircraft", "plane", "airport"}),
        (("ship", "marine", "anchor", "icebreaker", "bulbous bow", "stuffing box"),
         {"ship", "vessel", "cargo", "boat"}),
        (("transformer",), {"transformer", "substation"}),
        (("electric", "power line", "stockbridge", "lightning rod"),
         {"electricity", "electrical", "pylon", "voltage", "electric"}),
        (("bridge", "cofferdam", "expansion joint"), {"bridge", "bridges", "cofferdam"}),
        (("tunnel", "boring"), {"tunnel", "tunnels", "boring"}),
        (("dam",), {"dam", "dams"}),
        (("elevator",), {"elevator", "lift"}),
        (("rocket", "spacex", "launch system"), {"rocket", "rockets", "launch"}),
        (("air conditioning",), {"air conditioner", "conditioning", "aircon"}),
        (("cable",), {"cable", "fiber", "fibre"}),
        (("oil platform",), {"oil", "platform", "rig"}),
    ]
    for needles, tags in groups:
        if any(needle in title for needle in needles):return tags
    # Only single-subject categories are safe as a fallback, not broad civil/tech.
    cat = str(category_bn)
    if 'রেল' in cat:return {'train','railway','rail','locomotive'}
    if 'এভি' in cat:return {'airplane','aircraft','plane'}
    if 'মেরিন' in cat:return {'ship','vessel','boat'}
    if 'ইলেক' in cat:return {'electricity','electrical','electric','voltage','pylon'}
    return set()


def _clip_is_relevant(tags: str, terms: set[str]) -> bool:
    if not terms:
        return False
    tag_words = {w for w in re.split(r"[^a-z]+", str(tags or "").lower()) if w and len(w) > 2}
    return bool(tag_words & terms)


SCENE_DETAIL = {"wheel","wheels","propeller","brake","brakes","cable","tire","tyre",
 "wing","wings","engine","engines","transformer","ballast","tunnel","bridge",
 "anchor","insulator","rail","track","tracks","crane","pylon","dam","door",
 "signal","cockpit","shaft","piston","turbine","battery","landing","launch"}

def _scene_matches_tags(query: str, tags: str, subject: set[str]) -> bool:
    tag_words = set(re.findall(r"[a-z]+",str(tags).lower()))
    detail = set(re.findall(r"[a-z]+",str(query).lower())) & SCENE_DETAIL
    # Scene detail words must match too, not just a broad ship/train/airplane tag.
    detail -= subject
    if detail and not (detail & tag_words):return False
    return True


def fetch_pixabay_video(query: str, dest: Path, used_urls: set[str], must_terms: set[str] | None = None) -> str | None:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": api_key,
                "q": query[:80],
                "per_page": 8,
                "safesearch": "true",
            },
            timeout=25,
        )
        if r.status_code != 200:
            return None
        hits = r.json().get("hits", [])
        random.shuffle(hits)
        required = set(must_terms or [])
        if not required:
            return None  # no defined subject => no misleading video
        if required:
            on_topic = [h for h in hits if _clip_is_relevant(str(h.get("tags", "")), required)
                        and _scene_matches_tags(query, str(h.get("tags", "")), required)]
            if on_topic:
                hits = on_topic
            else:
                log(f"🚫 No on-topic Pixabay clip for '{query}' (relevance gate) — skipping this query.")
                return None
        for h in hits:
            vids = h.get("videos", {})
            # Choose the BEST variant that fits the 48MB ceiling (never download a clip we must throw away)
            size_cap = 48 * 1024 * 1024
            cands: list[dict[str, Any]] = []
            for name_v, min_w in (("large", 1280), ("medium", 640), ("small", 320)):
                v0 = vids.get(name_v)
                if not v0 or not v0.get("url"):
                    continue
                if int(v0.get("width") or 0) < min_w:
                    continue
                sz0 = int(v0.get("size") or 0)
                if sz0 > size_cap:
                    continue
                cands.append(v0)
            chosen = cands[0] if cands else None
            if not chosen:
                # explicit fallback: medium even if smaller (still real HD-ish footage)
                chosen = vids.get("medium") if vids.get("medium") and int(vids["medium"].get("width") or 0) >= 640 else None
            if not chosen or not chosen.get("url"):
                continue
            if min(int(chosen.get("width") or 0), int(chosen.get("height") or 0)) < 720 or max(int(chosen.get("width") or 0), int(chosen.get("height") or 0)) < 1280:
                continue
            vurl = chosen["url"]
            if vurl in used_urls:
                continue
            expected = int(chosen.get("size") or 0)
            try:
                with requests.get(vurl, timeout=(20, 120), stream=True) as vr:
                    if vr.status_code != 200:
                        continue
                    total = int(vr.headers.get("Content-Length") or expected or 0)
                    got = 0
                    too_big = False
                    with dest.open("wb") as fh:
                        for chunk in vr.iter_content(chunk_size=262144):
                            if not chunk:
                                continue
                            fh.write(chunk)
                            got += len(chunk)
                            if got > 48 * 1024 * 1024:   # keep GitHub Actions disk safe
                                too_big = True
                                break
                    if too_big:
                        log(f"⚠️ Pixabay clip too large (>48MB), trying next hit ({query})")
                        dest.unlink(missing_ok=True)
                        continue
                    if total and got < total - 2048:  # download got cut short -> corrupt moov atom
                        log(f"⚠️ Pixabay clip truncated ({got}/{total} bytes), trying next ({query})")
                        dest.unlink(missing_ok=True)
                        continue
                if dest.exists() and dest.stat().st_size > 50_000 and probe_media_duration_strict(dest):
                    used_urls.add(vurl)
                    user = h.get("user", "Pixabay")
                    return f"Pixabay Video ({user})"
                dest.unlink(missing_ok=True)
            except requests.RequestException as exc_dl:
                log(f"Pixabay video download warning ({query}): {exc_dl}")
                dest.unlink(missing_ok=True)
    except Exception as exc:
        log(f"Pixabay video warning ({query}): {exc}")
    return None


def fetch_pixabay_image(query: str, dest: Path, used_urls: set[str], vertical: bool = False) -> str | None:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": api_key,
                "q": query[:80],
                "image_type": "photo",
                "orientation": "vertical" if vertical else "horizontal",
                "safesearch": "true",
                "per_page": 8,
            },
            timeout=25,
        )
        if r.status_code != 200:
            return None
        hits = r.json().get("hits", [])
        random.shuffle(hits)
        for h in hits:
            iurl = h.get("largeImageURL") or h.get("webformatURL")
            if not iurl or iurl in used_urls:
                continue
            if download_image(iurl, dest):
                used_urls.add(iurl)
                return f"Pixabay Photo ({h.get('user', 'Pixabay')})"
    except Exception:
        pass
    return None


def make_fallback_backdrop(dest: Path, width: int, height: int, seed: int) -> None:
    """Create a deep cinematic starry gradient frame so a single network outage never crashes rendering."""
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    palettes = [
        ((10, 18, 36), (26, 56, 86)),
        ((20, 12, 28), (64, 34, 62)),
        ((12, 22, 24), (32, 68, 66)),
        ((24, 16, 12), (72, 48, 28)),
    ]
    c1, c2 = palettes[seed % len(palettes)]
    dist = np.sqrt((x - 0.55) ** 2 + (y - 0.42) ** 2)
    t = np.clip(1.0 - dist * 1.35, 0.0, 1.0)
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    for ch in range(3):
        arr[:, :, ch] = np.clip(c1[ch] + (c2[ch] - c1[ch]) * t, 0, 255).astype(np.uint8)
    # Soft atmospheric dust/stars
    for _ in range(140):
        sx = int(rng.integers(0, width))
        sy = int(rng.integers(0, height))
        b = int(rng.integers(140, 240))
        arr[max(0, sy - 1) : sy + 2, max(0, sx - 1) : sx + 2] = (b, b, min(255, b + 12))
    Image.fromarray(arr).filter(ImageFilter.GaussianBlur(radius=0.6)).save(dest, "JPEG", quality=90)


def fetch_scene_media(
    scene: dict[str, Any],
    scene_idx: int,
    real_image_pool: list[dict[str, str]],
    used_urls: set[str],
    tmp_dir: Path,
    width: int,
    height: int,
    credits: list[str],
    ai_budget: dict[str, int],
    prefer_broll: bool = False,
    topic_en: str = "",
    broll_keywords: list[str] | None = None,
    focus_terms: set[str] | None = None,
    category_bn: str = "",
) -> tuple[str, Path]:
    """Return verified subject-specific moving video only; otherwise fail closed."""
    topic_data_broll = list(broll_keywords or [])
    focus = set(focus_terms or _topic_relevance_terms(topic_en, category_bn))
    pref = str(scene.get("media_type", "ai_art")).lower()
    stock_q = str(scene.get("stock_query", "space stars mystery")).strip()
    ai_prompt = str(scene.get("ai_prompt", f"cinematic documentary scene of {stock_q}")).strip()
    is_vert = height > width

    img_dest = tmp_dir / f"scene_{scene_idx:02d}.jpg"
    vid_dest = tmp_dir / f"scene_{scene_idx:02d}.mp4"

    def _asset_gate(jpg_or_vid: Path, dest_img: Path, kind2: str) -> bool:
        """Reject junk assets (green-screen boxes, flat/blank frames, blown-out) before they enter the video."""
        try:
            if kind2 == "video":
                return extract_clean_frame(jpg_or_vid, dest_img, 320, 568) and frame_is_usable(dest_img)
            return frame_is_usable(jpg_or_vid)
        except Exception:
            return True

    gate_probe = tmp_dir / f"gate_{scene_idx:02d}.jpg"

    def try_real_photo() -> tuple[str, Path] | None:
        for item in real_image_pool:
            u = item["url"]
            if u in used_urls:
                continue
            used_urls.add(u)
            if download_image(u, img_dest):
                if not _asset_gate(img_dest, gate_probe, "image"):
                    img_dest.unlink(missing_ok=True)
                    continue
                if item["credit"] not in credits:
                    credits.append(item["credit"])
                return ("image", img_dest)
        return None

    def try_stock_video() -> tuple[str, Path] | None:
        topic_q = str(topic_en).strip().lower()
        bank_q = list(topic_data_broll or [])
        queries: list[str] = []
        for q in [stock_q, f"{topic_q} {stock_q}"]:
            q = str(q).strip()[:80]
            if q and q.lower() not in [x.lower() for x in queries]:
                queries.append(q)
        for q in queries:
            cred = fetch_pixabay_video(q, vid_dest, used_urls, must_terms=focus)
            if cred:
                if not _asset_gate(vid_dest, gate_probe, "video"):
                    log(f"🚫 Junk clip rejected by quality gate (green-screen/flat frame) — trying next source.")
                    vid_dest.unlink(missing_ok=True)
                    continue
                if cred not in credits:
                    credits.append(cred)
                return ("video", vid_dest)
        return None

    def try_ai_art() -> tuple[str, Path] | None:
        if ai_budget["remaining"] <= 0:
            return None
        if generate_cloudflare_flux_image(ai_prompt, img_dest, steps=8 if scene_idx == 1 else 7):
            ai_budget["remaining"] -= 1
            if not _asset_gate(img_dest, gate_probe, "image"):
                img_dest.unlink(missing_ok=True)
                return None
            return ("image", img_dest)
        return None

    def try_pixabay_img() -> tuple[str, Path] | None:
        cred = fetch_pixabay_image(stock_q, img_dest, used_urls, vertical=is_vert)
        if cred:
            if not _asset_gate(img_dest, gate_probe, "image"):
                img_dest.unlink(missing_ok=True)
                return None
            if cred not in credits:
                credits.append(cred)
            return ("image", img_dest)
        return None

    got = try_stock_video()
    if got and got[0] == "video" and probe_media_duration_strict(got[1]):
        return got
    raise RuntimeError(f"Scene {scene_idx}: relevant real moving footage unavailable; refusing still-image fallback")


# ---------------------------------------------------------------------------
# Bangla Text Rendering via Pango (100% Perfect Conjuncts / যুক্তাক্ষর!)
# ---------------------------------------------------------------------------


def render_bangla_text_png(
    text: str,
    out_png: Path,
    font_name: str,
    font_size_px: int,
    color_hex: str = "#FFFFFF",
    max_width_px: int = 800,
    align: str = "left",
    bold: bool = True,
    outline_px: int = 0,
    outline_color: tuple[int, int, int, int] = (0, 0, 0, 235),
    shadow_offset: tuple[int, int] = (0, 0),
    font_ttf_fallback: str | None = None,
) -> Path | None:
    """Render properly shaped Bangla text (যুক্তাক্ষর-safe) to transparent PNG."""
    clean = str(text or "").strip()
    if not clean:
        return None

    pango_bin = shutil.which("pango-view")
    raw_png = out_png.with_name(out_png.stem + "_raw.png")

    rendered = False
    if pango_bin:
        weight = "Bold" if bold else "Normal"
        font_desc = f"{font_name} {weight} {font_size_px}"
        escaped = html.escape(clean)
        markup = f'<span foreground="{color_hex}">{escaped}</span>'
        cmd = [
            pango_bin,
            "--backend=cairo",
            "--background=transparent",
            "-q", "--no-display",
            "--pixels",
            f"--font={font_desc}",
            "--language=bn_BD",
            f"--align={align}",
            f"--width={max_width_px}",
            "--wrap=word-char",
            "--margin=14",
            "--line-spacing=1.18",
            "--markup",
            "-t", markup,
            "-o", str(raw_png),
        ]
        res = run_cmd(cmd, check=False)
        if res.returncode == 0 and raw_png.exists() and raw_png.stat().st_size > 200:
            rendered = True

    if not rendered:
        # Fallback: Pillow (works cleanly when libraqm/HarfBuzz is compiled in)
        try:
            fnt = ImageFont.truetype(font_ttf_fallback, font_size_px) if font_ttf_fallback else ImageFont.load_default()
        except Exception:
            fnt = ImageFont.load_default()
        dummy = Image.new("RGBA", (max_width_px + 40, font_size_px * 4), (0, 0, 0, 0))
        d = ImageDraw.Draw(dummy)
        bbox = d.multiline_textbbox((20, 20), clean, font=fnt, align=align)
        cw = max(10, bbox[2] - bbox[0] + 40)
        ch = max(10, bbox[3] - bbox[1] + 40)
        im_fb = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        dfb = ImageDraw.Draw(im_fb)
        dfb.multiline_text((20, 20), clean, font=fnt, fill=color_hex, align=align)
        im_fb.save(raw_png)

    fg = Image.open(raw_png).convert("RGBA")
    raw_png.unlink(missing_ok=True)

    pad = max(outline_px, abs(shadow_offset[0]), abs(shadow_offset[1])) + 12
    canvas = Image.new("RGBA", (fg.width + pad * 2, fg.height + pad * 2), (0, 0, 0, 0))
    alpha = fg.split()[3]

    # Soft drop shadow
    if shadow_offset != (0, 0):
        sh_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=max(3, outline_px + 2)))
        sh = Image.new("RGBA", fg.size, (0, 0, 0, 210))
        sh.putalpha(sh_alpha)
        canvas.alpha_composite(sh, (pad + shadow_offset[0], pad + shadow_offset[1]))

    # Crisp dark outline stroke via radial dilation
    if outline_px > 0:
        dilated = alpha.filter(ImageFilter.MaxFilter(size=outline_px * 2 + 1))
        out_layer = Image.new("RGBA", fg.size, outline_color)
        out_layer.putalpha(dilated)
        canvas.alpha_composite(out_layer, (pad, pad))

    canvas.alpha_composite(fg, (pad, pad))
    bbox = canvas.getbbox()
    if bbox:
        canvas = canvas.crop((
            max(0, bbox[0] - 4),
            max(0, bbox[1] - 4),
            min(canvas.width, bbox[2] + 4),
            min(canvas.height, bbox[3] + 4),
        ))
    canvas.save(out_png)
    return out_png


def make_scene_badge_png(
    badge_text: str,
    out_png: Path,
    font_name: str,
    font_ttf: str | None,
    is_short: bool,
) -> Path | None:
    txt = str(badge_text or "").strip()
    if not txt or len(txt) > 48:
        return None
    txt_png = out_png.with_name(out_png.stem + "_txt.png")
    fsize = 30 if is_short else 28
    built = render_bangla_text_png(
        txt, txt_png, font_name, fsize,
        color_hex="#F5F7FA",
        max_width_px=640 if is_short else 720,
        bold=True,
        outline_px=0,
        font_ttf_fallback=font_ttf,
    )
    if not built or not built.exists():
        return None
    t_im = Image.open(built).convert("RGBA")
    built.unlink(missing_ok=True)

    px, py = 22, 12
    accent_w = 8
    bw = accent_w + px + t_im.width + px
    bh = t_im.height + py * 2
    pill = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(pill)
    draw.rounded_rectangle([(0, 0), (bw - 1, bh - 1)], radius=12, fill=(10, 14, 24, 195), outline=(255, 200, 50, 140), width=2)
    draw.rounded_rectangle([(0, 0), (accent_w + 2, bh - 1)], radius=6, fill=(245, 185, 32, 245))
    pill.alpha_composite(t_im, (accent_w + px, py))
    pill.save(out_png)
    return out_png


def make_hook_banner_png(
    hook_text: str,
    category_bn: str,
    out_png: Path,
    font_name: str,
    font_ttf: str | None,
    is_short: bool,
) -> Path | None:
    """Create a bold, scroll-stopping opening title card overlay (first ~3.2s) to hook even muted scrollers!"""
    txt = str(hook_text or "").strip()
    if not txt:
        return None
    fsize = 56 if is_short else 66
    max_w = 880 if is_short else 1320
    t_png = out_png.with_name(out_png.stem + "_t.png")
    built = render_bangla_text_png(
        txt, t_png, font_name, fsize,
        color_hex="#FFD83B", max_width_px=max_w, align="center",
        bold=True, outline_px=5, shadow_offset=(4, 5),
        font_ttf_fallback=font_ttf,
    )
    if not built or not built.exists():
        return None
    tim = Image.open(built).convert("RGBA")
    built.unlink(missing_ok=True)

    if is_short:
        # InfoBangala-style 9:16 title card: bold yellow Bangla headline + red brush underline, transparent bg
        pad_x = 26
        cw = tim.width + pad_x * 2
        bar_h = 16
        ch = tim.height + bar_h + 14
        card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        card.alpha_composite(tim, (pad_x, 0))
        bar_w = int(tim.width * 0.88)
        bx0 = (cw - bar_w) // 2
        by0 = tim.height + 4
        d.rounded_rectangle([(bx0, by0), (bx0 + bar_w, by0 + bar_h)], radius=8, fill=(232, 42, 34, 255))
        if card.width > 980:
            sc_i = 980 / card.width
            card = card.resize((980, max(1, int(round(card.height * sc_i)))), Image.Resampling.LANCZOS)
        card.save(out_png)
        return out_png

    cat_im = None
    if category_bn.strip():
        c_png = out_png.with_name(out_png.stem + "_c.png")
        cb = render_bangla_text_png(
            category_bn.strip(), c_png, font_name, 28 if is_short else 30,
            color_hex="#FFFFFF", max_width_px=480, align="center",
            bold=True, font_ttf_fallback=font_ttf,
        )
        if cb and cb.exists():
            cat_im = Image.open(cb).convert("RGBA")
            cb.unlink(missing_ok=True)

    px, py = 34, 22
    cw = max(tim.width + px * 2, (cat_im.width + 64) if cat_im else 0)
    top_pill_h = (cat_im.height + 20) if cat_im else 0
    ch = top_pill_h + (10 if cat_im else 0) + tim.height + py * 2 + 6
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)

    box_top = (top_pill_h // 2) if cat_im else 0
    d.rounded_rectangle(
        [(0, box_top), (cw - 1, ch - 1)],
        radius=20,
        fill=(8, 12, 22, 215),
        outline=(255, 216, 59, 220),
        width=3,
    )
    d.rounded_rectangle([(cw // 4, ch - 8), (cw - cw // 4, ch - 2)], radius=3, fill=(235, 58, 46, 250))

    if cat_im:
        pw, ph = cat_im.width + 40, cat_im.height + 14
        px0 = (cw - pw) // 2
        d.rounded_rectangle([(px0, 0), (px0 + pw, ph)], radius=10, fill=(218, 38, 34, 250))
        card.alpha_composite(cat_im, (px0 + 20, 7))

    card.alpha_composite(tim, ((cw - tim.width) // 2, box_top + py + (top_pill_h // 2 if cat_im else 0)))
    limit_w = 960 if is_short else 1560
    if card.width > limit_w:
        sc = limit_w / card.width
        card = card.resize((limit_w, max(1, int(round(card.height * sc)))), Image.Resampling.LANCZOS)
    card.save(out_png)
    return out_png


def make_chapter_banner_png(
    chapter_num: int,
    chapter_title: str,
    out_png: Path,
    font_name: str,
    font_ttf: str | None,
) -> Path | None:
    """Create a sleek lower-third Netflix-style chapter title banner for Long (16:9) documentaries."""
    bn_num = str(chapter_num).zfill(2).translate(_EN_TO_BN_DIGITS)
    label = f"অধ্যায় {bn_num}"
    t1 = out_png.with_name(out_png.stem + "_1.png")
    t2 = out_png.with_name(out_png.stem + "_2.png")
    render_bangla_text_png(label, t1, font_name, 26, color_hex="#FFD83B", max_width_px=360, bold=True, font_ttf_fallback=font_ttf)
    render_bangla_text_png(chapter_title.strip(), t2, font_name, 42, color_hex="#FFFFFF", max_width_px=900, bold=True, outline_px=2, font_ttf_fallback=font_ttf)
    if not (t1.exists() and t2.exists()):
        return None
    im1 = Image.open(t1).convert("RGBA")
    im2 = Image.open(t2).convert("RGBA")
    t1.unlink(missing_ok=True)
    t2.unlink(missing_ok=True)

    bw = max(im1.width, im2.width) + 72
    bh = im1.height + im2.height + 34
    banner = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(banner)
    d.rounded_rectangle([(0, 0), (bw - 1, bh - 1)], radius=14, fill=(8, 12, 22, 220), outline=(255, 216, 59, 170), width=2)
    d.rounded_rectangle([(0, 0), (12, bh - 1)], radius=6, fill=(245, 185, 32, 255))
    banner.alpha_composite(im1, (32, 12))
    banner.alpha_composite(im2, (32, 16 + im1.height))
    banner.save(out_png)
    return out_png


def get_channel_tag() -> str:
    """Short 2-4 char channel monogram watermark (set optional GitHub variable CHANNEL_TAG; 'NONE' disables)."""
    raw = os.getenv("CHANNEL_TAG", "BF").strip()
    if raw.upper() in ("", "NONE", "OFF", "0"):
        return ""
    return raw[:5]


def make_channel_watermark_png(
    tag: str,
    out_png: Path,
    font_name: str,
    font_ttf: str | None,
    is_short: bool,
) -> Path | None:
    """Minimal, iconic bold white corner brand stamp with soft shadow (clean, zero clutter)."""
    txt = str(tag or "").strip()
    if not txt:
        return None
    fsize = 52 if is_short else 42
    raw = out_png.with_name(out_png.stem + "_raw.png")
    built = render_bangla_text_png(
        txt, raw, font_name, fsize,
        color_hex="#FFFFFF", max_width_px=260, bold=True,
        outline_px=3, shadow_offset=(3, 4),
        font_ttf_fallback=font_ttf,
    )
    if not built or not built.exists():
        return None
    im = Image.open(built).convert("RGBA")
    built.unlink(missing_ok=True)
    # Soft 92% crisp opacity so it looks broadcast-native
    r, g, b, a = im.split()
    a = a.point(lambda p: int(p * 0.92))
    im = Image.merge("RGBA", (r, g, b, a))
    im.save(out_png)
    return out_png


def build_vertical_cover_canvas(bg_image_path: Path) -> Image.Image:
    """1080x1920 colour-graded RGBA canvas from any source image (no text yet) + readable text-zone shade."""
    W, H = 1080, 1920
    bg = Image.open(bg_image_path).convert("RGB")
    scale = max(W / bg.width, H / bg.height)
    nw, nh = int(round(bg.width * scale)), int(round(bg.height * scale))
    bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
    bg = bg.crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H))

    # Punchy authentic documentary grade
    bg = ImageEnhance.Contrast(bg).enhance(1.16)
    bg = ImageEnhance.Color(bg).enhance(1.18)
    bg = ImageEnhance.Sharpness(bg).enhance(1.30)
    canvas = bg.convert("RGBA")

    # Soft top shade so the big headline always reads clearly
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    top_shade = np.clip((0.34 - y) / 0.34, 0.0, 1.0) ** 1.2
    shade = np.zeros((H, W, 4), dtype=np.uint8)
    shade[:, :, 3] = (top_shade * 130).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(shade, mode="RGBA"))
    return canvas


def save_vertical_cover(canvas: Image.Image, out_jpg: Path) -> Path:
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_jpg, format="JPEG", quality=92, optimize=True)
    log(f"🖼️ 9:16 Short cover saved: {out_jpg.name} ({out_jpg.stat().st_size // 1024} KB)")
    return out_jpg


def paint_vertical_cover_headline(canvas: Image.Image, headline_bn: str, font_name: str, font_ttf: str | None, tmp_dir: Path) -> None:
    """Draw the big IB-style yellow headline + red underline LOWER (y=310+) so YouTube's top UI crop never eats it."""
    W = canvas.width
    hl = str(headline_bn or "").strip()
    if not hl:
        return
    words = hl.split()
    if len(words) >= 5:
        mid = (len(words) + 1) // 2
        lines = [" ".join(words[:mid]), " ".join(words[mid:])]
    else:
        lines = [hl]
    ty = 310
    last_w = 0
    for ln_txt in lines:
        lp = tmp_dir / f"cover_ln_{abs(hash(ln_txt)) % 9999}.png"
        ok = render_bangla_text_png(
            ln_txt, lp, font_name, 104, color_hex="#FFD400",
            max_width_px=2600, bold=True, outline_px=10,
            shadow_offset=(9, 11), font_ttf_fallback=font_ttf,
        )
        if not ok or not lp.exists():
            continue
        lim = Image.open(lp).convert("RGBA")
        lp.unlink(missing_ok=True)
        r_fit = min(966 / lim.width, 1.0)
        if r_fit < 1.0:
            lim = lim.resize((max(1, int(lim.width * r_fit)), max(1, int(lim.height * r_fit))), Image.Resampling.LANCZOS)
        canvas.alpha_composite(lim, (56, ty))
        ty += lim.height - 6
        last_w = max(last_w, lim.width)
    if last_w:
        bar_w = int(min(860, last_w * 0.9))
        ImageDraw.Draw(canvas).rounded_rectangle(
            [(56, ty + 8), (56 + bar_w, ty + 22)], radius=7, fill=(226, 38, 30, 250)
        )


def create_short_cover_jpg(
    bg_image_path: Path,
    out_jpg: Path,
    font_name: str,
    font_ttf: str | None,
    tmp_dir: Path,
    headline_bn: str = "",
    category_bn: str = "",
) -> Path:
    """InfoBangala-style 1080x1920 vertical Shorts cover (image + optional headline + monogram)."""
    W, H = 1080, 1920
    canvas = build_vertical_cover_canvas(bg_image_path)

    # Subtle bottom edge darkening only for crisp corner watermark visibility
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    edge = np.clip((y - 0.80) / 0.20, 0.0, 1.0) ** 1.4
    grad = np.zeros((H, W, 4), dtype=np.uint8)
    grad[:, :, 3] = (edge * 95).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(grad, mode="RGBA"))

    # IB-style bold yellow headline + red underline (y=310+: safe below YouTube's top UI crop)
    paint_vertical_cover_headline(canvas, headline_bn, font_name, font_ttf, tmp_dir)

    tag = get_channel_tag()
    if tag:
        wm = make_channel_watermark_png(tag, tmp_dir / "cover_wm.png", font_name, font_ttf, is_short=True)
        if wm and wm.exists():
            wim = Image.open(wm).convert("RGBA")
            canvas.alpha_composite(wim, (W - wim.width - 54, H - wim.height - 72))

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_jpg, format="JPEG", quality=92, optimize=True)
    log(f"🖼️ Clean 9:16 Short cover saved: {out_jpg.name} ({out_jpg.stat().st_size // 1024} KB)")
    return out_jpg

def frame_is_usable(jpg_path: Path) -> bool:
    """Reject garbage frames (chroma-key green screens, blank/flat, blown-out, double-narrow stock clips)."""
    try:
        im = Image.open(jpg_path).convert("RGB")
        arr = np.asarray(im.resize((96, 96)), dtype=np.float32)
        # 1) chroma-key / neon green-screen box detection
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        green = (g > 130) & (g > r * 1.6) & (g > b * 1.6)
        if float(green.mean()) > 0.04:
            return False
        # 2) flat/empty image
        lum = arr.mean(axis=2)
        if float(lum.std()) < 14.0:
            return False
        # 3) completely blown out
        if float((lum > 245).mean()) > 0.45:
            return False
        return True
    except Exception:
        return False


def extract_clean_frame(video_path: Path, out_jpg: Path, width: int, height: int) -> bool:
    """Grab a crisp, usable frame from real b-roll footage (tries several timestamps; rejects junk frames)."""
    try:
        dur = get_media_duration(video_path)
    except Exception:
        dur = 0.0
    stamps = [min(max(dur * f, 0.4), max(0.5, dur - 0.2)) for f in (0.42, 0.2, 0.7, 0.55)] if dur > 0.6 else [0.3]
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},eq=contrast=1.12:saturation=1.18:brightness=0.01,unsharp=5:5:0.7:3:3:0"
    )
    for ts in stamps:
        try:
            run_cmd([
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{ts:.2f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", vf, "-q:v", "2", str(out_jpg),
            ])
        except Exception:
            continue
        if out_jpg.exists() and out_jpg.stat().st_size > 12_000 and frame_is_usable(out_jpg):
            return True
    out_jpg.unlink(missing_ok=True)
    return False


def create_youtube_thumbnail(
    bg_image_path: Path,
    badge_bn: str,
    line1_bn: str,
    line2_bn: str,
    out_jpg: Path,
    font_name: str,
    font_ttf: str | None,
    tmp_dir: Path,
) -> Path:
    """InfoBangala-style high-CTR 1280x720 thumbnail: huge bold YELLOW headline, thick dark outline,
    red brush underline, small red category chip — over real cinematic footage (no dark clutter box)."""
    W, H = 1280, 720
    bg = Image.open(bg_image_path).convert("RGB")
    scale = max(W / bg.width, H / bg.height)
    nw, nh = int(round(bg.width * scale)), int(round(bg.height * scale))
    bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
    bg = bg.crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H))

    # Punchy, vivid but photoreal grade (IB-style crisp real footage)
    bg = ImageEnhance.Contrast(bg).enhance(1.24)
    bg = ImageEnhance.Color(bg).enhance(1.30)
    bg = ImageEnhance.Sharpness(bg).enhance(1.32)
    canvas = bg.convert("RGBA")

    # Soft cinematic gradient only behind the text zone (left 58% + bottom), keeps the footage visible
    x = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    left = np.clip((0.60 - x) / 0.60, 0.0, 1.0) ** 1.25
    bottom = np.clip((y - 0.72) / 0.28, 0.0, 1.0) ** 1.4 * 0.75
    alpha_arr = np.clip((left * 0.62 + bottom) * 255, 0, 168).astype(np.uint8)
    grad = np.zeros((H, W, 4), dtype=np.uint8)
    grad[:, :, 2] = 14
    grad[:, :, 3] = alpha_arr
    canvas.alpha_composite(Image.fromarray(grad, mode="RGBA"))

    draw = ImageDraw.Draw(canvas)
    margin_x = 56
    cursor_y = 40

    # Small crisp red category chip (top)
    badge_txt = str(badge_bn or "").strip()
    if badge_txt:
        chip_png = tmp_dir / "t_chip.png"
        ok = render_bangla_text_png(
            badge_txt, chip_png, font_name, 27, color_hex="#FFFFFF",
            max_width_px=560, bold=True, font_ttf_fallback=font_ttf,
        )
        if ok and chip_png.exists():
            cim = Image.open(chip_png).convert("RGBA")
            pw, ph = cim.width + 40, cim.height + 16
            pill = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            pd = ImageDraw.Draw(pill)
            pd.rounded_rectangle([(0, 0), (pw - 1, ph - 1)], radius=9, fill=(214, 32, 26, 245))
            pill.alpha_composite(cim, (20, 8))
            canvas.alpha_composite(pill, (margin_x, cursor_y))
            cursor_y += ph + 14
            chip_png.unlink(missing_ok=True)

    def _block(text: str, size_px: int, color: str) -> tuple[Image.Image, int, int] | None:
        """Render ONE single line (no wrapping), then fit width/height caps."""
        if not str(text or "").strip():
            return None
        t_png = tmp_dir / f"t_line_{size_px}_{abs(hash(str(text))) % 9999}.png"
        if not render_bangla_text_png(
            str(text).strip(), t_png, font_name, size_px, color_hex=color,
            max_width_px=2600, bold=True, outline_px=11,
            shadow_offset=(10, 13), font_ttf_fallback=font_ttf,
        ) or not t_png.exists():
            return None
        im = Image.open(t_png).convert("RGBA")
        t_png.unlink(missing_ok=True)
        max_w, max_h = 975, 300
        r = min(max_w / im.width, max_h / im.height, 1.0)
        if r < 1.0:
            im = im.resize((max(1, int(im.width * r)), max(1, int(im.height * r))), Image.Resampling.LANCZOS)
        return im, im.width, im.height

    l1 = _block(line1_bn, 130, "#FFD400")   # IB signature yellow — HUGE
    l2 = _block(line2_bn, 108, "#FFFFFF")   # white second line for contrast
    if l1 is not None and l2 is not None and (l1[2] + l2[2]) > 470:
        l1 = _block(line1_bn, 112, "#FFD400")
        l2 = _block(line2_bn, 92, "#FFFFFF")
    if l1 is not None and l2 is not None and (l1[2] + l2[2]) > 470:
        l1 = _block(line1_bn, 98, "#FFD400")
        l2 = _block(line2_bn, 82, "#FFFFFF")
    used_w = 0
    for blk in (l1, l2):
        if blk is None:
            continue
        im, iw, ih = blk
        canvas.alpha_composite(im, (margin_x - 6, cursor_y))
        cursor_y += ih - 2
        used_w = iw

    # Red brush underline (signature IB accent) — sits right under the last headline line
    if used_w:
        bar_w = int(min(860, used_w * 0.96))
        by = cursor_y + 10
        draw.rounded_rectangle(
            [(margin_x, by), (margin_x + bar_w, by + 24)], radius=11, fill=(226, 38, 30, 252)
        )
        cursor_y = by + 40

    # Tiny bottom-right monogram (clean, like IB's corner logo)
    ctag = get_channel_tag()
    if ctag:
        wm = make_channel_watermark_png(ctag, tmp_dir / "thumb_wm.png", font_name, font_ttf, is_short=False)
        if wm and wm.exists():
            wim = Image.open(wm).convert("RGBA")
            canvas.alpha_composite(wim, (W - wim.width - 30, H - wim.height - 26))

    final_rgb = canvas.convert("RGB")
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    for q in (94, 88, 80, 68):
        final_rgb.save(out_jpg, format="JPEG", quality=q, optimize=True)
        if out_jpg.stat().st_size <= 1_900_000:
            break
    log(f"🖼️ Thumbnail created: {out_jpg.name} ({out_jpg.stat().st_size / 1024:.0f} KB)")
    return out_jpg

# ---------------------------------------------------------------------------
# Copyright-Free Documentary Ambient Music (User MP3s or Procedural Synth)
# ---------------------------------------------------------------------------


def prepare_background_music(duration_sec: float, out_wav: Path) -> Path:
    """Use custom MP3 from assets/music/ if present; otherwise generate lush dark ambient pad WAV."""
    user_tracks: list[Path] = []
    if MUSIC_DIR.exists():
        user_tracks = [
            p for p in MUSIC_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")
        ]

    if user_tracks:
        track = random.choice(user_tracks)
        log(f"🎵 Using custom background music: {track.name}")
        fade_out_st = max(0.5, duration_sec - 3.0)
        run_cmd([
            "ffmpeg", "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(track),
            "-t", f"{duration_sec:.3f}",
            "-ar", "48000", "-ac", "2",
            "-af", f"volume=0.075,afade=t=in:st=0:d=2.0,afade=t=out:st={fade_out_st:.2f}:d=3.0",
            "-c:a", "pcm_s16le",
            str(out_wav),
        ])
        return out_wav

    # Generate warm, moody, 100% copyright-free D-minor documentary ambient pad
    log("🎵 Synthesizing procedural copyright-free documentary ambient pad...")
    sr = 24000
    loop_sec = min(24.0, max(12.0, duration_sec))
    n = int(sr * loop_sec)
    t = np.linspace(0, loop_sec, n, endpoint=False, dtype=np.float32)

    # Smooth looping envelope using periodic integer cycles over loop_sec
    def _hz(freq: float) -> float:
        return round(freq * loop_sec) / loop_sec

    # Deep D-minor / suspended mystery drone (D2, A2, F3, A3, E4 subtle shimmer)
    freqs_l = [(_hz(73.42), 0.34), (_hz(110.0), 0.24), (_hz(174.61), 0.14), (_hz(220.0), 0.10), (_hz(329.63), 0.04)]
    freqs_r = [(_hz(73.65), 0.34), (_hz(109.75), 0.24), (_hz(174.9), 0.14), (_hz(219.6), 0.10), (_hz(293.66), 0.05)]

    lfo_l = 0.72 + 0.28 * np.sin(2 * np.pi * _hz(1.0 / 8.0) * t)
    lfo_r = 0.72 + 0.28 * np.sin(2 * np.pi * _hz(1.0 / 8.0) * t + 1.1)
    pulse = 0.88 + 0.12 * np.sin(2 * np.pi * _hz(0.5) * t)

    sig_l = np.zeros(n, dtype=np.float32)
    sig_r = np.zeros(n, dtype=np.float32)
    for f, amp in freqs_l:
        sig_l += amp * np.sin(2 * np.pi * f * t)
    for f, amp in freqs_r:
        sig_r += amp * np.sin(2 * np.pi * f * t + 0.4)

    sig_l *= lfo_l * pulse * 0.22
    sig_r *= lfo_r * pulse * 0.22

    # Subtle 2Hz heartbeat pulse (110 BPM feel) -> energy & forward motion without masking the voice
    beat_env = 0.80 + 0.20 * np.sin(2 * np.pi * _hz(2.0) * t) ** 2
    sig_l *= beat_env
    sig_r *= beat_env
    # Deep soft kick every beat: gives the cut-cuts rhythm that keeps scrollers locked in
    kick_t = (t % 0.5)
    kick = np.exp(-kick_t * 26.0) * np.sin(2 * np.pi * 58.0 * kick_t) * 0.30
    sig_l += kick
    sig_r += kick * 0.94

    stereo = np.stack([sig_l, sig_r], axis=1)
    pcm = np.clip(stereo * 32767.0, -32767, 32767).astype(np.int16)

    loop_wav = out_wav.with_name(out_wav.stem + "_loop.wav")
    with wave.open(str(loop_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    fade_out_st = max(0.5, duration_sec - 3.0)
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-stream_loop", "-1", "-i", str(loop_wav),
        "-t", f"{duration_sec:.3f}",
        "-ar", "48000", "-ac", "2",
        "-af", f"lowpass=f=480,volume=0.55,afade=t=in:st=0:d=2.2,afade=t=out:st={fade_out_st:.2f}:d=3.0",
        "-c:a", "pcm_s16le",
        str(out_wav),
    ])
    loop_wav.unlink(missing_ok=True)
    return out_wav


# ---------------------------------------------------------------------------
# FFmpeg Cinema Scene & Full-Video Renderer (Memory-Safe for GitHub Actions)
# ---------------------------------------------------------------------------


def _category_color_grade(category_bn: str) -> str:
    """Authentic documentary DSLR color grade tailored to each niche mood (natural, sharp, never over-cooked)."""
    cat = str(category_bn or "")
    if "মহাকাশ" in cat:
        return "eq=contrast=1.10:saturation=1.12:brightness=-0.02,colorbalance=rs=-0.04:bs=0.06:rh=0.02:bh=0.04"
    if "সমুদ্র" in cat or "মেরিন" in cat:
        return "eq=contrast=1.10:saturation=1.10:brightness=-0.02,colorbalance=rs=-0.05:gs=0.02:bs=0.06"
    if "রেল" in cat or "মেট্রো" in cat or "সিভিল" in cat:
        return "eq=contrast=1.08:saturation=1.06:brightness=-0.01,colorbalance=rs=0.02:bs=-0.01:rh=0.03"
    if "এভিয়েশন" in cat or "ইলেকট্রিক্যাল" in cat or "টেক" in cat:
        return "eq=contrast=1.09:saturation=1.08:brightness=-0.01,colorbalance=rs=-0.02:bs=0.03:rh=0.02"
    if "ইতিহাস" in cat or "সভ্যতা" in cat:
        return "eq=contrast=1.09:saturation=1.09:brightness=-0.01,colorbalance=rs=0.04:gs=0.01:bs=-0.04:rh=0.04:bh=-0.03"
    if "রহস্য" in cat:
        return "eq=contrast=1.11:saturation=1.05:brightness=-0.02,colorbalance=rs=-0.03:bs=0.04:rh=0.03:bh=-0.02"
    return "eq=contrast=1.08:saturation=1.08:brightness=-0.01,colorbalance=rs=-0.01:bs=0.02:rh=0.02"


def render_scene_clip(
    media_kind: str,
    media_path: Path,
    duration: float,
    width: int,
    height: int,
    fps: int,
    camera: str,
    badge_png: Path | None,
    out_mp4: Path,
    is_short: bool,
    category_bn: str = "",
    banner_png: Path | None = None,
    banner_kind: str = "hook",
    is_first_scene: bool = False,
) -> None:
    """Render one cinema-graded, sharpened animated scene clip with 6 dynamic camera moves + optional hook/chapter card."""
    if media_kind == "video":
        # Streamed/partial files can lose their moov atom -> make a clean local copy and probe it.
        robust = out_mp4.with_name(out_mp4.stem + "_src.mp4")
        try:
            shutil.copyfile(media_path, robust)
            assert probe_media_duration_strict(robust) is not None
            media_path = robust
        except Exception as exc:
            raise RuntimeError("moving footage unreadable; no still fallback") from exc

    frames = max(fps, int(round(duration * fps)))
    denom = max(1, frames)
    fade_d = 0.06 if is_short else min(0.20, duration * 0.14)
    fade_out_st = max(0.05, duration - fade_d)
    grade = _category_color_grade(category_bn)

    if media_kind == "image":
        sw = int(round(width * 1.26)) // 2 * 2
        sh = int(round(height * 1.26)) // 2 * 2
        if camera == "zoom_out":
            zp = f"zoompan=z='1.16-0.15*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        elif camera == "pan_left":
            zp = f"zoompan=z='1.14':x='(iw-iw/zoom)*(1-on/{denom})':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
        elif camera == "pan_right":
            zp = f"zoompan=z='1.14':x='(iw-iw/zoom)*(on/{denom})':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}"
        elif camera == "diag_in_right":
            zp = f"zoompan=z='1.02+0.14*(on/{denom})':x='(iw-iw/zoom)*(0.25+0.50*(on/{denom}))':y='(ih-ih/zoom)*(0.25+0.50*(on/{denom}))':d={frames}:s={width}x{height}:fps={fps}"
        elif camera == "diag_in_left":
            zp = f"zoompan=z='1.02+0.14*(on/{denom})':x='(iw-iw/zoom)*(0.75-0.50*(on/{denom}))':y='(ih-ih/zoom)*(0.65-0.40*(on/{denom}))':d={frames}:s={width}x{height}:fps={fps}"
        elif camera == "punch_in":
            zp = f"zoompan=z='1.0+0.12*min(on/14,1)+0.06*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        else:
            zp = f"zoompan=z='1.0+0.16*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"

        base_chain = (
            f"[0:v]scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={sw}:{sh},setsar=1,{zp},"
            f"unsharp=5:5:0.55:3:3:0.0,{grade},"
            f"vignette=angle=PI/4.6"
        )
        inputs = ["-i", str(media_path)]
    else:
        base_chain = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},setsar=1,"
            f"unsharp=5:5:0.45:3:3:0.0,{grade},"
            f"vignette=angle=PI/4.6"
        )
        inputs = ["-stream_loop", "-1", "-i", str(media_path)]

    # Soft layered bottom gradient darkening band (skip top darken band on clean Scene 1 Shorts hero frame!)
    if is_short:
        top_box = "" if (is_first_scene and badge_png is None) else f",drawbox=x=0:y=0:w={width}:h=210:color=black@0.18:t=fill"
        base_chain += (
            top_box
            + f",drawbox=x=0:y={height-650}:w={width}:h=650:color=black@0.15:t=fill"
            + f",drawbox=x=0:y={height-540}:w={width}:h=540:color=black@0.22:t=fill"
            + f",drawbox=x=0:y={height-420}:w={width}:h=420:color=black@0.24:t=fill"
        )
    else:
        base_chain += (
            f",drawbox=x=0:y={height-265}:w={width}:h=265:color=black@0.15:t=fill"
            f",drawbox=x=0:y={height-195}:w={width}:h=195:color=black@0.23:t=fill"
            f",drawbox=x=0:y={height-125}:w={width}:h=125:color=black@0.26:t=fill"
        )

    fc_parts = [f"{base_chain}[vcur]"]
    cur_label = "[vcur]"
    in_idx = 1

    if badge_png and badge_png.exists():
        inputs.extend(["-i", str(badge_png)])
        bx = 44 if is_short else 56
        by = 155 if is_short else 42
        nxt = f"[v{in_idx}]"
        fc_parts.append(f"{cur_label}[{in_idx}:v]overlay={bx}:{by}:eof_action=repeat:shortest=0{nxt}")
        cur_label = nxt
        in_idx += 1

    if banner_png and banner_png.exists():
        inputs.extend(["-i", str(banner_png)])
        nxt = f"[v{in_idx}]"
        if banner_kind == "hook":
            show_end = min(max(2.2, duration - 0.25), 3.6 if is_short else 4.6)
            oy = "270" if is_short else "(H-h)/2-90"
            ox = "(W-w)/2"
            fc_parts.append(
                f"{cur_label}[{in_idx}:v]overlay={ox}:{oy}:eof_action=repeat:enable='between(t,0.0,{show_end:.2f})'{nxt}"
            )
        else:
            # Sleek chapter lower-third banner (Long videos)
            show_end = min(max(2.0, duration - 0.4), 4.2)
            fc_parts.append(
                f"{cur_label}[{in_idx}:v]overlay=56:130:eof_action=repeat:enable='between(t,0.20,{show_end:.2f})'{nxt}"
            )
        cur_label = nxt
        in_idx += 1

    # ZERO black fade-in on Scene 1 so Frame 0 hits at 100% instant full brightness in Shorts/Browse feeds!
    if is_first_scene:
        # Shorts loop trick: end on a 0.16s dip-to-black so the restart looks like a seamless scene cut!
        d_out = 0.16 if is_short else fade_d
        fc_parts.append(f"{cur_label}fade=t=out:st={max(0.05, duration - d_out):.2f}:d={d_out:.2f},format=yuv420p[vout]")
    else:
        fc_parts.append(
            f"{cur_label}fade=t=in:st=0:d={fade_d:.2f},fade=t=out:st={fade_out_st:.2f}:d={fade_d:.2f},format=yuv420p[vout]"
        )
    filter_complex = ";".join(fc_parts)

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-t", f"{duration:.3f}",
        "-r", str(fps),
        "-an",
        "-c:v", "libx264",
        "-preset", "slow",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        str(out_mp4),
    ]
    run_cmd(cmd)


def plan_shot_durations(scene_total_dur: float, is_short: bool, scene_idx: int) -> list[float]:
    """InfoBangala-style fast cutting: split long Shorts scenes into 2-4 quick shots (~2-3s each).
    The parts always sum EXACTLY to scene_total_dur, so voiceover timing & subtitles never drift."""
    if not is_short or scene_total_dur < 3.2:
        return [round(scene_total_dur, 3)]
    if scene_total_dur >= 8.4:
        weights = [0.30, 0.26, 0.24, 0.20]
    elif scene_total_dur >= 5.8:
        weights = [0.36, 0.34, 0.30]
    elif scene_total_dur >= 3.1:
        weights = [0.55, 0.45]
    else:
        return [round(scene_total_dur, 3)]
    if scene_idx == 1 and len(weights) >= 3:
        weights = [0.55, 0.45]
    parts = [round(scene_total_dur * w, 3) for w in weights]
    parts[-1] = round(scene_total_dur - sum(parts[:-1]), 3)
    if any(p_ < 1.0 for p_ in parts):
        return [round(scene_total_dur, 3)]
    return parts


def assemble_full_video(
    script: dict[str, Any],
    topic_data: dict[str, Any],
    out_video: Path,
    voice_choice: str,
    font_name: str,
    font_ttf: str | None,
    is_short: bool,
    tmp_dir: Path,
    thumb_out: Path | None = None,
    short_cover_out: Path | None = None,
) -> dict[str, Any]:
    """Full build pipeline for either a Long (16:9) or Short (9:16, up to ~2.5 min Deep Short) video."""
    width, height = (1080, 1920) if is_short else (1920, 1080)
    fps = 30 if is_short else 25
    gap_sec = 0.20 if is_short else 0.40

    active_scenes = [sc for sc in script["scenes"] if str(sc.get("narration_bn", "")).strip()]
    if not active_scenes:
        raise RuntimeError("No valid narration scenes found!")

    # Synthesize ALL scene voiceovers with ONE consistent, studio-clear Bangla voice
    narrations = [str(sc["narration_bn"]).strip() for sc in active_scenes]
    scene_audios, voice_engine_label = synthesize_all_scenes_consistent(
        narrations, voice_choice=voice_choice, is_short=is_short, tmp_dir=tmp_dir
    )

    # Hard YouTube Shorts 3-minute safety guard (<172s so YouTube ALWAYS classifies as a Short!)
    if is_short:
        est_total = sum(d for _, d, _ in scene_audios) + gap_sec * len(scene_audios)
        if est_total > 172.0:
            gap_sec = 0.12
            speech_sum = sum(d for _, d, _ in scene_audios)
            target_speech = max(60.0, 170.0 - gap_sec * len(scene_audios))
            tempo = min(1.24, max(1.01, speech_sum / target_speech))
            log(f"⏱️ Short duration guard: {est_total:.1f}s > 172s — applying gentle synced atempo={tempo:.3f} to stay <3min!")
            adjusted: list[tuple[Path, float, list[dict[str, Any]]]] = []
            for idx_a, (wav_p, d_sec, w_timings) in enumerate(scene_audios, start=1):
                sp_wav = tmp_dir / f"voice_{idx_a:02d}_fit.wav"
                run_cmd([
                    "ffmpeg", "-y", "-v", "error",
                    "-i", str(wav_p),
                    "-af", f"atempo={tempo:.4f}",
                    "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                    str(sp_wav),
                ])
                new_d = get_media_duration(sp_wav)
                new_wt = [
                    {**w, "start": w["start"] / tempo, "end": w["end"] / tempo}
                    for w in w_timings
                ]
                adjusted.append((sp_wav, new_d, new_wt))
            scene_audios = adjusted

    credits: list[str] = []
    used_urls: set[str] = set()
    real_pool = list(topic_data.get("real_images", []))
    ai_budget = {"remaining": (10 if len(active_scenes) >= 12 else 7) if is_short else 10}

    clip_paths: list[Path] = []
    audio_parts: list[Path] = []
    sub_chunks: list[dict[str, Any]] = []
    chapters: list[tuple[float, str]] = []
    last_chapter = ""
    cursor = 0.0
    first_image_for_thumb: Path | None = None
    hero_video_for_thumb: Path | None = None
    hook_card_for_loop: Path | None = None

    # Pre-generate reusable silence WAV gap (tiny breath between scenes)
    silence_wav = tmp_dir / "gap.wav"
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", f"{gap_sec:.3f}",
        "-c:a", "pcm_s16le",
        str(silence_wav),
    ])

    for i, (sc, (sc_wav, speech_dur, word_timings)) in enumerate(zip(active_scenes, scene_audios), start=1):
        narration = str(sc.get("narration_bn", "")).strip()
        log(f"🎬 [{'SHORT' if is_short else 'LONG'}] Scene {i}/{len(active_scenes)} ({speech_dur:.1f}s)...")

        ch_title = str(sc.get("chapter_bn", "")).strip()
        is_new_chapter = False
        if not is_short and ch_title and ch_title != last_chapter:
            chapters.append((cursor, ch_title))
            last_chapter = ch_title
            is_new_chapter = True

        scene_total_dur = speech_dur + gap_sec

        # 2. Bangla subtitle chunks (exact sync to cursor; shorter lines for Shorts)
        chunks = build_scene_subtitle_chunks(
            narration,
            scene_start=cursor,
            speech_duration=speech_dur,
            word_timings=word_timings,
            max_words=2 if is_short else 8,
            max_chars=16 if is_short else 52,
        )
        sub_chunks.extend(chunks)

        audio_parts.append(sc_wav)
        audio_parts.append(silence_wav)

        # 3. Fast-cut plan: long scenes -> 2-4 quick photographic shots (exact same total duration)
        shot_durs = plan_shot_durations(scene_total_dur, is_short=is_short, scene_idx=i)

        sc_for_media = sc
        if is_short and i == 1:
            sc_for_media = dict(sc)
            sc_for_media["media_type"] = "stock_video"
            if script.get("cover_ai_prompt"):
                sc_for_media["ai_prompt"] = str(script["cover_ai_prompt"]).strip()
        kind, mpath = fetch_scene_media(
            sc_for_media, i, real_pool, used_urls, tmp_dir, width, height, credits, ai_budget,
            topic_en=str(topic_data.get("topic_en", "")),
            broll_keywords=list(topic_data.get("broll_keywords", [])),
            category_bn=str(topic_data.get("category_bn", "")),
        )
        shot_media: list[tuple[str, Path]] = [(kind, mpath)]
        for k in range(1, len(shot_durs)):
            extra_sc = dict(sc)
            extra_sc["media_type"] = "stock_video"
            kind_k, path_k = fetch_scene_media(
                extra_sc, i * 10 + k, real_pool, used_urls, tmp_dir, width, height, credits, ai_budget,
                prefer_broll=True, topic_en=str(topic_data.get("topic_en", "")),
                broll_keywords=list(topic_data.get("broll_keywords", [])),
                category_bn=str(topic_data.get("category_bn", "")),
            )
            shot_media.append((kind_k, path_k))
        if first_image_for_thumb is None:
            for kind_img, path_img in shot_media:
                if kind_img == "image":
                    first_image_for_thumb = path_img
                    break
        if i == 1 and shot_media and shot_media[0][0] == "video":
            hero_video_for_thumb = shot_media[0][1]

        # 4. Sparse InfoBangala-style badges (Scene 1 100% CLEAN; sprinkle the rest, CTA on final scene)
        badge_png: Path | None = None
        badge_text = str(sc.get("badge_bn", "")).strip()
        if is_short:
            wants_badge = bool(badge_text) and (i % 4 == 0)   # sparse facts only; never an outro CTA
        else:
            wants_badge = True
            if i == len(active_scenes) and not badge_text:
                badge_text = "সাবস্ক্রাইব করুন"
        if wants_badge:
            badge_png = make_scene_badge_png(
                badge_text,
                tmp_dir / f"badge_{i:02d}.png",
                font_name, font_ttf, is_short=is_short,
            )

        banner_png: Path | None = None
        banner_kind = "hook"
        if i == 1:
            hook_txt = str(script.get("hook_overlay_bn") or script.get("thumb_line1_bn") or "").strip()
            if hook_txt:
                banner_png = make_hook_banner_png(
                    hook_txt, topic_data["category_bn"],
                    tmp_dir / "hook_card.png", font_name, font_ttf, is_short=is_short,
                )
                if is_short and banner_png and banner_png.exists():
                    hook_card_for_loop = banner_png
        elif is_new_chapter and len(chapters) >= 2:
            banner_kind = "chapter"
            banner_png = make_chapter_banner_png(
                len(chapters), ch_title,
                tmp_dir / f"chap_{len(chapters):02d}.png", font_name, font_ttf,
            )

        # 5. Render every fast-cut shot (cursor stays exact to the voiceover; total duration unchanged)
        cam_cycle = ["zoom_in", "diag_in_right", "pan_right", "zoom_out", "diag_in_left", "pan_left"]
        for k, ((kind_k, path_k), part_dur) in enumerate(zip(shot_media, shot_durs)):
            if part_dur < 0.8:
                continue
            cam = str(sc.get("camera") or "") if (k == 0 and sc.get("camera")) else cam_cycle[(i + k) % len(cam_cycle)]
            if is_short and i == 1 and k == 0:
                cam = "punch_in"   # 0.5s fast zoom punch = stops the scroll on frame one
            clip_mp4 = tmp_dir / f"clip_{i:02d}_{k}.mp4"
            try:
                render_scene_clip(
                    kind_k, path_k, part_dur, width, height, fps, cam,
                    badge_png if k == 0 else None, clip_mp4,
                    is_short=is_short, category_bn=topic_data["category_bn"],
                    banner_png=banner_png if k == 0 else None, banner_kind=banner_kind,
                    is_first_scene=(i == 1 and k == 0),
                )
            except Exception as exc_shot:
                raise RuntimeError(f"Moving shot {i}.{k} render failed; no still fallback") from exc_shot
            if clip_mp4.exists() and clip_mp4.stat().st_size > 5_000:
                clip_paths.append(clip_mp4)
            else:
                log(f"⚠️ Shot {i}.{k} produced no usable clip; skipping this shot.")
        log(f"✂️ Scene {i}: {len(shot_durs)} fast-cut shot(s) — {' + '.join(f'{d:.1f}s' for d in shot_durs)}")
        cursor += scene_total_dur

    if not clip_paths:
        raise RuntimeError("No scenes rendered!")

    total_duration = cursor
    log(f"🔊 Mastering studio vocal clarity EQ + auto-ducked ambient music ({total_duration:.1f}s total)...")

    # Concat audio
    alist = tmp_dir / "audio_list.txt"
    alist.write_text("".join(f"file '{p.resolve()}'\n" for p in audio_parts), encoding="utf-8")
    voice_full = tmp_dir / "voice_full.wav"
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(alist),
        "-c:a", "pcm_s16le",
        str(voice_full),
    ])

    # Background music
    music_wav = tmp_dir / "music.wav"
    prepare_background_music(total_duration, music_wav)

    # Studio clarity chain:
    #  - Cut muddy sub-rumble (<85Hz) & boxy low-mid (-3dB @ 260Hz)
    #  - Boost Bangla consonant intelligibility (+3.5dB @ 2.8kHz) & natural air (+1.8dB @ 5.5kHz)
    #  - Gentle broadcast compression + -14 LUFS loudness normalization
    #  - Sidechain-duck ambient music beneath every spoken syllable so voice pops on phone speakers!
    final_audio = tmp_dir / "final_audio.m4a"
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(voice_full),
        "-i", str(music_wav),
        "-filter_complex",
        "[0:a]highpass=f=80,equalizer=f=220:t=q:w=1.2:g=-2.5,"
        "equalizer=f=950:t=q:w=1.4:g=1.2,equalizer=f=2700:t=q:w=1.1:g=2.8,equalizer=f=5200:t=q:w=1.3:g=1.5,"
        "acompressor=threshold=-19dB:ratio=2.8:attack=10:release=160:makeup=2,"
        "loudnorm=I=-13.5:TP=-1.5:LRA=11,aresample=48000,asplit=2[v_mix][v_sc];"
        "[1:a]aresample=48000,lowpass=f=340,volume=0.30[m_pre];"
        "[m_pre][v_sc]sidechaincompress=threshold=0.02:ratio=5:attack=25:release=350[m_duck];"
        "[v_mix][m_duck]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]",
        "-map", "[aout]",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(final_audio),
    ])

    # Concat video clips cleanly
    vlist = tmp_dir / "video_list.txt"
    vlist.write_text("".join(f"file '{p.resolve()}'\n" for p in clip_paths), encoding="utf-8")
    video_raw = tmp_dir / "video_raw.mp4"
    run_cmd([
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(vlist),
        "-c", "copy",
        str(video_raw),
    ])

    # Write & burn crisp HarfBuzz-shaped Bangla .ass subtitles (+ thin progress bar for Shorts)
    ass_path = tmp_dir / "subtitles.ass"
    write_ass_subtitles(sub_chunks, ass_path, width, height, font_name, is_short=is_short)
    ass_escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")

    # Corner monogram watermark: hidden while the channel is still tiny (a brand stamp on a
    # 60-view video only steals attention from the hook). Set CHANNEL_TAG=BF to force it back on.
    wm_png = None
    if os.getenv("CHANNEL_TAG", "").strip().upper() in ("", "AUTO"):
        log("🏷️ Watermark off (channel < 1000 subs — focus 100% on the hook & retention).")
    else:
        wm_png = make_channel_watermark_png(
            get_channel_tag(), tmp_dir / "channel_wm.png", font_name, font_ttf, is_short=is_short
        )

    out_video.parent.mkdir(parents=True, exist_ok=True)
    try:
        free_mb = shutil.disk_usage(tmp_dir).free // (1024 * 1024)
        log(f"💾 Free disk before final export: {free_mb} MB")
    except Exception:
        pass
    log(f"🎞️ Burning Bangla subtitles & exporting final MP4: {out_video.name}...")
    if is_short:
        dur_safe = max(0.5, total_duration)
        if wm_png and wm_png.exists():
            fc = (
                f"[0:v]ass='{ass_escaped}'[sub];"
                f"[sub][2:v]overlay=W-w-54:H-h-72:eof_action=repeat[wmv];"
                f"color=c=0xFFD83B:s={width}x10:r={fps}:d={dur_safe:.3f}[bar];"
                f"[wmv][bar]overlay=x='-w+w*(t/{dur_safe:.3f})':y={height-10}:shortest=1,format=yuv420p[vout]"
            )
            wm_in = ["-i", str(wm_png)]
        else:
            fc = (
                f"[0:v]ass='{ass_escaped}'[sub];"
                f"color=c=0xFFD83B:s={width}x10:r={fps}:d={dur_safe:.3f}[bar];"
                f"[sub][bar]overlay=x='-w+w*(t/{dur_safe:.3f})':y={height-10}:shortest=1,format=yuv420p[vout]"
            )
            wm_in = []
        loop_fc = fc
        echo_in: list[str] = []
        if hook_card_for_loop and hook_card_for_loop.exists():
            # Loop echo: replay the opening hook card for the final 1.6s so the ending hands straight back to frame 0
            echo_in = ["-i", str(hook_card_for_loop)]
            # ffmpeg inputs so far: [0]=video_raw, [1]=final_audio, then wm (-i + path = 2 argv entries),
            # so the NEXT input index = 2 + number_of_extra_inputs
            echo_idx = 2 + (len(wm_in) // 2)
            echo_start = max(1.0, total_duration - 1.6)
            tail_from = ",format=yuv420p[vout]"
            if tail_from in fc:
                loop_fc = fc.replace(
                    tail_from,
                    f"[vecho];[vecho][{echo_idx}:v]overlay=(W-w)/2:270:eof_action=repeat:enable='between(t,{echo_start:.2f},{total_duration:.2f})'[vloop];[vloop]format=yuv420p[vout]",
                    1,
                )
            else:
                loop_fc = fc
                echo_in = []
        run_cmd([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(video_raw),
            "-i", str(final_audio),
            *wm_in,
            *echo_in,
            "-filter_complex", loop_fc,
            "-map", "[vout]", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "slow", "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-shortest",
            "-movflags", "+faststart",
            str(out_video),
        ])
    else:
        if wm_png and wm_png.exists():
            fc_l = (
                f"[0:v]ass='{ass_escaped}'[sub];"
                f"[sub][2:v]overlay=W-w-36:H-h-28:eof_action=repeat,format=yuv420p[vout]"
            )
            run_cmd([
                "ffmpeg", "-y", "-v", "error",
                "-i", str(video_raw),
                "-i", str(final_audio),
                "-i", str(wm_png),
                "-filter_complex", fc_l,
                "-map", "[vout]", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-shortest",
                "-movflags", "+faststart",
                str(out_video),
            ])
        else:
            run_cmd([
                "ffmpeg", "-y", "-v", "error",
                "-i", str(video_raw),
                "-i", str(final_audio),
                "-vf", f"ass='{ass_escaped}',format=yuv420p",
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-shortest",
                "-movflags", "+faststart",
                str(out_video),
            ])

    # Dedicated clean 9:16 photorealistic cover for Shorts (saved to output/shorts_ready/)
    cover_created: Path | None = None
    if short_cover_out is not None and is_short:
        # ---- COVER with quality gates: usable video frame -> usable still -> high-step FLUX hero -> gradient ----
        cover_base: Path | None = None
        if hero_video_for_thumb and hero_video_for_thumb.exists():
            frame_jpg = tmp_dir / "cover_frame.jpg"
            if extract_clean_frame(hero_video_for_thumb, frame_jpg, 1080, 1920):
                cover_base = frame_jpg
            else:
                log("🖼️ Hero clip frame rejected by quality gate -> trying next sources for the cover.")
        if cover_base is None:
            raise RuntimeError("No real first-scene video frame for Short cover")
        if cover_base is not None:
            cover_created = create_short_cover_jpg(
                cover_base, short_cover_out, font_name, font_ttf, tmp_dir,
                headline_bn=str(script.get("hook_overlay_bn") or script.get("thumb_line1_bn") or ""),
                category_bn=str(topic_data.get("category_bn", "")),
            )

    # Optional dedicated high-CTR thumbnail for Long video
    thumb_created: Path | None = None
    if thumb_out is not None and not is_short:
        t_bg = tmp_dir / "thumb_bg.jpg"
        if not (hero_video_for_thumb and hero_video_for_thumb.exists()
                and extract_clean_frame(hero_video_for_thumb, t_bg, 1280, 720)):
            raise RuntimeError("No real moving-footage frame for Long thumbnail")
        thumb_created = create_youtube_thumbnail(
            t_bg,
            badge_bn=str(script.get("thumb_badge_bn") or topic_data["category_bn"]),
            line1_bn=str(script.get("thumb_line1_bn") or topic_data["category_bn"]),
            line2_bn=str(script.get("thumb_line2_bn") or "অজানা সত্য!"),
            out_jpg=thumb_out,
            font_name=font_name,
            font_ttf=font_ttf,
            tmp_dir=tmp_dir,
        )

    size_mb = out_video.stat().st_size / (1024 * 1024)
    log(f"✅ Rendered {out_video.name} — {total_duration:.1f}s ({size_mb:.1f} MB)")
    return {
        "duration_sec": round(total_duration, 1),
        "size_mb": round(size_mb, 2),
        "chapters": chapters,
        "credits": credits,
        "thumbnail": str(thumb_created) if thumb_created else "",
        "short_cover": str(cover_created) if cover_created else "",
        "voice_engine": voice_engine_label,
    }


# ---------------------------------------------------------------------------
# Description Builders
# ---------------------------------------------------------------------------


def build_long_description(script: dict[str, Any], topic_data: dict[str, Any], meta: dict[str, Any]) -> str:
    """High-converting, search-indexed YouTube SEO description (no spammy keyword stuffing)."""
    parts: list[str] = []
    parts.append(str(script.get("title_bn", "")))
    opening = str(script.get("seo_opening_bn", "")).strip()
    body = str(script.get("description_bn", "")).strip()
    if opening:
        parts.append(opening)
    if body and body != opening:
        parts.append(f"\n{body}")

    takeaways = script.get("key_takeaways_bn", [])
    if isinstance(takeaways, list) and takeaways:
        bullets = ["\n🔎 এই ভিডিওতে যা যা জানবেন:"]
        for item in takeaways[:4]:
            bullets.append(f"• {str(item).strip()}")
        parts.append("\n".join(bullets))

    chapters = meta.get("chapters", [])
    if len(chapters) >= 2:
        ch_lines = ["\n📌 অধ্যায়সমূহ (Video Chapters):"]
        for idx, (sec, cname) in enumerate(chapters):
            ts = "00:00" if idx == 0 else format_timestamp_yt(sec)
            ch_lines.append(f"{ts} — {cname}")
        parts.append("\n".join(ch_lines))

    pinned = str(script.get("pinned_comment_bn", "")).strip()
    if pinned:
        parts.append(f"\n💬 আপনার মতামত জানান:\n{pinned}")

    search_sent = str(script.get("search_sentence_bn", "")).strip()
    if search_sent:
        parts.append(f"\n📖 আলোচ্য বিষয়: {search_sent}")

    parts.append(
        "\n📚 তথ্যসূত্র ও মিডিয়া ক্রেডিট:\n"
        f"- মূল রেফারেন্স: {topic_data.get('source_url', 'Wikipedia')}\n"
        + ("\n".join(f"- {c}" for c in meta.get("credits", [])[:8]) if meta.get("credits") else "- Public domain & royalty-free archival visuals")
    )
    parts.append(
        "\n📌 বাস্তব চলমান লাইসেন্সযুক্ত ফুটেজ; বাংলা ভয়েসে স্বয়ংক্রিয় সহায়তা ব্যবহৃত।"
    )
    parts.append("\n🔔 বাংলা ইঞ্জিনিয়ারিং কেন/কীভাবে ভিডিও পেতে সাবস্ক্রাইব করুন!")

    # Focused 4 hashtags only (YouTube highlights top 3 above title; 15+ hurts SEO!)
    hashtags = script.get("hashtags", ["#ইঞ্জিনিয়ারিং", "#কেনএমন", "#Engineering", "#HowItWorks"])
    clean_ht = [str(h).strip() for h in hashtags[:4] if str(h).strip().startswith("#")]
    if not clean_ht:
        clean_ht = ["#ইঞ্জিনিয়ারিং", "#কেনএমন", "#Engineering", "#HowItWorks"]
    parts.append("\n" + " ".join(clean_ht))
    return "\n".join(parts)


def build_short_description(script: dict[str, Any], topic_data: dict[str, Any], long_url: str = "") -> str:
    """Clean, high-ranking YouTube Shorts SEO description (echoes title + real tech mechanism + #shorts #shortsfeed)."""
    parts: list[str] = []
    title_bn = str(script.get("title_bn", "")).strip()
    parts.append(title_bn)
    opening = str(script.get("seo_opening_bn", "")).strip()
    body = str(script.get("description_bn", "")).strip()
    if opening:
        parts.append(opening)
    if body and body != opening:
        parts.append(f"\n{body}")
    if long_url:
        parts.append(f"\n🎬 পুরো বিস্তারিত ডকুমেন্টারি দেখুন এখানে:\n{long_url}")
    pinned = str(script.get("pinned_comment_bn", "")).strip()
    if pinned:
        parts.append(f"\n💬 {pinned}")
    search_sent = str(script.get("search_sentence_bn", "")).strip()
    if search_sent:
        parts.append(f"\n📖 {search_sent}")
    parts.append(f"\n📚 তথ্যসূত্র: {topic_data.get('source_url', 'Wikipedia')}")
    parts.append("📌 বাস্তব চলমান লাইসেন্সযুক্ত ফুটেজ; বাংলা ভয়েসে স্বয়ংক্রিয় সহায়তা ব্যবহৃত।")

    extra_ht = [
        str(h).strip()
        for h in script.get("hashtags", [])[:4]
        if str(h).strip().startswith("#") and str(h).lower() not in ("#shorts", "#shortsfeed")
    ]
    if not extra_ht:
        extra_ht = ["#Engineering", "#BanglaFacts", "#AmazingFacts"]
    parts.append("\n#shorts #shortsfeed " + " ".join(extra_ht[:3]))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Viral Growth Engine: pre-publish scoring, A/B promotion, comment loop, revival of old videos
# ---------------------------------------------------------------------------


def _bn_digits_to_ascii(t: str) -> str:
    return str(t or "").translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))


def score_short_virality(script: dict[str, Any], meta: dict[str, Any], topic_data: dict[str, Any]) -> tuple[int, str]:
    """Our own 0-100 pre-publish predictor of the numbers YouTube actually ranks on:
    viewed-vs-swiped-away (first 2s hook), completion (length + density), and replay (loop)."""
    sc = script.get("scenes") or []
    first = str(sc[0].get("narration_bn", "")) if sc else ""
    first_words = first.split()
    title = str(script.get("title_bn", ""))
    hook = str(script.get("hook_overlay_bn", ""))
    dur = float(meta.get("duration_sec") or 0)
    total_words = sum(len(str(s.get("narration_bn", "")).split()) for s in sc) or 1

    pts: dict[str, int] = {}

    # 1) First-2-seconds spoken hook (30)
    h = 0
    if 3 <= len(first_words[:8]) <= 9:
        h += 10
    if re.search(r"[০-৯0-9]", _bn_digits_to_ascii(first)):
        h += 12                       # a concrete number in the first breath = stops the thumb
    if any(w in first for w in ("কেন", "কীভাবে", "কিভাবে", "হলে", "কী হতো")):
        h += 8
    if any(first.startswith(bad) for bad in ("হ্যালো", "স্বাগতম", "আজ আমরা")):
        h -= 12                       # greetings are a swipe-away guarantee
    pts["hook"] = max(0, min(30, h))

    # 2) On-screen hook card: 2-4 words, has the real subject (20)
    hk = 0
    hw = hook.split()
    if 2 <= len(hw) <= 4:
        hk += 12
    if re.search(r"[০-৯0-9]", _bn_digits_to_ascii(hook)):
        hk += 8
    pts["hook_card"] = min(20, hk)

    # 3) Title CTR shape (20): sharp question + one emoji + tight length
    t = 0
    if 4 <= len(title.split()) <= 10:
        t += 8
    if "কেন" in title or "কীভাবে" in title or "কিভাবে" in title:
        t += 8
    if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", title):
        t += 4
    if "|" in title:
        t -= 6                        # pipe-stacked titles look spammy and CTR drops
    pts["title"] = max(0, min(20, t))

    # 4) Completion-friendly length + speaking density (15)
    c = 0
    if 25 <= dur <= 58:
        c += 10
    elif 58 < dur <= 95:
        c += 6
    wps = total_words / max(1.0, dur)
    if 1.9 <= wps <= 3.2:
        c += 5
    pts["length"] = c

    # 5) Loop + comment bait (15) — the two 'recommend wider' multipliers
    l = 0
    last = str(sc[-1].get("narration_bn", "")) if sc else ""
    if last and (any(w in last for w in ("কেন", "কীভাবে")) or first_words and first_words[0] in last):
        l += 8
    if str(script.get("first_comment_bn", "")).strip():
        l += 7
    pts["loop"] = l

    total = sum(pts.values())
    bd = "হুক {hook}/30, কার্ড {hook_card}/20, টাইটেল {title}/20, দৈর্ঘ্য {length}/15, লুপ+কমেন্ট {loop}/15".format(**pts)
    return int(max(0, min(100, total))), bd


def promote_to_scheduled_public(video_id: str, delay_min: int = 10, target_bdt_time: str = "") -> tuple[bool, str, str]:
    """Schedule only after confirmed PRIVATE upload; never fall back to immediate public."""
    try:
        from upload_scheduled import schedule_public
        token = get_youtube_access_token()
        actual_now = dt.datetime.now(dt.timezone.utc)
        effective_now = actual_now
        if target_bdt_time and re.fullmatch(r"\d{1,2}:\d{2}",target_bdt_time):
            hh,mm = map(int,target_bdt_time.split(':'))
            if hh>23 or mm>59:raise RuntimeError('Invalid target BDT time')
            target = actual_now.astimezone(BDT_TZ).replace(
                hour=hh,minute=mm,second=0,microsecond=0).astimezone(dt.timezone.utc)
            effective_now = max(actual_now,target-dt.timedelta(minutes=10))
        when = schedule_public(video_id, token, now=effective_now)
        bdt = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(
            dt.timezone(dt.timedelta(hours=6))).strftime("%Y-%m-%d %I:%M %p BDT")
        return True, bdt, f"PRIVATE upload completed; PUBLIC scheduled >=10m later: {bdt}"
    except Exception as exc:
        return False, "", f"Schedule failed; uploaded video remains PRIVATE ({type(exc).__name__})"


def retitle_video(video_id: str, new_title: str, new_description: str = "", keep_description: bool = True) -> bool:
    """Rename a video (used to mark the losing variant as [BACKUP] so it never confuses viewers)."""
    try:
        token = get_youtube_access_token()
        meta = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet", "id": video_id},
            headers={"Authorization": f"Bearer {token}"}, timeout=25,
        )
        if meta.status_code != 200:
            return False
        items = meta.json().get("items", [])
        if not items:
            return False
        sn = items[0]["snippet"]
        body = {
            "id": video_id,
            "snippet": {
                "title": sanitize_youtube_text(new_title, 98, single_line=True),
                "description": (sn.get("description", "") if keep_description else new_description)[:4900],
                "tags": sn.get("tags", [])[:40],
                "categoryId": sn.get("categoryId", "27"),
                "defaultLanguage": "bn",
                "defaultAudioLanguage": "bn",
            },
        }
        r = requests.put(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            json=body, timeout=40,
        )
        return r.status_code in (200, 201)
    except Exception as exc:
        log(f"⚠️ retitle skipped: {exc}")
        return False


def post_comment(video_id: str, text_bn: str) -> bool:
    """Drop our own top comment (the debate/bait question) — comments widen Shorts distribution."""
    try:
        token = get_youtube_access_token()
        r = requests.post(
            "https://www.googleapis.com/youtube/v3/commentThreads",
            params={"part": "snippet"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            json={"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text_bn[:900]}}}},
            timeout=40,
        )
        if r.status_code in (200, 201):
            log(f"💬 First comment posted on {video_id}")
            return True
        log(f"⚠️ Comment skipped ({r.status_code}): {r.text[:180]} (YouTube API project may need comment scope)")
    except Exception as exc:
        log(f"⚠️ Comment skipped: {exc}")
    return False


def pin_and_reply_loop(video_id: str, script: dict[str, Any], topic_data: dict[str, Any]) -> None:
    """Post the engagement question as the first comment (best-effort; harmless if scope missing)."""
    txt = str(script.get("first_comment_bn", "")).strip()
    if not txt:
        txt = comment_loop_for(str(topic_data.get("topic_en", "")) + str(script.get("title_bn", "")))
    post_comment(video_id, txt)


def revive_underperforming_videos(history: dict[str, Any], max_revive: int = 2) -> list[str]:
    """THE 0-VIEW CURE: old Shorts that died with ~0 views get a NEW title (better CTR) and a
    fresh scheduled public slot, so the algorithm gets a second, better-aimed chance to test them."""
    notes: list[str] = []
    snap = fetch_recent_video_stats(history, max_ids=30)
    if not snap:
        return notes
    revived = set(str(x) for x in history.get("revived_ids", []))
    now_d = dt.datetime.now(dt.timezone.utc)
    dead = [
        s for s in snap
        if s["type"] in ("short", "test_short")
        and s["privacy"] == "public"
        and s["views"] < 60
        and 0.5 <= s["age_days"] <= 12.0
        and s["video_id"] not in revived
    ]
    dead.sort(key=lambda s: s["views_per_day"])
    for s in dead[:max_revive]:
        vid = s["video_id"]
        old_title = s["title"]
        base = re.sub(r"\s*#shorts\S*", "", old_title, flags=re.I).strip()
        if "[BACKUP]" in base:
            continue
        new_title = base if base.endswith("?") else f"{base} 😱"
        if new_title == old_title:
            new_title = f"{base} — শেষ পর্যন্ত দেখো 😱"
        new_title = new_title.replace("#shorts", "").strip()
        if len(new_title) > 92:
            new_title = new_title[:91].rstrip() + "…"
        ok_t = retitle_video(vid, new_title + " #shorts")
        ok_p, sched_bdt, msg = promote_to_scheduled_public(vid, delay_min=5, target_bdt_time="")
        if ok_t or ok_p:
            revived.add(vid)
            notes.append(f"♻️ পুনরুদ্ধার: `{old_title[:48]}` ({s['views']} ভিউ) -> নতুন টাইটেল `{new_title[:48]}` | {msg}")
            log(f"♻️ Revived dead Short {vid}: '{old_title[:40]}' -> '{new_title[:40]}' | {msg}")
    history["revived_ids"] = sorted(revived)[-60:]
    return notes


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------


def choose_smart_voice(requested_voice: str, topic_data: dict[str, Any]) -> tuple[str, str]:
    """One signature narrator = the InfoBangala formula: deep, calm, confident male documentary tone.
    (--voice female / female_crisp / male_crisp remain available for manual overrides.)"""
    if requested_voice != "auto":
        return requested_voice, "ম্যানুয়ালি সিলেক্ট করা ভয়েস"
    return "male", "ইনফোবাঙালা স্টাইলের গভীর, শান্ত ও আত্মবিশ্বাসী পুরুষ ডকুমেন্টারি কণ্ঠ অটো-সিলেক্ট করা হয়েছে"


def main() -> int:
    parser = argparse.ArgumentParser(description="Bangla AI Documentary Automation Pipeline")
    parser.add_argument(
        "--mode",
        choices=["test_short", "short", "long", "full_bundle", "revive"],
        default="short",
        help="test_short (~22s quick test) | short (2 hook variants, best one published) | long (~7m) | full_bundle (1 long + 2 shorts) | revive (fix 0-view old Shorts)",
    )
    parser.add_argument(
        "--privacy",
        choices=["unlisted", "private", "public"],
        default=os.getenv("DEFAULT_PRIVACY", "unlisted").strip().lower() or "unlisted",
    )
    parser.add_argument(
        "--voice",
        choices=["auto", "male", "female", "male_crisp", "female_crisp"],
        default="auto",
        help="auto = AI picks male/female based on topic mood",
    )
    parser.add_argument("--custom-topic", default="", help="Disabled for automatic engineering niche")
    parser.add_argument(
        "--promo-if-long-today",
        action="store_true",
        help="For evening Short slot: if a Long video uploaded today, make a teaser Short linking directly to it!",
    )
    parser.add_argument(
        "--short-style",
        choices=["deep", "fast"],
        default="deep",
        help="deep = ~2.2-2.5 min high-watch-time explainer Short (recommended!), fast = ~45s classic Short",
    )
    parser.add_argument(
        "--publish-delay-min",
        type=int,
        default=10,
        help="Public scheduling is always at least 10 minutes after successful private upload",
    )
    parser.add_argument(
        "--target-bdt-time",
        default="",
        help="Optional exact Asia/Dhaka target HH:MM (e.g. 13:00, 19:00, 20:30); used if 5..45 min ahead, else +publish-delay-min",
    )
    parser.add_argument("--skip-upload", action="store_true", help="Render videos only without uploading to YouTube")
    parser.add_argument("--catchup-long", action="store_true", help="Only run if today's Long video is still missing (backup cron)")
    parser.add_argument("--catchup-short", action="store_true", help="Only run if today still has fewer than 2 Shorts uploaded (backup cron)")
    args = parser.parse_args()
    if args.custom_topic.strip():
        raise RuntimeError("Custom topic disabled: engineering WHY/HOW niche only")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SHORTS_DIR.mkdir(parents=True, exist_ok=True)

    global RUN_RNG
    RUN_RNG = random.Random(sha_seed(os.getenv("GITHUB_RUN_ID", "") or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H")))
    random.seed(sha_seed(os.getenv("GITHUB_RUN_ID", "") or "0") % (2 ** 31))

    font_name, font_ttf = detect_bangla_font()
    history = load_history()

    log(f"🚀 Starting Bangla AI Automation | mode={args.mode} | privacy={args.privacy} | voice={args.voice} | skip_upload={args.skip_upload}")

    # Fast 1-second YouTube OAuth pre-flight check (so misconfigured tokens fail immediately instead of wasting minutes!)
    if not args.skip_upload:
        log("🔑 Verifying YouTube OAuth token...")
        get_youtube_access_token()
        log("✅ YouTube OAuth token verified!")

    now_utc = dt.datetime.now(dt.timezone.utc)
    today_ymd = now_utc.strftime("%Y%m%d")
    date_tag = now_utc.strftime("%Y%m%d_%H%M")
    if args.privacy == "public" and not args.skip_upload and args.mode in ("short", "long"):
        uploaded = history.get("uploads", [])
        public_rows = [u for u in uploaded if u.get("privacy") == "public"
                       and u.get("is_winner", True)]
        if args.mode == "short" and any(u.get("type") == "short"
                and str(u.get("date_utc", "")).startswith(today_ymd) for u in public_rows):
            raise RuntimeError("আজ একটি Public Short ইতিমধ্যে চেষ্টা/আপলোড হয়েছে")
        if args.mode == "long":
            bdt_today = now_utc.astimezone(BDT_TZ).date()
            if bdt_today.weekday() not in (1,4,6):
                raise RuntimeError("Long শুধু মঙ্গল/শুক্র/রবিবার")
            week_start = bdt_today - dt.timedelta(days=bdt_today.weekday())
            count = 0
            for row in public_rows:
                if row.get("type") != "long":continue
                try:
                    day = dt.datetime.strptime(str(row.get("date_utc", ""))[:8], "%Y%m%d").date()
                    count += week_start <= day <= bdt_today
                except ValueError:continue
            if count >= 3:raise RuntimeError("সপ্তাহে ৩টি Public Long-এর সীমা পূর্ণ")

    # --- Revival-only run: re-title & re-schedule the dead 0-view Shorts (cheap, ~1 min) ---
    if args.mode == "revive":
        log("♻️ REVIVE MODE: hunting dead 0-view Shorts to give them a second chance...")
        notes = revive_underperforming_videos(history, max_revive=4)
        save_history(history)
        lines = [f"## ♻️ পুরোনো ভিডিও পুনরুদ্ধার ({(now_utc + dt.timedelta(hours=6)).strftime('%Y-%m-%d %I:%M %p BDT')})"]
        lines += [f"- {n}" for n in notes] if notes else ["- পুনরুদ্ধার করার মতো ভিডিও পাওয়া যায়নি (সব ঠিক আছে)।"]
        lines.append("")
        lines.append("### 📊 চ্যানেলের বর্তমান অবস্থা")
        snap = fetch_recent_video_stats(history, max_ids=30)
        for s in sorted(snap, key=lambda x: x["velocity"], reverse=True)[:10]:
            lines.append(f"- {s['views']} ভিউ ({s['views_per_day']}/দিন, লাইক {s['like_rate']}%) — {s['title'][:70]}")
        md = "\n".join(lines)
        gh = os.getenv("GITHUB_STEP_SUMMARY", "")
        if gh:
            try:
                with open(gh, "a", encoding="utf-8") as sf:
                    sf.write(md + "\n")
            except Exception:
                pass
        (OUTPUT_DIR / "RUN_SUMMARY.md").write_text(md, encoding="utf-8")
        print(md)
        return 0

    # Catch-up guard: backup crons must never create duplicate videos for the same day.
    if args.catchup_long or args.catchup_short:
        todays = [u for u in history.get("uploads", []) if str(u.get("date_utc", "")).startswith(today_ymd)]
        if args.catchup_long:
            done = any(u.get("type") == "long" for u in todays)
            need = not done
            reason = "আজকের Long ভিডিও ইতিমধ্যে আপলোড হয়ে গেছে"
        else:
            done = sum(1 for u in todays if u.get("type") in ("short", "test_short"))
            need = done < 2
            reason = f"আজ ইতিমধ্যে {done}টি Short আপলোড হয়েছে (২টিই সম্পন্ন হলে catch-up দরকার নেই)"
        if not need:
            log(f"✅ Catch-up skip: {reason}")
            return 0
        log(f"🛠️ Catch-up run needed ({'long' if args.catchup_long else 'short'}) — চলছে...")

    long_video_url = ""
    long_title_bn = ""
    is_promo_short = False
    forced_voice_from_long = ""

    # On Long-video days, the night Short auto-promotes today's Long video to boost watch hours!
    last_long = history.get("last_long") if isinstance(history.get("last_long"), dict) else None
    if (
        args.promo_if_long_today
        and args.mode == "short"
        and not args.custom_topic.strip()
        and last_long
        and last_long.get("date_ymd") == today_ymd
        and last_long.get("topic_en")
    ):
        is_promo_short = True
        long_video_url = str(last_long.get("youtube_url", "")).strip()
        long_title_bn = str(last_long.get("title_bn", "")).strip()
        forced_voice_from_long = str(last_long.get("voice", "")).strip()
        log(f"🔗 Promo Short mode: teasing today's Long video -> {last_long['topic_en']} ({long_video_url or 'local'})")
        topic_data = discover_topic_with_facts(history, custom_topic=str(last_long["topic_en"]))
        if last_long.get("category_bn"):
            topic_data["category_bn"] = last_long["category_bn"]
    else:
        # Step 1: Discover real, monetization-safe topic + facts + archival images
        topic_data = discover_topic_with_facts(history, custom_topic=args.custom_topic)

    global RUN_TOPIC_SELECTED
    RUN_TOPIC_SELECTED = str(topic_data.get("topic_en", ""))
    log(f"Attempt topic: {RUN_TOPIC_SELECTED}")

    if is_promo_short and args.voice == "auto" and forced_voice_from_long in ("male", "female", "male_crisp", "female_crisp"):
        voice_choice = forced_voice_from_long
        voice_reason_bn = "আজকের লং ভিডিওর সাথে সামঞ্জস্য রাখতে একই কণ্ঠ রাখা হয়েছে"
    else:
        voice_choice, voice_reason_bn = choose_smart_voice(args.voice, topic_data)
    log(f"🎙️ Selected Voice Profile: {voice_choice} — {voice_reason_bn}")

    slug = slugify(topic_data["topic_en"])
    bdt_time = (now_utc + dt.timedelta(hours=6)).strftime("%Y-%m-%d %I:%M %p BDT")

    summary_lines = [
        f"## 🎬 রান রিপোর্ট ({bdt_time})",
        f"- **টপিক:** {topic_data['topic_en']} (`{topic_data['category_bn']}`){' *(আজকের লং ভিডিওর টিজার শর্ট)*' if is_promo_short else ''}",
        f"- **মোড:** `{args.mode}` | **প্রাইভেসি:** `{args.privacy}`",
        f"- **ভয়েস নির্বাচন:** `{voice_choice}` — {voice_reason_bn}",
        f"- **তথ্যসূত্র:** {topic_data['source_url']}",
        "",
    ]

    # Step 2: Long YouTube Video (16:9)
    if args.mode in ("long", "full_bundle"):
        with tempfile.TemporaryDirectory(prefix="bauto_long_") as td:
            log("✍️ Writing Bangla Long documentary script...")
            long_script = write_long_script(topic_data)
            log("📈 Running live YouTube BD SEO & high-CTR title optimization (Long)...")
            long_script = enforce_title_voice_thumbnail_alignment(
                optimize_youtube_seo(long_script, topic_data, is_short=False), topic_data, False)
            long_title_bn = str(long_script.get("title_bn", topic_data["topic_en"]))
            if any(str(x.get('title_bn','')).strip()==long_title_bn for x in history.get('uploads',[])):
                raise RuntimeError('এই title আগে আপলোড হয়েছে; upload বন্ধ')
            long_mp4 = OUTPUT_DIR / f"{date_tag}_{slug}_LONG.mp4"
            long_thumb = OUTPUT_DIR / f"{date_tag}_{slug}_THUMB.jpg"

            meta = assemble_full_video(
                long_script, topic_data, long_mp4, voice_choice, font_name, font_ttf,
                is_short=False, tmp_dir=Path(td), thumb_out=long_thumb,
            )
            long_desc = build_long_description(long_script, topic_data, meta)
            (OUTPUT_DIR / f"{date_tag}_{slug}_LONG_meta.txt").write_text(
                f"TITLE:\n{long_title_bn}\n\nALT TITLES (A/B):\n"
                + "\n".join(long_script.get("alt_titles_bn", []))
                + f"\n\nHOOK CARD:\n{long_script.get('hook_overlay_bn', '')}"
                + f"\n\nPINNED COMMENT:\n{long_script.get('pinned_comment_bn', '')}"
                + f"\n\nDESCRIPTION:\n{long_desc}\n\nTAGS ({len(long_script.get('tags', []))}):\n{', '.join(long_script.get('tags', []))}\n",
                encoding="utf-8",
            )

            yt_id = ""
            yt_info: dict[str, str] = {}
            if not args.skip_upload:
                yt_id, yt_info = upload_video_to_youtube(
                    long_mp4, long_title_bn, long_desc,
                    tags=long_script.get("tags", []),
                    privacy_status=args.privacy,
                    thumbnail_path=long_thumb,
                    is_short=False,
                    publish_delay_min=args.publish_delay_min,
                    target_bdt_time=args.target_bdt_time,
                )
                long_video_url = f"https://youtu.be/{yt_id}"
                history["used_topics"].append(topic_data["topic_en"])
                history.setdefault("upload_receipts", []).append({"id": yt_id, "kind": "long", "date_utc": date_tag})
                save_history(history)
                if args.privacy == "public":
                    ok, bdt, msg = promote_to_scheduled_public(yt_id, delay_min=10, target_bdt_time='20:30')
                    if not ok:
                        save_history(history)
                        raise RuntimeError(msg)
                    yt_info["scheduled_bdt"] = bdt
                    log(msg)

            history["last_long"] = {
                "date_ymd": today_ymd,
                "topic_en": topic_data["topic_en"],
                "category_bn": topic_data["category_bn"],
                "title_bn": long_title_bn,
                "youtube_id": yt_id,
                "youtube_url": long_video_url,
                "voice": voice_choice,
            }
            history["uploads"].append({
                "date_utc": date_tag,
                "type": "long",
                "topic_en": topic_data["topic_en"],
                "title_bn": long_title_bn,
                "voice": voice_choice,
                "duration_sec": meta["duration_sec"],
                "privacy": args.privacy,
                "scheduled_bdt": yt_info.get("scheduled_bdt", ""),
                "youtube_id": yt_id,
            })
            alt_l = " / ".join(long_script.get("alt_titles_bn", []))
            tag_chars_l = sum(len(t) for t in long_script.get("tags", [])) + max(0, len(long_script.get("tags", [])) - 1)
            pub_note_l = (
                f"⏰ শিডিউল করা হয়েছে -> **{yt_info['scheduled_bdt']}** (অটো পাবলিক!)"
                if yt_info.get("scheduled_bdt")
                else f"`{yt_info.get('server_privacy', args.privacy)}`"
            )
            summary_lines.append(
                f"### 📺 YouTube Long Video\n- **SEO টাইটেল:** {long_title_bn}\n"
                + (f"- **বিকল্প টাইটেল (A/B):** {alt_l}\n" if alt_l else "")
                + f"- **পাবলিশ স্ট্যাটাস:** {pub_note_l} | কাস্টম থাম্বনেইল: `{yt_info.get('thumb_uploaded', '-')}`"
                + (f" | ⚠️ কারণ: `{yt_info['reason']}`" if yt_info.get("reason") else "") + "\n"
                + f"- **হুক ব্যানার:** {long_script.get('hook_overlay_bn', '-')}\n"
                + f"- **SEO ট্যাগ:** {len(long_script.get('tags', []))}টি ({tag_chars_l}/500 অক্ষর — বাংলা+বাংলিশ+ইংরেজি)\n"
                + f"- **ভয়েস:** `{meta.get('voice_engine', '')}`\n"
                + f"- **দৈর্ঘ্য:** {meta['duration_sec']}s ({meta['size_mb']} MB)\n"
                + f"- **লিংক:** {long_video_url or '(আপলোড স্কিপ করা হয়েছে — Artifact থেকে ডাউনলোড করো)'}\n"
                + (f"- **পিন্ড কমেন্ট (কপি করে পিন করো):** `{long_script.get('pinned_comment_bn')}`\n" if long_script.get("pinned_comment_bn") else "")
            )

    # Step 3: Short Video(s) (9:16)
    # VIRAL GROWTH ENGINE: every Short slot renders TWO genuinely different hook variants,
    # both upload as PRIVATE, the stronger one (measured by our own pre-publish virality
    # score) gets the scheduled PUBLIC slot, the other stays private as a ready backup.
    # => the channel's average stays high, which is exactly what makes YouTube widen the feed.
    short_variants = 2 if args.mode in ("full_bundle", "short") else (1 if args.mode == "test_short" else 0)
    built_shorts: list[dict[str, Any]] = []
    for v_idx in range(1, short_variants + 1):
        with tempfile.TemporaryDirectory(prefix=f"bauto_short_{v_idx}_") as td:
            log(f"✍️ Writing Bangla Short script (#{v_idx}, style={args.short_style})...")
            short_script = write_short_script(
                topic_data,
                long_video_url=long_video_url,
                long_title_bn=long_title_bn,
                is_test=(args.mode == "test_short"),
                variant_index=v_idx,
                short_style=args.short_style,
            )
            log(f"📈 Running live YouTube BD SEO & high-CTR title optimization (Short #{v_idx})...")
            short_script = enforce_title_voice_thumbnail_alignment(
                optimize_youtube_seo(short_script, topic_data, is_short=True, long_url=long_video_url),
                topic_data, True)
            stitle = str(short_script.get("title_bn", topic_data["topic_en"]))
            if any(str(x.get('title_bn','')).strip()==stitle for x in history.get('uploads',[])) or any(x['title']==stitle for x in built_shorts):
                raise RuntimeError('একই title আগে/দ্বিতীয় variant-এ ব্যবহৃত; upload বন্ধ')
            suffix = f"SHORT_{v_idx}" if short_variants > 1 else "SHORT"
            short_mp4 = SHORTS_DIR / f"{date_tag}_{slug}_{suffix}_SHORT.mp4"
            short_cover = SHORTS_DIR / f"{date_tag}_{slug}_{suffix}_COVER.jpg"

            meta = assemble_full_video(
                short_script, topic_data, short_mp4, voice_choice, font_name, font_ttf,
                is_short=True, tmp_dir=Path(td), thumb_out=None, short_cover_out=short_cover,
            )
            short_desc = build_short_description(short_script, topic_data, long_url=long_video_url)

            short_caption = str(short_script.get("short_caption_bn") or stitle)
            if long_video_url:
                short_caption += "\n\n🎬 পুরো ভিডিও আমাদের YouTube চ্যানেলে (বায়োতে লিংক)!"
            # YouTube-only caption

            vscore, vbreakdown = score_short_virality(short_script, meta, topic_data)
            log(f"🧮 Pre-publish virality score (variant #{v_idx}): {vscore}/100 — {vbreakdown}")

            built_shorts.append({
                "v_idx": v_idx,
                "script": short_script,
                "meta": meta,
                "title": stitle,
                "desc": short_desc,
                "mp4": short_mp4,
                "cover": short_cover,
                "caption": short_caption,
                "score": vscore,
                "breakdown": vbreakdown,
            })

    # ---- Pick the strongest variant FIRST, then upload in that order ----
    built_shorts.sort(key=lambda b: b["score"], reverse=True)
    winner_id = ""
    winner_script = None
    for rank_i, item in enumerate(built_shorts, start=1):
        short_script = item["script"]
        meta = item["meta"]
        stitle = item["title"]
        short_mp4 = item["mp4"]
        short_cover = item["cover"]
        short_caption = item["caption"]
        v_idx = item["v_idx"]
        is_winner = (rank_i == 1)
        yt_id = ""
        yt_url = ""
        yt_info_s: dict[str, str] = {}
        visibility_note = ""
        if not args.skip_upload:
            # Both go up PRIVATE first; only the winner is promoted to the scheduled public slot.
            up_privacy = "private"
            yt_id, yt_info_s = upload_video_to_youtube(
                short_mp4, stitle, item["desc"],
                tags=short_script.get("tags", []),
                privacy_status=up_privacy,
                thumbnail_path=(short_cover if short_cover.exists() else None),
                is_short=True,
                publish_delay_min=(0 if up_privacy == "private" and args.privacy == "public" else args.publish_delay_min),
                target_bdt_time=(args.target_bdt_time if is_winner else ""),
            )
            if yt_id:
                history["used_topics"].append(topic_data["topic_en"])
                history.setdefault("upload_receipts", []).append({"id": yt_id, "kind": "short", "date_utc": date_tag})
                save_history(history)
                yt_url = f"https://youtube.com/shorts/{yt_id}"
                if is_winner:
                    winner_id = yt_id
                    winner_script = short_script
                    visibility_note = "Winner uploaded PRIVATE; scheduling after both private variants"
                else:
                    visibility_note = "Backup uploaded PRIVATE; remains unpublished"

        # YouTube-only delivery

        history["uploads"].append({
            "date_utc": date_tag,
            "type": args.mode if args.mode == "test_short" else "short",
            "topic_en": topic_data["topic_en"],
            "category_bn": topic_data.get("category_bn", ""),
            "title_bn": stitle,
            "hook_overlay_bn": str(short_script.get("hook_overlay_bn", "")),
            "hook_first_line_bn": str((short_script.get("scenes") or [{}])[0].get("narration_bn", ""))[:90],
            "virality_score": item["score"],
            "variant_idx": v_idx,
            "is_winner": is_winner,
            "live_demand": topic_data.get("live_demand", 0),
            "duration_sec": meta["duration_sec"],
            "privacy": args.privacy if is_winner else "private",
            "scheduled_bdt": yt_info_s.get("scheduled_bdt", ""),
            "youtube_id": yt_id,
        })
        tag_chars_s = sum(len(t) for t in short_script.get("tags", [])) + max(0, len(short_script.get("tags", [])) - 1)
        pub_note_s = (
            f"⏰ শিডিউল করা হয়েছে -> **{yt_info_s['scheduled_bdt']}** (অটো পাবলিক!)"
            if yt_info_s.get("scheduled_bdt")
            else f"`{yt_info_s.get('server_privacy', args.privacy)}`"
        )
        summary_lines.append(
            f"### 📱 YouTube Short #{v_idx}{'  🏆' if is_winner else '  🥈'}\n- **SEO টাইটেল:** {stitle}\n"
            + f"- **ভাইরালিটি স্কোর:** `{item['score']}/100` — {item['breakdown']}\n"
            + (f"- **সিদ্ধান্ত:** {visibility_note}\n" if visibility_note else "")
            + f"- **পাবলিশ স্ট্যাটাস:** {pub_note_s} | 9:16 কভার আপলোড: `{yt_info_s.get('thumb_uploaded', '-')}`"
            + (f" | ⚠️ কারণ: `{yt_info_s['reason']}`" if yt_info_s.get("reason") else "") + "\n"
            + f"- **হুক ব্যানার:** {short_script.get('hook_overlay_bn', '-')}\n"
            + f"- **প্রথম বাক্য (০–৩ সেকেন্ড):** {str((short_script.get('scenes') or [{}])[0].get('narration_bn', '-'))[:120]}\n"
            + f"- **প্রথম কমেন্ট (পিন করা হয়েছে):** {short_script.get('first_comment_bn', '-')}\n"
            + f"- **লাইভ সার্চ ফ্রেজ:** {', '.join((topic_data.get('live_phrases') or [])[:5]) or '-'}\n"
            + f"- **SEO ট্যাগ:** {len(short_script.get('tags', []))}টি ({tag_chars_s}/500 অক্ষর — বাংলা+বাংলিশ+ইংরেজি)\n"
            + f"- **ভয়েস:** `{meta.get('voice_engine', '')}`\n"
            + f"- **স্টাইল:** `{args.short_style}` | **ব্র্যান্ড ট্যাগ:** `{get_channel_tag() or 'off'}`\n"
            + f"- **দৈর্ঘ্য:** {meta['duration_sec']}s ({meta['size_mb']} MB)\n"
            + f"- **YouTube Shorts:** {yt_url or '(আপলোড স্কিপ করা হয়েছে)'}\n"
            + (f"- **বিকল্প টাইটেল (A/B):** {' / '.join(short_script.get('alt_titles_bn', []))}\n" if short_script.get("alt_titles_bn") else "")
            + f"- **শর্ট ফাইল:** `{short_mp4.name}`" + (f" + কভার `{short_cover.name}`" if meta.get("short_cover") else "") + " (নিচের **Artifacts** থেকে ডাউনলোড করো)\n"
        )

    if args.privacy == "public" and built_shorts and not args.skip_upload:
        if not winner_id:
            raise RuntimeError("Short winner upload ID missing; no public schedule")
        ok_prom, sched_bdt, msg = promote_to_scheduled_public(winner_id, delay_min=10, target_bdt_time='19:00')
        if not ok_prom:
            raise RuntimeError(msg)
        for row in history["uploads"]:
            if row.get("youtube_id") == winner_id:
                row["scheduled_bdt"] = sched_bdt
        save_history(history)
        summary_lines.append(f"🏆 Winner {winner_id}: {msg}")
        log(msg)
        if winner_script is not None:
            pin_and_reply_loop(winner_id, winner_script, topic_data)

    # Auto-revive up to 2 dead 0-view Shorts on every run (keeps the average healthy & adds free views)
    if not args.skip_upload and args.mode != "test_short" and not (args.catchup_long or args.catchup_short):
        try:
            revive_notes = revive_underperforming_videos(history, max_revive=2)
            if revive_notes:
                summary_lines.append("### ♻️ পুরোনো ভিডিও পুনরুদ্ধার")
                summary_lines.extend(f"- {n}" for n in revive_notes)
        except Exception as exc:
            log(f"⚠️ Auto-revive skipped: {exc}")

    # Channel health: what to expect + monetization gap, in plain Bangla, every single run
    try:
        snap_now = fetch_recent_video_stats(history, max_ids=30)
        hist_stats = history.get("channel_stats", [])
        if snap_now:
            tot_views = sum(s["views"] for s in snap_now)
            vpd = sum(s["views_per_day"] for s in snap_now)
            best = max(snap_now, key=lambda x: x["velocity"])
            worst = min(snap_now, key=lambda x: x["views"])
            summary_lines.append(
                "### 📊 চ্যানেল হেলথ ও মনিটাইজেশন ট্র্যাকার\n"
                + f"- সাম্প্রতিক {len(snap_now)} ভিডিওতে মোট **{tot_views} ভিউ**, এখন দিনে গড়ে **~{vpd:.0f} ভিউ**\n"
                + f"- সবচেয়ে এগিয়ে: `{best['title'][:56]}` — {best['views']} ভিউ ({best['views_per_day']}/দিন, লাইক-রেট {best['like_rate']}%)\n"
                + f"- সবচেয়ে পিছিয়ে: `{worst['title'][:56]}` — {worst['views']} ভিউ\n"
                + f"- জয়ী ক্যাটাগরি (অটো-লক): **{', '.join(history.get('winning_categories') or ['এখনো যথেষ্ট ডেটা নেই'] )}**\n"
                + "- 🎯 মনিটাইজেশন লক্ষ্য: **১,০০০ সাবস্ক্রাইবার + (৪,০০০ ঘণ্টা পাবলিক ওয়াচ-আওয়ার অথবা ৯০ দিনে ১০ মিলিয়ন শর্টস ভিউ)**\n"
                + f"- ⏳ এই গতিতে (দিনে {vpd:.0f} ভিউ) ৯০ দিনে শর্টস ভিউ ~**{int(vpd * 90):,}** — লক্ষ্য ১০,০০০,০০০\n"
            )
    except Exception as exc:
        log(f"⚠️ Health block skipped: {exc}")

    # Mark topic as used (except during quick test_short so you can still make a full video on it later!)
    if args.mode != "test_short":
        if topic_data["topic_en"] not in history["used_topics"]:
            history["used_topics"].append(topic_data["topic_en"])
    save_history(history)

    # Write GitHub Actions Job Summary (looks great right on mobile Chrome!)
    summary_md = "\n".join(summary_lines)
    gh_summary = os.getenv("GITHUB_STEP_SUMMARY", "")
    if gh_summary:
        try:
            with open(gh_summary, "a", encoding="utf-8") as sf:
                sf.write(summary_md + "\n")
        except Exception:
            pass
    (OUTPUT_DIR / "RUN_SUMMARY.md").write_text(summary_md, encoding="utf-8")
    log("🎉 Pipeline completed successfully!")
    return 0


RUN_TOPIC_SELECTED = ""


def run_with_topic_fallback(max_topics: int = 4) -> int:
    global RUN_TOPIC_SELECTED
    excluded: list[str] = []
    for attempt in range(1,max_topics+1):
        RUN_TOPIC_SELECTED = ""
        previous_ids={str(x.get("id","")) for x in load_history().get("upload_receipts",[])}
        os.environ["RETRY_EXCLUDED_TOPICS"] = json.dumps(excluded)
        try:
            log(f"Engineering topic attempt {attempt}/{max_topics}")
            return main()
        except RuntimeError as exc:
            current_ids={str(x.get("id","")) for x in load_history().get("upload_receipts",[])}
            reason=str(exc)
            preupload_media_error=any(token in reason for token in (
                "relevant real moving footage unavailable", "No real first-scene video frame",
                "No real moving-footage frame", "প্রথম ৩০ সেকেন্ডের ভয়েসে মূল বিষয়",
                "এই বিষয়ের নির্ভরযোগ্য বাংলা মূল কীওয়ার্ড নেই",
                "Moving shot", "moving footage unreadable"))
            if not preupload_media_error or current_ids!=previous_ids or not RUN_TOPIC_SELECTED:
                raise
            excluded.append(RUN_TOPIC_SELECTED)
            log(f"Footage/voice mismatch for {RUN_TOPIC_SELECTED}; switching engineering topic. New narration and voice will be generated.")
    raise RuntimeError(f"{max_topics}টি engineering বিষয়ে মানসম্মত ফুটেজ মেলেনি; ভুল ভিডিও আপলোড নয়")


if __name__ == "__main__":
    sys.exit(run_with_topic_fallback())
