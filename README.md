# কেন এমন? — Bengali Engineering WHY/HOW YouTube Automation

> A $0-budget, mobile-managed YouTube automation engine that clones the **@thinkjail**
> production style: cinematic 3D-look AI visuals, deep male documentary voice, the
> 9-step "paradox hook" script arc, and premium cinematic poster thumbnails — all in
> **Bangla (bn-BD)**.

> ⚠️ **Honesty note:** No one can guarantee views or monetization. YouTube Partner
> Program (YPP) requires **1,000 subscribers + (4,000 watch-hours / 12 months OR
> 10M Shorts views / 90 days)**. New channels are first tested on a small 200–500
> viewer pool; views can arrive 3–7 days late. Consistency + data-driven tuning is
> the only reliable path — *Think Jail* also went through this phase.

---

## 1. What it does

| Pipeline stage | What happens |
| --- | --- |
| 1. Load | Reads `history.json` (used topics, uploads, demand cache, revived IDs) |
| 2. Seed RNG | Deterministic `RUN_RNG(GITHUB_RUN_ID)` — stable re-runs |
| 3. Stats | Channel health + winning category |
| 4. Demand | 12-root live-demand engine (`suggest` hl=bn&gl=BD) + competition probe |
| 5. Topic | Demand-backed, non-repeating (`used_topics` guard) |
| 6. Script ×2 | Two **different** paradox-hook variants, 2:30–3:00 each |
| 7. TTS | One deep male BN voice; numbers expanded ("5,000" → "৫ হাজার") |
| 8. Captions | Minimal cinematic ASS (align 2, size ~72) |
| 9. Media | **FLUX-first** cinematic AI → money-moment real clip → Wikimedia → Pixabay |
| 10. Render | Slow zoom/pan 4–7s/beat + cinematic grade + hook card |
| 11. Assemble | Master audio (−13.5 LUFS, bgm 25%, loop-echo) + ASS burn |
| 12. Thumb | FLUX cinematic poster + yellow headline + red ribbon |
| 13. Upload | 2 private shorts → best promoted to **1 public** (7:00 PM BDT) |
| 14. Growth | First comment + pin + auto-revive (≤60 views) |
| 15. Summary | Bengali health + monetization tracker + history writeback |

---

## 2. Cadence (hard limits)

| Type | Limit | Publish slot (BDT) |
| --- | --- | --- |
| Shorts | **max 1 public / day** (2 private variants → best) | 19:00 (default) |
| Long | **max 3 / week** (Sun/Tue/Fri) | 20:30 (default) |
| Revive | videos < 60 views | 09:17 |

Workflow cron (UTC, BDT = UTC+6):
```
31 12 * * *         short
55 13 * * 0,2,5     long
30 15 * * *         catchup-short
30 16 * * 0,2,5     catchup-long
17 3  * * *         revive
```

---

## 3. Files

```
keno-emon-automation/   (Private)
├── automation.py
├── requirements.txt
├── .github/workflows/auto_video.yml
├── README.md
└── history.json        # git writeback (runtime)
```

---

## 4. Setup (mobile, tap-by-tap)

See the **Bengali tap-by-tap guide** below and `COPY_TO_GITHUB.html` (download all
4 files, then push to your Private repo from mobile).

### Secrets (8)
`GEMINI_API_KEY`, `GROQ_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
`PIXABAY_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`

### Variables
`DEFAULT_PRIVACY` (public), `PUBLISH_DELAY_MIN` (5), `TARGET_SHORT_BDT` (19:00),
`TARGET_LONG_BDT` (20:30), `CAPTION_STYLE` (minimal), `CHANNEL_TAG` (AUTO → watermark off if sub<1000)

### First run
`Run workflow` → `mode: test_short` → check logs + `run_debug-<run>` artifact. Keep
`DEFAULT_PRIVACY=private` until the channel is ready.

---

## 5. Bengali mobile setup guide (ট্যাপ-বাই-ট্যাপ)

**ধাপ ১ — চ্যানেল খোলা:**
ইউটিউব অ্যাপ → প্রোফাইল → *Your channel* → *Create channel* → নাম দিন **"কেন এমন?"**
(Brand চ্যানেল সুপারিশকৃত) → Create। _চ্যানেল আগে বানান, তারপর টোকেন।_

**ধাপ ২ — GitHub রিপো:**
মোবাইল ব্রাউজারে `github.com` → `+` → *New repository* → নাম `keno-emon-automation`
→ **Private** → Create।

**ধাপ ৩ — ৪টা ফাইল ডাউনলোড:**
`COPY_TO_GITHUB.html` ওপেন করুন → প্রতিটি কার্ডের **Download** বাটনে ট্যাপ → ফাইলগুলো
সেভ করুন। পুরনো ডাউনলোড-কপি মুছে দিন (নয়তো "Invalid file" এরর আসে)।

**ধাপ ৪ — রিপো-তে আপলোড:**
GitHub মোবাইল → রিপো ওপেন → Add file → Upload → এই পাথে রাখুন:
```
automation.py
requirements.txt
.github/workflows/auto_video.yml
README.md
```

**ধাপ ৫ — Secrets (৮টা):**
Repo → Settings → Secrets and variables → Actions → *New repository secret* →
একে একে ৮টা সেক্রেট বসান (নাম ঠিক ওপরের মতো)।

**ধাপ ৬ — Variables:**
একই জায়গায় *Variables* ট্যাব → `TARGET_SHORT_BDT=19:00`, `TARGET_LONG_BDT=20:30`,
`CAPTION_STYLE=minimal`, `CHANNEL_TAG=AUTO`, `CHANNEL_NAME=কেন এমন?` যোগ করুন।

**ধাপ ৭ — OAuth শর্টকাট:**
আগের পাবলিশড OAuth অ্যাপ রিইউজ করুন → Google OAuth Playground-এ নতুন টোকেন →
Authorize-এর সময় **এই নতুন চ্যানেলটি** সিলেক্ট করুন (scope: `youtube.upload` +
`youtube.readonly`) → পাওয়া refresh token নতুন রিপোর `YOUTUBE_REFRESH_TOKEN`-এ বসান।

**ধাপ ৮ — প্রথম রান:**
Repo → Actions → *Auto Video* → *Run workflow* → `mode: test_short` → লগ + আর্টিফ্যাক্ট
চেক করুন। চ্যানেল রেডি না হওয়া পর্যন্ত `DEFAULT_PRIVACY=private` রাখুন ভালো।

---

## 6. Acceptance checklist

- [x] Offline mock tests pass (`MOCK=1 python test_automation.py`)
- [x] Short = 1 public/day (2 variants → best); Long ≤ 3/week
- [x] Short length 2:30–3:00, 9-step arc
- [x] FLUX cinematic hero beats (4–7s slow move) + 1–2 real clips, no fast-cut
- [x] Thumbnail = cinematic poster (yellow headline + red ribbon)
- [x] YouTube-only output
- [x] Publish slots: short 7 PM, long 8:30 PM (overridable)
- [x] Demand engine + 2-variant + comment-loop + auto-revive + health tracker
- [x] Bengali mobile setup guide (tap-by-tap)
- [x] No guarantee language

## 7. Run locally (offline mock)

```bash
pip install -r requirements.txt
MOCK=1 python automation.py test_short
```

## বাস্তব সীমাবদ্ধতা (গুরুত্বপূর্ণ)
বর্তমান কোডটি একটি অফলাইন-পরীক্ষিত প্রোটোটাইপ, প্রস্তুত production uploader নয়। বাস্তব YouTube resumable upload, দুইটি স্বতন্ত্র রেন্ডার, OAuth-ভিত্তিক মন্তব্য/pin, FLUX image response integration এবং প্রকৃত ভিডিও/অডিও রেন্ডার সম্পূর্ণ করা বাকি। কেবল test_short mock যাচাই করুন; production cron চালু করবেন না। কোনো API key/টোকেন বসিয়ে অন্ধভাবে live run করবেন না।
