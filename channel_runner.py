#!/usr/bin/env python3
"""Fail-closed Bengali engineering YouTube publisher. Manual pilot required before cron.
Modes: short, long. Uses real Pixabay FILM clips and Gemini Bangla TTS.
No AI stills, no fabricated media, no repeat topic/title. Upload private then
schedule public +10 min after completed upload; future scheduling may be blocked
by unverified YouTube API projects. A failed quality gate produces NO upload.
"""
import datetime as dt
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image,ImageDraw,ImageFont
import content_engine_v4 as content
import gemini_tts_probe as tts
import stock_video as stock
import upload_scheduled as youtube

ROOT=Path(__file__).resolve().parent
WORK=ROOT/'channel_work'
HISTORY=ROOT/'channel_history.json'
FF=imageio_ffmpeg.get_ffmpeg_exe()
BDT=dt.timezone(dt.timedelta(hours=6))
# Expand the evergreen pool so daily runs do not exhaust topics after 15 uploads.
EXTRA_TOPICS=[
 'লিফটের কাউন্টারওয়েট কেন লাগে','এস্কেলেটরের সিঁড়ি কীভাবে সমতল হয়',
 'ভূমিকম্পে সেতু কীভাবে নমনীয় থাকে','ঝুলন্ত সেতুর তারে টান কীভাবে ভাগ হয়',
 'রেলচাকার কিনারায় ফ্ল্যাঞ্জ কেন থাকে','ট্রেনের চাকা বাঁক পেরোয় কীভাবে',
 'রেলের সিগন্যাল কীভাবে সংঘর্ষ ঠেকায়','মেট্রোর তৃতীয় রেল কেন থাকে',
 'বিমানের ফ্ল্যাপ কেন নিচে নামে','বিমান অবতরণের সময় চাকা কখন নামে',
 'বিমানের ইঞ্জিন পাখি ঢুকলে কীভাবে পরীক্ষা হয়','রানওয়েতে আলাদা আলো কেন থাকে',
 'জাহাজের ব্যালাস্ট পানি কেন লাগে','জাহাজের প্রপেলার কীভাবে ঠেলা দেয়',
 'নদীর জাহাজ ও সাগরের জাহাজের তলা আলাদা কেন','সাবমেরিনে চাপ কীভাবে সামলানো হয়',
 'সাবমেরিন কীভাবে আবার ভেসে ওঠে','বন্দর ক্রেন কীভাবে ভারসাম্য রাখে',
 'টানেলের ভেতর পানি ঢোকা কীভাবে ঠেকায়','টানেল বোরিং মেশিন সামনে বাড়ে কীভাবে',
 'ভূগর্ভস্থ মেট্রোতে বাতাস কীভাবে চলে','বাঁধের নিচের অংশ চওড়া কেন',
 'জলবিদ্যুৎ কেন্দ্রের টারবাইন কীভাবে ঘোরে','বিদ্যুৎ লাইনে ইনসুলেটর কেন থাকে',
 'ট্রান্সফরমার অতিরিক্ত গরম হলে কী হয়','সার্কিট ব্রেকার কীভাবে বিদ্যুৎ থামায়',
 'মোবাইল টাওয়ারে অ্যান্টেনা উঁচুতে কেন','ফাইবার অপটিক কেবল আলো দিয়ে তথ্য পাঠায় কীভাবে',
 'রকেটের নোজকোন কেন এমন আকৃতির','রকেট উৎক্ষেপণে পানি ছিটানো হয় কেন',
 'স্পেসস্যুটে চাপ কীভাবে বজায় থাকে','স্যাটেলাইট পৃথিবীকে প্রদক্ষিণ করে কীভাবে',
 'বিমানবন্দরে ট্যাক্সিওয়ের আলো আলাদা কেন','সেতুর পিলারের নিচে পাইল কেন লাগে',
 'জাহাজের রাডার দিয়ে দিক কীভাবে বদলায়','ব্রিজে বিয়ারিং কেন বসানো হয়',
 'বৃষ্টিতে রেললাইনে গ্রিপ কীভাবে বজায় থাকে','বিমানের ব্ল্যাক বক্স কীভাবে রক্ষা পায়',
]
content.TOPICS.extend(x for x in EXTRA_TOPICS if x not in content.TOPICS)


def run(cmd,timeout=240):
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout)
    if p.returncode:raise RuntimeError('FFmpeg failed: '+p.stderr[-500:])
    return p


def duration(path):
    p=run([FF,'-hide_banner','-i',str(path),'-f','null','-'],timeout=180)
    m=re.findall(r'time=(\d+):(\d+):(\d+(?:\.\d+)?)',p.stderr)
    if not m:raise RuntimeError('Audio/video duration unknown')
    h,mi,s=m[-1];return int(h)*3600+int(mi)*60+float(s)


def history():
    if not HISTORY.exists():return {'used_topics':[],'titles':[],'descriptions':[],'used_stock_ids':[],'uploads':[]}
    return json.loads(HISTORY.read_text('utf-8'))
