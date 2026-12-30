#!/usr/bin/env python3
"""Render a genuine moving-stock-footage Bengali SHORT for private review.
Never uploads. Requires PIXABAY_API_KEY and edge-tts; public workflow must stay OFF.
"""
import asyncio
import json
import math
import os
import re
import subprocess
from pathlib import Path

import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
import stock_video

ROOT=Path(__file__).resolve().parent
WORK=ROOT/'real_motion_work'
WORK.mkdir(exist_ok=True)
FF=imageio_ffmpeg.get_ffmpeg_exe()
QUERIES=['cargo ship ocean','cargo ship harbor','ocean waves ship',
         'container ship sea','cargo ship loading','ship waterline']

# Only a one-topic proof-of-render. Never reuse this script as daily content.
SCRIPT="""লোহার জাহাজ ডোবে না কেন? আপনার হাতে এক টুকরো লোহা থাকলে পানিতে ছেড়ে দিন। সঙ্গে সঙ্গে তলায় চলে যাবে। অথচ সেই লোহা দিয়েই বানানো বিশাল জাহাজ, হাজার মানুষের ভার নিয়ে সাগরে ভাসে। জাহাজ কি তবে পদার্থবিজ্ঞানের নিয়ম ভাঙছে? একদম না। রহস্যটা লোহার ওজনে নয়, জাহাজ পানির মধ্যে কতটা জায়গা দখল করছে, সেখানে।
অনেকে ভাবেন, জাহাজের নিচে বাতাস আটকে থাকে বলেই সেটি ভাসে। কথাটায় খানিক সত্য আছে, কিন্তু এটি পুরো ব্যাখ্যা নয়। ভেতরে বাতাসের জায়গা রাখা হয় বলে জাহাজের গড় ঘনত্ব কমে। তবে জাহাজকে ওপরে ঠেলে রাখে বাতাস নয়। ঠেলে রাখে পানিই।
একটি সহজ পরীক্ষা করুন। পানিভরা বাটিতে একটি খালি প্লাস্টিকের কাপ বসান। কাপটি কিছুটা ডুববে, কিন্তু তলায় যাবে না। আঙুল দিয়ে নিচে চাপ দিলে হাতের বিপরীতে একটি ঠেলা টের পাবেন। কাপ যত বেশি পানি সরায়, সেই ঠেলাও তত বাড়ে। এই ঊর্ধ্বমুখী ঠেলার নাম প্লবতা বল।
নিয়মটা এভাবে ভাবুন। কোনো বস্তু পানিতে নামলে নিজের জায়গা তৈরি করতে কিছু পানি সরিয়ে দেয়। সরানো পানির ওজনের সমান একটি ঊর্ধ্বমুখী বল বস্তুটির ওপর কাজ করে। জাহাজের ওজন আর সেই ঊর্ধ্বমুখী বল যখন সমান হয়, জাহাজ সেখানেই ভেসে থাকে।
এবার আসল টুইস্ট। লোহার ছোট্ট বল খুব কম পানি সরায়। তাই পানির ঠেলা তার ওজন সামলাতে পারে না। একই পরিমাণ লোহাকে পাতলা করে বিশাল ফাঁপা খোল বানালে আকার অনেক বেড়ে যায়। সেই খোলের ভেতরে বাতাসের জায়গা থাকে। পুরো জাহাজটি তখন অনেক বেশি পানি সরাতে পারে, ফলে পানির ঊর্ধ্বমুখী বলও বেড়ে যায়।
জাহাজে মাল তোলার সময় তাই সেটি কিছুটা নিচে নামে। নিচে নামলে আরও পানি সরে, আর সেই সঙ্গে ঊর্ধ্বমুখী বল বাড়ে। এক সময় আবার ভারসাম্য তৈরি হয়। কিন্তু যত খুশি মাল তোলা যায় না। নিরাপদ সীমা পেরোলে পানি ঢুকে ভেতরের বাতাসের জায়গা কমে যেতে পারে। তখন ভারসাম্য নষ্ট হয়ে ডোবার ঝুঁকি তৈরি হয়।
সমুদ্রের পানি আর নদীর পানিতে একই জাহাজ একই উচ্চতায় ভাসে না। নোনা পানি তুলনামূলক বেশি ঘন। তাই একই ঠেলা পেতে সেখানে তুলনামূলক কম পানি সরালেই চলে। ফলে নদীর মিঠা পানিতে জাহাজ কিছুটা বেশি ডুবে থাকতে পারে। এই পার্থক্য মাথায় রেখেই নাবিকেরা বোঝাইয়ের নিরাপদ সীমা দেখেন।
ভাবুন তো, একটি জাহাজের গায়ে আঁকা নিরাপদ জলরেখা শুধু রঙের দাগ নয়। সেটি বলে দেয়, জাহাজ কতটা ডুবেছে এবং আরও ভার নেওয়ার সুযোগ আছে কি না। জাহাজ ভাসানোর প্রকৌশল তাই শুধু লোহা আর ইঞ্জিনের হিসাব নয়। পানির সঙ্গে ভারসাম্য রাখার হিসাবও।
পরের বার নদীতে কোনো বড় জাহাজ দেখলে মনে রাখবেন: লোহা নিজে ভাসছে না। বিশাল ফাঁপা কাঠামোটি যথেষ্ট পানি সরিয়ে নিজের জন্য পানির ঠেলা তৈরি করছে। আপনার কী মনে হয়, একটি লোহার বাটি আর একটি লোহার বল—কোনটি বেশি সহজে ভাসবে? মন্তব্যে জানান। এমন আরও ইঞ্জিনিয়ারিং রহস্য জানতে কেন এমন চ্যানেলটি সাবস্ক্রাইব করুন।"""


def run(args, timeout=180):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if p.returncode:raise RuntimeError('ffmpeg failed: '+p.stderr[-1100:])
    return p


def duration(path):
    p=run([FF,'-hide_banner','-i',str(path),'-f','null','-'],timeout=180)
    m=re.findall(r'time=(\d+):(\d+):(\d+(?:\.\d+)?)',p.stderr)
    if not m:raise RuntimeError('duration unknown')
    h,mi,s=m[-1];return int(h)*3600+int(mi)*60+float(s)


async def narration():
    raw=WORK/'voice.mp3'
    await edge_tts.Communicate(SCRIPT,'bn-BD-PradeepNeural').save(str(raw))
    length=duration(raw)
    if length<150 or length>210:raise RuntimeError('narration outside safe range; manually review')
    voice=WORK/'voice_final.mp3'
    tempo=max(1.0,length/176)
    run([FF,'-y','-hide_banner','-loglevel','error','-i',str(raw),'-af',f'atempo={tempo:.4f}',
         '-c:a','libmp3lame','-b:a','96k',str(voice)])
    final=duration(voice)
    if not 150<=final<=180:raise RuntimeError('short must be 2:30–3:00')
    return voice,final


def footage():
    used=set();clips=[];provenance=[]
    for query in QUERIES:
        try:
            hit=stock_video.select_unique(query,used)
            path=WORK/f'stock_{len(clips)}.mp4'
            stock_video.download(hit,path)
            if duration(path)<5:continue
            used.add(hit['id']);clips.append(path)
            provenance.append({'id':hit['id'],'source':hit['source'],'query':query,'user':hit['user']})
        except (RuntimeError,ValueError) as e:
            print('Skipping source for',query,type(e).__name__)
    if len(clips)<4:raise RuntimeError('At least four distinct real moving clips required; no slideshow fallback')
    return clips,provenance


def make_shot(source,index):
    out=WORK/f'shot_{index}.mp4'
    vf='scale=540:960:force_original_aspect_ratio=increase,crop=540:960,eq=contrast=1.06:saturation=1.04,format=yuv420p'
    run([FF,'-hide_banner','-loglevel','error','-y','-i',str(source),
         '-vf',vf,'-an','-t','5','-r','15','-c:v','libx264',
         '-preset','veryfast','-crf','25',str(out)],timeout=120)
    if duration(out)<4.5:raise RuntimeError('source did not yield a full moving shot')
    return out


def build():
    audio,seconds=asyncio.run(narration())
    sources,provenance=footage()
    shots=[make_shot(s,i) for i,s in enumerate(sources)]
    seq=WORK/'sequence.txt'
    with seq.open('w') as f:
        for _ in range(math.ceil(seconds/(5*len(shots)))):
            for shot in shots:f.write("file '"+str(shot.resolve())+"'\n")
    out=ROOT/'ship_REAL_footage_private_review.mp4'
    run([FF,'-hide_banner','-loglevel','error','-y','-f','concat','-safe','0',
         '-i',str(seq),'-i',str(audio),'-map','0:v:0','-map','1:a:0',
         '-c:v','copy','-c:a','aac','-b:a','112k','-shortest',
         '-movflags','+faststart',str(out)],timeout=240)
    with out.open('rb') as f:signature=f.read(32)
    if b'ftyp' not in signature or not 150<=duration(out)<=180:
        raise RuntimeError('Rendered video invalid')
    (WORK/'footage_sources.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2))
    print('REVIEW VIDEO READY, NOT UPLOADED:',out)
    print('Moving real footage sources:',len(provenance),'Duration:',round(duration(out),1))

if __name__=='__main__':build()
