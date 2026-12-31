#!/usr/bin/env python3
"""Fail-closed Bengali engineering YouTube publisher. Manual pilot required before cron.
Modes: short, long, check (offline validation). Uses real Pixabay FILM clips and Gemini Bangla TTS.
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
RELEASE='2026-12-manual-private-unlimited-hd'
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


def cadence(h,kind,publish_mode):
    today=dt.datetime.now(BDT).date();week=today-dt.timedelta(days=today.weekday())
    uploads=h.get('uploads',[])
    # Older records have no intent field: count them conservatively to avoid
    # accidentally posting a second public video on the same day.
    public=lambda x:x.get('intent','legacy') in ('public','legacy')
    if publish_mode=='TEST_PRIVATE':
        # Unlimited MANUAL private tests; they never consume the public quota.
        # Each still requires a fresh topic, title and stock clip IDs.
        return
    if kind=='short':
        if any(x.get('kind')=='short' and x.get('date')==str(today) and public(x)
               for x in uploads):
            raise RuntimeError('আজ একটি Public Short-এর চেষ্টা/আপলোড হয়েছে; আর নয়')
    else:
        if today.weekday() not in (4,6):raise RuntimeError('Long শুধু শুক্রবার/রবিবার')
        if sum(x.get('kind')=='long' and x.get('date','')>=str(week) and public(x)
               for x in uploads)>=2:
            raise RuntimeError('সপ্তাহে Long সীমা পূর্ণ')


def _plain_llm(text, session=None):
    """Plain narration only. No structured JSON dependency or invented defaults."""
    import requests
    session=session or requests
    statuses=[]
    key=os.environ.get('GROQ_API_KEY')
    if key:
        headers={'Authorization':'Bearer '+key}
        r=session.get('https://api.groq.com/openai/v1/models',headers=headers,timeout=20)
        if r.status_code==200:
            names=[x.get('id','') for x in r.json().get('data',[])]
            for model in ('llama-3.3-70b-versatile','openai/gpt-oss-120b','openai/gpt-oss-20b'):
                if model not in names:continue
                try:
                    res=session.post('https://api.groq.com/openai/v1/chat/completions',
                        headers=headers,json={'model':model,'temperature':0.5,
                          'max_completion_tokens':1600,
                          'messages':[{'role':'system','content':'Write only original Bangla spoken narration as plain text. No JSON, markdown or numbering.'},
                                      {'role':'user','content':text}]},timeout=80)
                    if res.status_code==200:
                        reply=res.json()['choices'][0]['message']['content'].strip()
                        if len(reply.split())>=55 and not reply.startswith('{'):return reply
                    statuses.append('groq_'+str(res.status_code))
                except (KeyError,IndexError,ValueError,requests.RequestException):
                    statuses.append('groq_response')
    key=os.environ.get('GEMINI_API_KEY')
    if key:
        headers={'x-goog-api-key':key}
        listing=session.get('https://generativelanguage.googleapis.com/v1beta/models',
            headers=headers,params={'pageSize':100},timeout=25)
        if listing.status_code==200:
            names={x.get('name','') for x in listing.json().get('models',[])
                if 'generateContent' in x.get('supportedGenerationMethods',[])}
            for model in ('gemini-3.5-flash-lite','gemini-3-flash','gemini-2.5-flash-lite'):
                if 'models/'+model not in names:continue
                try:
                    res=session.post('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',
                        headers=headers,json={'contents':[{'parts':[{'text':text}]}],
                            'generationConfig':{'maxOutputTokens':3200,'temperature':0.5}},timeout=100)
                    if res.status_code==200:
                        reply=res.json()['candidates'][0]['content']['parts'][0]['text'].strip()
                        if len(reply.split())>=55 and not reply.startswith('{'):return reply
                    statuses.append('gemini_'+str(res.status_code))
                except (KeyError,IndexError,ValueError,requests.RequestException):
                    statuses.append('gemini_response')
    raise RuntimeError('Plain-text narration unavailable: '+','.join(statuses[-5:]))

ROOT_ENGLISH={'লিফট':'elevator lift shaft safety','জাহাজ':'cargo ship sea ocean',
 'বিমান':'airplane airport runway','রানওয়ে':'airplane airport runway',
 'রেল':'railway train rail tracks','ট্রেন':'railway train rail tracks',
 'ব্রিজ':'bridge construction highway','সেতু':'bridge construction highway',
 'টানেল':'underground tunnel construction','সাবমেরিন':'submarine underwater',
 'বিদ্যুৎ':'electric power station grid','রকেট':'rocket launch space',
 'মেট্রো':'metro subway railway','বাঁধ':'hydroelectric dam water',
 'মোবাইল':'cell tower telecom construction','ফাইবার':'fiber optic telecom cable',
 'বিদ্যুতের':'electric power grid','এস্কেলেটর':'escalator stairs moving',
 'ক্রেন':'industrial crane lifting','ট্রান্সফরমার':'electric transformer power',
 'স্পেসস্যুট':'astronaut space suit','স্যাটেলাইট':'satellite space telescope'}


def draft(h,kind):
    topic=content.choose_topic(h,seed=int(dt.datetime.now(BDT).strftime('%Y%m%d')))
    lo,hi=(145,220) if kind=='short' else (760,1100)
    passages=[];total=0
    # Several short independent requests are much less likely to time out or
    # return malformed content than one long structured-output request.
    for n in range(5 if kind=='short' else 18):
        if lo<=total<=hi:break
        remaining=lo-total
        target=min(135,max(65,remaining))
        previous=' '.join(passages[-1].split()[-50:]) if passages else ''
        if n==0:arc='শুরুতেই ১টি অবাক করা বিপরীতধর্মী প্রশ্ন; এরপর ভুল ধারণা ভাঙো।'
        elif remaining<140:arc='শেষে মূল নীতি সংক্ষেপ এবং একটি মৌলিক মন্তব্য-প্রশ্ন দাও।'
        else:arc='একটি নতুন বাস্তব প্রয়োগ বা সহজ উপমা দিয়ে কারণ বোঝাও।'
        prompt=(f'বিষয়: {topic}। {target} থেকে {min(target+25,hi-total)}টি বাংলা কথ্য শব্দে '
            f'ডকুমেন্টারি ভয়েসওভারের নতুন অংশ লেখো। {arc} '
            'আগের কথা পুনরাবৃত্তি নয়; যাচাইহীন সংখ্যা, তারিখ, দুর্ঘটনা বা ব্যক্তির দাবি নয়। '
            'শুধু উচ্চারণযোগ্য বাংলা বাক্য, কোনো JSON, শিরোনাম বা তালিকা নয়। '
            f'পূর্বের শেষ কথা (পুনরাবৃত্তি করবে না): {previous}')
        part=_plain_llm(prompt).strip().strip('`')
        if re.search(r'[\d০-৯]',part):raise RuntimeError('যাচাইহীন সংখ্যাযুক্ত narration; upload বন্ধ')
        if len(part.split())<55:raise RuntimeError('নতুন narration অংশ খুব ছোট')
        if passages and content.normalized(part[:90]) in content.normalized(' '.join(passages)):
            raise RuntimeError('narration অংশের পুনরাবৃত্তি')
        passages.append(part);total=sum(len(x.split()) for x in passages)
        if total>hi:raise RuntimeError(f'narration {total} শব্দ; সীমা {hi}')
    if not lo<=total<=hi:raise RuntimeError(f'narration {total} শব্দ; গ্রহণযোগ্য {lo}-{hi}')
    narration=' '.join(passages)
    title=(topic.strip().rstrip(' ?')+'?')
    if len(title)>90:title=title[:86].rstrip()+'?'
    subject=next((v for k,v in ROOT_ENGLISH.items() if k in topic),None)
    if subject is None:raise RuntimeError('এই বিষয়ে মানসম্মত footage query নেই')
    # Keep every search anchored to the actual subject, never generic water,
    # transport or machinery footage as filler.
    anchors=subject.split()[:2]
    queries=[subject]+[f'{" ".join(anchors)} {view}' for view in
        ('close up','working','inside','aerial','real footage','engineering',
         'construction','moving','documentary','detail','wide view',
         'industrial','operation','mechanism','outdoor','factory','technical')]
    desc=(title+'\n'+narration[:95].strip()+'…\nএই ভিডিওতে জানবেন:\n'
          '✅ '+topic+'-এর আসল কারণ\n✅ বাস্তবে এর প্রয়োগ\n'
          '📌 শিক্ষামূলক ব্যাখ্যা; দৃশ্য লাইসেন্সযুক্ত স্টক ফুটেজ।\n'
          '💬 আপনার মতে এর সবচেয়ে আশ্চর্য দিক কোনটি?\n'
          '#ইঞ্জিনিয়ারিং #বাংলা #Engineering #কেনএমন')
    if content.normalized(title) in {content.normalized(x) for x in h['titles']}:
        raise RuntimeError('একই শিরোনাম আগে ব্যবহৃত')
    if content.normalized(desc) in {content.normalized(x) for x in h['descriptions']}:
        raise RuntimeError('একই ডেসক্রিপশন আগে ব্যবহৃত')
    return topic,{'title_bn':title,'description_bn':desc,'narration_bn':narration,
                  'visual_queries_en':queries,'first_comment_bn':'আপনার কী মনে হয়?',
                  'fact_claims':[]}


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


# Pixabay search results can ignore query words: require subject evidence in the
# clip's OWN tags, not merely in the query that happened to retrieve the clip.
VISUAL_TAGS={
 'লিফট':('elevator','lift'), 'এস্কেলেটর':('escalator',),
 'জাহাজ':('ship','vessel','cargo boat'), 'বিমান':('airplane','aircraft','plane','aviation'),
 'উড়োজাহাজ':('airplane','aircraft','plane'), 'রানওয়ে':('runway','airplane','aircraft'),
 'রেল':('rail','train','locomotive'), 'ট্রেন':('rail','train','locomotive'),
 'ব্রিজ':('bridge',), 'সেতু':('bridge',), 'টানেল':('tunnel',),
 'সাবমেরিন':('submarine',), 'বিদ্যুৎ':('electric','power','transformer'),
 'বিদ্যুতের':('electric','power','transformer'), 'ট্রান্সফরমার':('transformer',),
 'রকেট':('rocket',), 'মেট্রো':('metro','subway','underground train'),
 'বাঁধ':('dam','hydroelectric'), 'মোবাইল':('cell tower','telecommunication','antenna'),
 'ফাইবার':('fiber optic','optical fiber'), 'ক্রেন':('crane',),
 'স্পেসস্যুট':('astronaut','space suit'), 'স্যাটেলাইট':('satellite',),
}


def relevant_tags(topic,tags):
    key=next((k for k in VISUAL_TAGS if k in topic),None)
    if key is None:return False
    words=' '.join(re.findall(r'[a-z]+',str(tags).lower()))
    return any(re.search(r'(?<![a-z])'+re.escape(term)+r'(?![a-z])',words)
               for term in VISUAL_TAGS[key])


def footage(queries,kind,previous_ids=(),topic=''):
    if not topic or not any(k in topic for k in VISUAL_TAGS):
        raise RuntimeError('বিষয়ভিত্তিক ফুটেজ যাচাইয়ের নিয়ম নেই; upload বন্ধ')
    used=set(map(str,previous_ids));found=[];sources=[]
    count=10 if kind=='short' else 22
    for query in queries[:18]:
        for hit in stock.candidates(query):
            if hit['id'] in used or hit['duration']<5:continue
            if not relevant_tags(topic,hit.get('tags','')):continue
            if min(hit.get('width',0),hit.get('height',0))<720 or max(hit.get('width',0),hit.get('height',0))<1280:
                continue  # avoid visibly soft upscaling to 720p
            path=WORK/f'clip_{len(found)}.mp4'
            try:
                stock.download(hit,path)
                if duration(path)<5:continue
            except Exception:
                continue
            found.append(path);sources.append({'id':hit['id'],'source':hit['source'],
                'user':hit['user'],'query':query,'tags':hit.get('tags','')});used.add(hit['id'])
            if len(found)>=count:break
        if len(found)>=count:break
    if len(found)<count:
        raise RuntimeError(f'বিষয়ের সঙ্গে মেলে এমন HD চলমান ফুটেজ {len(found)}/{count}; ভুল ক্লিপ দিয়ে পূরণ নয়')
    return found,sources


def shot(source,index,kind,hook=''):
    WORK.mkdir(exist_ok=True)
    dest=WORK/f'shot_{index}.mp4';size='720:1280' if kind=='short' else '1280:720'
    vf=f'scale={size}:force_original_aspect_ratio=increase,crop={size},eq=contrast=1.06:saturation=1.04,format=yuv420p'
    cmd=[FF,'-hide_banner','-loglevel','error','-y','-i',str(source)]
    if index==0 and hook:
        w,h=(720,1280) if kind=='short' else (1280,720)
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
    cmd+=['-t','6','-r','24','-an','-c:v','libx264','-preset','medium','-crf','20',str(dest)]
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
    print('AUTO_CHANNEL VERSION:',RELEASE,flush=True)
    if kind=='check':
        assert len(content.TOPICS)>=15
        assert FF and callable(tts.synthesize) and callable(youtube.upload_private)
        print('OFFLINE CHECK OK; no upload or network request')
        return
    if kind not in ('short','long'):raise RuntimeError('mode short/long only')
    publish_mode=os.environ.get('ENABLE_AUTO_PUBLISH')
    if publish_mode not in ('YES','TEST_PRIVATE'):
        raise RuntimeError('অনুমতি না থাকলে কোনো আপলোড নয়')
    h=history();cadence(h,kind,publish_mode)
    topic,meta=draft(h,kind)
    voice,seconds=audio(meta['narration_bn'])
    lo,hi=(45,180) if kind=='short' else (360,900)
    if not lo<=seconds<=hi:raise RuntimeError(f'ভয়েস দৈর্ঘ্য {seconds:.1f}s; গ্রহণযোগ্য {lo}-{hi}s নয়')
    clips,sources=footage(meta['visual_queries_en'],kind,h.get('used_stock_ids',[]),topic=topic)
    output=video(clips,voice,seconds,kind,meta['narration_bn'].split('।')[0])
    thumb=thumbnail(output,meta['title_bn'],kind)
    # Thumbnail and first seconds are pulled from subject-relevant REAL moving footage.
    desc=meta['description_bn']+'\n📌 কিছু দৃশ্য লাইসেন্সযুক্ত স্টক ফুটেজ; ব্যাখ্যা শিক্ষামূলক।'
    title=meta['title_bn']+(' 😱 #shorts #shortsfeed' if kind=='short' else '')
    access=youtube.token();print('Authorized channel:',youtube.own_channel(access))
    youtube.ensure_not_duplicate(access,title)
    vid=youtube.upload_private(output,access,{'title':title,'description':desc,
        'tags':['ইঞ্জিনিয়ারিং','বাংলা', 'শর্টস' if kind=='short' else 'দীর্ঘ ভিডিও'],'containsSyntheticMedia':False})
    # Save the upload BEFORE any optional post-upload step can fail.
    h['used_topics'].append(topic);h['titles'].append(meta['title_bn'])
    h['descriptions'].append(meta['description_bn'])
    h.setdefault('used_stock_ids',[]).extend(x['id'] for x in sources)
    h['uploads'].append({'kind':kind,'date':str(dt.datetime.now(BDT).date()),'id':vid,
                         'topic':topic,'intent':'pilot_private' if publish_mode=='TEST_PRIVATE' else 'public'})
    save(h)
    (WORK/'sources.json').write_text(json.dumps(sources,ensure_ascii=False,indent=2),'utf-8')
    print('PRIVATE UPLOAD COMPLETED:',vid,flush=True)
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
