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


def save(h):HISTORY.write_text(json.dumps(h,ensure_ascii=False,indent=2),'utf-8')


def cadence(h,kind):
    today=dt.datetime.now(BDT).date();week=today-dt.timedelta(days=today.weekday())
    if kind=='short':
        if any(x['kind']=='short' and x['date']==str(today) for x in h['uploads']):
            raise RuntimeError('আজ একটি Short আপলোড হয়েছে; আর নয়')
    else:
        if today.weekday() not in (4,6):raise RuntimeError('Long শুধু শুক্রবার/রবিবার')
        if sum(x['kind']=='long' and x['date']>=str(week) for x in h['uploads'])>=2:
            raise RuntimeError('সপ্তাহে Long সীমা পূর্ণ')


def draft(h,kind):
    # One topic per video; not a text template copied each day.
    topic=content.choose_topic(h,seed=int(dt.datetime.now(BDT).strftime('%Y%m%d')))
    low,high=(360,460) if kind=='short' else (850,1100)
    prompt=(f'কেবল JSON object দাও keys title_bn,description_bn,narration_bn,visual_queries_en,first_comment_bn,fact_claims। '
      f'বিষয় {topic}। {low} থেকে {high} বাংলা শব্দে মৌলিক ব্যাখ্যা। নতুন প্যারাডক্স হুক দিয়ে শুরু করো। '
      'শুধু নির্ভরযোগ্য সাধারণ প্রকৌশল নীতি; যাচাইহীন সংখ্যা, তারিখ বা দুর্ঘটনা লিখবে না। '
      'কমপক্ষে ১০টি বিভিন্ন ইংরেজি live-action moving-stock-video search phrase visual_queries_en-এ দাও। '
      'শিরোনামটি বাংলা প্রশ্ন; ডেসক্রিপশনে এই ভিডিওতে জানবেন, ✅, 📌, 💬 এবং বিষয়ভিত্তিক হ্যাশট্যাগ।')
    required=('title_bn','description_bn','narration_bn','visual_queries_en','first_comment_bn','fact_claims')
    obj=content.gemini_draft(topic,kind,override_prompt=prompt,required_keys=required)
    if not isinstance(obj,dict):raise RuntimeError('LLM JSON অবৈধ')
    for _ in range(2):
        missing=[k for k in required if k not in obj or (k!='fact_claims' and obj[k] in (None,'',[]))]
        if not missing:break
        # Request only the missing fields; do not invent defaults or upload incomplete work.
        patch=content.gemini_draft(topic,kind,override_prompt=(
            'শুধু একটি বৈধ JSON object দাও। ইঞ্জিনিয়ারিং বিষয়: '+topic+'. '
            'অবশ্যই এই অনুপস্থিত keys পূরণ করো: '+', '.join(missing)+'. '
            'title_bn বাংলা প্রশ্ন; description_bn-এ ✅ 📌 💬; '
            'narration_bn-এ '+str(low)+' থেকে '+str(high)+' বাংলা শব্দ; '
            'visual_queries_en-এ ১০টি পৃথক ইংরেজি real live-action video search phrase; '
            'first_comment_bn বাংলা প্রশ্ন; fact_claims একটি JSON array। '
            'যাচাই না করা সংখ্যা বা দুর্ঘটনা লিখবে না।'),required_keys=missing)
        if isinstance(patch,dict):
            for key in missing:
                if key in patch and (key=='fact_claims' and isinstance(patch[key],list) or patch[key] not in (None,'',[])):
                    obj[key]=patch[key]
    missing=[k for k in required if k not in obj or (k!='fact_claims' and obj[k] in (None,'',[]))]
    if missing:raise RuntimeError('LLM output keys অসম্পূর্ণ: '+','.join(missing))
    if not all(isinstance(obj[k],str) for k in ('title_bn','description_bn','narration_bn','first_comment_bn')):
        raise RuntimeError('LLM text field types ভুল')
    if not isinstance(obj['fact_claims'],list):raise RuntimeError('LLM fact_claims list নয়')
    if obj['fact_claims']:
        raise RuntimeError('যাচাই-প্রয়োজনীয় তথ্য আছে; মানব যাচাই ছাড়া প্রকাশনা বন্ধ')
    if not isinstance(obj['visual_queries_en'],list) or len(obj['visual_queries_en'])<10:
        raise RuntimeError('যথেষ্ট stock-footage query নেই')
    count=len(obj['narration_bn'].split())
    # Ask for distinct explanations if the provider ignores the requested length.
    # Never pad by copying sentences or accelerate narration beyond natural pace.
    for _ in range(3):
        if low<=count<=high:break
        if count>high:raise RuntimeError(f'বাংলা স্ক্রিপ্ট দীর্ঘ: {count}')
        extra=content.gemini_draft(topic,kind,override_prompt=(
            f'কেবল JSON object {{"narration_bn":"..."}} দাও। {topic} বিষয়ে '
            f'{min(120,low-count+15)} থেকে {min(165,high-count)}টি অতিরিক্ত বাংলা শব্দে '
            'নতুন তুলনা বা প্রকৌশল ব্যাখ্যা লেখো। আগের তথ্য বা বাক্য পুনরাবৃত্তি নয়, '
            'যাচাইহীন সংখ্যা/তারিখ/দুর্ঘটনা নয়। আগের শেষাংশ: '+obj['narration_bn'][-700:]),required_keys=('narration_bn',))
        addition=extra.get('narration_bn','') if isinstance(extra,dict) else ''
        if not isinstance(addition,str) or len(addition.split())<35 or content.normalized(addition[:65]) in content.normalized(obj['narration_bn']):
            raise RuntimeError('স্ক্রিপ্ট সম্প্রসারণ পুনরাবৃত্ত/অপর্যাপ্ত')
        obj['narration_bn']=obj['narration_bn'].rstrip()+' '+addition.strip()
        count=len(obj['narration_bn'].split())
    if not low<=count<=high:raise RuntimeError(f'বাংলা স্ক্রিপ্ট শব্দসীমায় নেই: {count}')
    if not all(k in obj['description_bn'] for k in ('✅','📌','💬')):
        raise RuntimeError('SEO description অসম্পূর্ণ')
    if not obj['title_bn'].strip().endswith(('?','？')):
        raise RuntimeError('প্রশ্নধর্মী শিরোনাম নেই')
    if content.normalized(obj['title_bn']) in {content.normalized(x) for x in h['titles']}:
        raise RuntimeError('একই title পুনরায়')
    if content.normalized(obj['description_bn']) in {content.normalized(x) for x in h['descriptions']}:
        raise RuntimeError('একই description পুনরায়')
    # Numeric factual claims need external checking; do not auto-publish them.
    if re.search(r'[\d০-৯]',obj['narration_bn']):
        raise RuntimeError('যাচাইহীন সংখ্যাযুক্ত স্ক্রিপ্ট: প্রকাশনা বন্ধ')
    return topic,obj


def audio(text):
    WORK.mkdir(exist_ok=True)
    sentences=re.split(r'(?<=[।!?])\s+',text.strip())
    chunks=[];cur=''
    for sentence in sentences:
        if len(cur)+len(sentence)>700 and cur:
            chunks.append(cur);cur=''
        cur+=' '+sentence
    if cur.strip():chunks.append(cur)
    if not chunks:raise RuntimeError('স্ক্রিপ্ট খালি')
    parts=[]
    for i,chunk in enumerate(chunks):
        p=WORK/f'voice_{i}.wav';tts.synthesize(chunk.strip(),p)
        parts.append(p)
    manifest=WORK/'audio.txt'
    manifest.write_text(''.join("file '"+str(p.resolve())+"'\n" for p in parts),'utf-8')
    out=WORK/'voice_full.wav'
    run([FF,'-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',str(manifest),
         '-af','highpass=f=75,acompressor=threshold=-20dB:ratio=2:attack=15:release=160',
         '-c:a','pcm_s16le',str(out)],timeout=180)
    return out,duration(out)


def footage(queries,kind,previous_ids=()):
    used=set(map(str,previous_ids));found=[];sources=[]
    for query in queries[:18]:
        for hit in stock.candidates(query):
            if hit['id'] in used or hit['duration']<5:continue
            path=WORK/f'clip_{len(found)}.mp4'
            try:
                stock.download(hit,path)
                if duration(path)<5:continue
            except Exception:
                continue
            found.append(path);sources.append({'id':hit['id'],'source':hit['source'],
                'user':hit['user'],'query':query});used.add(hit['id'])
            if len(found)>= (10 if kind=='short' else 22):break
        if len(found)>= (10 if kind=='short' else 22):break
    if len(found)<(10 if kind=='short' else 22):
        raise RuntimeError('যথেষ্ট স্বতন্ত্র বাস্তব চলমান ফুটেজ নেই; AI still দিয়ে পূরণ নয়')
    return found,sources


def shot(source,index,kind,hook=''):
    WORK.mkdir(exist_ok=True)
    dest=WORK/f'shot_{index}.mp4';size='540:960' if kind=='short' else '960:540'
    vf=f'scale={size}:force_original_aspect_ratio=increase,crop={size},eq=contrast=1.06:saturation=1.04,format=yuv420p'
    cmd=[FF,'-hide_banner','-loglevel','error','-y','-i',str(source)]
    if index==0 and hook:
        w,h=(540,960) if kind=='short' else (960,540)
        overlay=Image.new('RGBA',(w,h),(0,0,0,0));d=ImageDraw.Draw(overlay)
        d.rounded_rectangle((12,40,w-12,192),16,fill=(0,12,20,196))
        f=font(43 if kind=='short' else 49)
        headline=' '.join(hook.split()[:6])
        if d.textlength(headline,font=f)>w-52:
            headline=' '.join(hook.split()[:4])
        d.text((26,69),headline,font=f,fill=(255,218,56),stroke_width=2,stroke_fill='black')
        img=WORK/'hook_overlay.png';overlay.save(img)
        cmd+=['-loop','1','-i',str(img),'-filter_complex',
              f'[0:v]{vf}[base];[base][1:v]overlay=0:0:enable=lt(t\\,2.5)[v]',
              '-map','[v]']
    else:cmd+=['-vf',vf]
    cmd+=['-t','6','-r','15','-an','-c:v','libx264','-preset','veryfast','-crf','24',str(dest)]
    run(cmd,timeout=120)
    if duration(dest)<5.5:raise RuntimeError('ছয় সেকেন্ডের moving shot পাওয়া যায়নি')
    return dest


def video(clips,voice,seconds,kind,hook=''):
    shots=[shot(p,i,kind,hook) for i,p in enumerate(clips)]
    listfile=WORK/'video.txt'
    with listfile.open('w') as f:
        for _ in range(math.ceil(seconds/(6*len(shots)))):
            for p in shots:f.write("file '"+str(p.resolve())+"'\n")
    output=WORK/f'{kind}_final.mp4'
    run([FF,'-hide_banner','-loglevel','error','-y','-f','concat','-safe','0',
         '-i',str(listfile),'-i',str(voice),'-map','0:v:0','-map','1:a:0',
         '-c:v','copy','-c:a','aac','-b:a','128k','-shortest',
         '-movflags','+faststart',str(output)],timeout=240)
    if output.stat().st_size<100000 or b'ftyp' not in output.open('rb').read(32):
        raise RuntimeError('MP4 যাচাই ব্যর্থ')
    return output


def font(size):
    for p in ('/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf',
              '/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf',
              '/usr/share/fonts/truetype/freefont/FreeSerif.ttf'):
        if Path(p).exists():return ImageFont.truetype(p,size)
    raise RuntimeError('বাংলা ফন্ট অনুপস্থিত')


def thumbnail(video_path,title,kind):
    frame=WORK/'frame.jpg';run([FF,'-hide_banner','-loglevel','error','-y','-ss','00:00:04',
        '-i',str(video_path),'-frames:v','1',str(frame)])
    im=Image.open(frame).convert('RGB');im.thumbnail((1280,720))
    if kind=='long':
        canvas=Image.new('RGB',(1280,720),(10,30,40));canvas.paste(im,((1280-im.width)//2,0));im=canvas
    else:im=im.resize((720,1280))
    draw=ImageDraw.Draw(im);w,h=im.size
    draw.rectangle((0,0,w,200 if kind=='long' else 280),fill=(9,22,29))
    draw.rectangle((0,h-100,w,h),fill=(175,25,29))
    words=title.split();lines=[];cur='';f=font(54 if kind=='long' else 43)
    for word in words:
        candidate=(cur+' '+word).strip()
        if cur and draw.textlength(candidate,font=f)>w-64:
            lines.append(cur);cur=word
        else:cur=candidate
    if cur:lines.append(cur)
    if len(lines)>3:raise RuntimeError('থাম্বনেইল শিরোনাম কেটে যাবে')
    for i,line in enumerate(lines):
        draw.text((32,22+i*68),line,font=f,fill=(255,220,45),stroke_width=2,stroke_fill='black')
    draw.text((32,h-80),'কেন এমন?',font=font(43),fill='white')
    out=WORK/f'{kind}_thumbnail.jpg';im.save(out,quality=88)
    return out


def main(kind):
    if kind not in ('short','long'):raise RuntimeError('mode short/long only')
    publish_mode=os.environ.get('ENABLE_AUTO_PUBLISH')
    if publish_mode not in ('YES','TEST_PRIVATE'):
        raise RuntimeError('অনুমতি না থাকলে কোনো আপলোড নয়')
    h=history();cadence(h,kind)
    topic,meta=draft(h,kind)
    voice,seconds=audio(meta['narration_bn'])
    lo,hi=(150,180) if kind=='short' else (420,540)
    if not lo<=seconds<=hi:raise RuntimeError(f'ভয়েস দৈর্ঘ্য {seconds:.1f}s; গ্রহণযোগ্য {lo}-{hi}s নয়')
    clips,sources=footage(meta['visual_queries_en'],kind,h.get('used_stock_ids',[]))
    output=video(clips,voice,seconds,kind,meta['narration_bn'].split('।')[0])
    thumb=thumbnail(output,meta['title_bn'],kind)
    # Thumbnail and first seconds are pulled from subject-relevant REAL moving footage.
    desc=meta['description_bn']+'\n📌 কিছু দৃশ্য লাইসেন্সযুক্ত স্টক ফুটেজ; ব্যাখ্যা শিক্ষামূলক।'
    title=meta['title_bn']+(' 😱 #shorts #shortsfeed' if kind=='short' else '')
    access=youtube.token();print('Authorized channel:',youtube.own_channel(access))
    youtube.ensure_not_duplicate(access,title)
    vid=youtube.upload_private(output,access,{'title':title,'description':desc,
        'tags':['ইঞ্জিনিয়ারিং','বাংলা',kind],'containsSyntheticMedia':False})
    # Long-form custom thumbnail is an actual frame from real footage, never AI art.
    # Shorts may use only an in-video frame depending on YouTube's surface.
    if kind=='long':
        import requests
        data=thumb.read_bytes()
        if len(data)>2*1024*1024:raise RuntimeError('থাম্বনেইল ২MB ছাড়িয়েছে; ভিডিও PRIVATE রাখুন')
        r=requests.post('https://www.googleapis.com/upload/youtube/v3/thumbnails/set',
            params={'videoId':vid},headers={'Authorization':'Bearer '+access,'Content-Type':'image/jpeg'},
            data=data,timeout=60)
        if r.status_code>=400:
            raise RuntimeError(f'থাম্বনেইল API HTTP {r.status_code}; ভিডিও PRIVATE রাখুন')
    # Persist immediately so re-run does not knowingly post the same topic after schedule failure.
    h['used_topics'].append(topic);h['titles'].append(meta['title_bn'])
    h['descriptions'].append(meta['description_bn'])
    h.setdefault('used_stock_ids',[]).extend(x['id'] for x in sources)
    h['uploads'].append({'kind':kind,'date':str(dt.datetime.now(BDT).date()),'id':vid,'topic':topic})
    save(h)
    (WORK/'sources.json').write_text(json.dumps(sources,ensure_ascii=False,indent=2),'utf-8')
    if publish_mode=='TEST_PRIVATE':
        print('PRIVATE PILOT ONLY:',vid,'No public schedule requested.');return
    try:when=youtube.schedule_public(vid,access)
    except Exception:
        print('Scheduling failed; video remains PRIVATE. Video ID:',vid);raise
    print('SCHEDULE ACCEPTED',vid,when,'UTC; check Studio for actual publication')

if __name__=='__main__':
    try:main(sys.argv[1] if len(sys.argv)>1 else '')
    except Exception as e:
        print('RUN FAILED SAFELY:',str(e) if isinstance(e,RuntimeError) else type(e).__name__)
        sys.exit(1)
