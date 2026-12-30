#!/usr/bin/env python3
"""Unique Bengali engineering content planner. Generates a draft, NOT publish approval.
Never uploads, never logs API keys, fails closed on repetition or malformed LLM output.
"""
import hashlib
import json
import os
import re
from pathlib import Path

import requests

TOPICS=[
 'লিফটের নিরাপত্তা ব্রেক কীভাবে কাজ করে',
 'ব্রিজের এক্সপ্যানশন জয়েন্ট কেন লাগে',
 'জাহাজের প্লিমসল লাইন কেন আঁকা হয়',
 'বিমানের ডানা কীভাবে লিফট তৈরি করে',
 'টানেলের ভেন্টিলেশন কেন জরুরি',
 'রেললাইনের ফাঁক কেন রাখা হয়',
 'সাবমেরিনের ব্যালাস্ট ট্যাংক কীভাবে কাজ করে',
 'বাঁধে চাপ কীভাবে বাড়ে',
 'বিদ্যুতের ট্রান্সফরমার কীভাবে ভোল্টেজ বদলায়',
 'রকেটের একাধিক ধাপ কেন থাকে',
 'মোবাইল টাওয়ারে সিগন্যাল কীভাবে পাঠায়',
 'ট্রেনের ব্রেক কেন আলাদা ব্যবস্থায় কাজ করে',
 'উড়োজাহাজের রানওয়ের নম্বর কেন বদলাতে হয়',
 'মেট্রোর প্ল্যাটফর্ম দরজা কখন খোলে',
 'সেতুর কেবল কীভাবে ভার বহন করে',
]

def normalized(s):
    return re.sub(r'[^\w\u0980-\u09ff]+','',s.casefold())

def digest(s):return hashlib.sha256(normalized(s).encode()).hexdigest()

def choose_topic(history, seed=0):
    used={digest(t) for t in history.get('used_topics',[])}
    fresh=[t for t in TOPICS if digest(t) not in used]
    if not fresh:raise RuntimeError('নতুন যাচাইযোগ্য বিষয় নেই; পুরনো ভিডিও পুনঃপ্রকাশ নয়')
    return fresh[seed%len(fresh)]

def prompt(topic,kind):
    length='৬০০ থেকে ৭০০ বাংলা শব্দ, ৯টি পৃথক ধাপ' if kind=='short' else '১২০০ থেকে ১৬০০ বাংলা শব্দ, ১২টি পৃথক ধাপ'
    return f'''বাংলাদেশি বাংলা ইঞ্জিনিয়ারিং শিক্ষামূলক ভিডিওর খসড়া তৈরি করো। বিষয়: {topic}।
{length}। নিজস্ব ব্যাখ্যা, বাস্তব উদাহরণ এবং বিষয়ভিত্তিক মানসম্পন্ন তথ্য দাও।
কোনো দুর্ঘটনা/তারিখ/সংখ্যা নিশ্চিত না হলে বানিয়ে লিখবে না।
প্রথমে কৌতূহল জাগানো বিপরীতধর্মী প্রশ্ন, তারপর ভুল ধারণা, সহজ নিয়ম, বাস্তব প্রয়োগ, সতর্কতা ও মন্তব্য-প্রশ্ন।
JSON object-এ কেবল এই keys দাও: title_bn, description_bn, narration_bn, first_comment_bn, visual_queries_en (৬টি ইংরেজি বাস্তব moving-stock-video search phrase), fact_claims (যেসব দাবি মানুষের যাচাই দরকার তাদের তালিকা)।
বাংলা title প্রশ্ন আকারে লিখবে; description-এ এই ভিডিওতে জানবেন, ✅, 📌 এবং 💬 থাকবে; একই generic বাক্য বারবার নয়। ভিডিও দৈর্ঘ্য নিশ্চিত করার জন্য voice-generated audio আলাদা যাচাই হবে।'''

def gemini_draft(topic,kind,session=requests,override_prompt=None):
    key=os.environ.get('GEMINI_API_KEY')
    if not key:raise RuntimeError('GEMINI_API_KEY নেই')
    headers={'x-goog-api-key':key}
    base='https://generativelanguage.googleapis.com/v1beta/'
    listing=session.get(base+'models',headers=headers,params={'pageSize':100},timeout=30)
    if listing.status_code != 200:
        raise RuntimeError(f'Gemini model list HTTP {listing.status_code}; key/API access যাচাই করুন')
    models=[m['name'] for m in listing.json().get('models',[])
            if 'generateContent' in m.get('supportedGenerationMethods',[])
            and m.get('name','').startswith('models/gemini-')]
    if not models:raise RuntimeError('এই API key-তে generateContent মডেল পাওয়া যায়নি')
    # Select from what the key can actually use, never assume a model exists.
    preferred=['gemini-3.5-flash-lite','gemini-3-flash','gemini-2.5-flash-lite']
    models=[n for n in models if n != 'models/gemini-2.5-flash']  # deprecated/restricted for new projects
    models.sort(key=lambda name: next((i for i,p in enumerate(preferred)
                 if name == 'models/'+p), 10 if 'flash' in name else 20))
    status=[]
    for model in models[:3]:
        for attempt in range(2):
            requested=override_prompt or prompt(topic,kind)
            if attempt:
                requested += '\nকেবল সম্পূর্ণ বৈধ JSON object দাও। Markdown, code fence বা ব্যাখ্যা নয়।'
            r=session.post(base+model+':generateContent',headers=headers,
                json={'contents':[{'parts':[{'text':requested}]}],
                      'generationConfig':{'responseMimeType':'application/json',
                          'responseJsonSchema':{'type':'object'},
                          'temperature':0.3 if attempt else 0.6,'maxOutputTokens':12288}},timeout=120)
            if r.status_code in (400,404,429,503):
                status.append(str(r.status_code));break
            if r.status_code != 200:
                raise RuntimeError(f'Gemini generateContent HTTP {r.status_code}; response body গোপন')
            try:
                result=r.json()
                raw=result['candidates'][0]['content']['parts'][0]['text']
                candidate=raw.strip()
                if candidate.startswith('```'):
                    candidate=re.sub(r'^```(?:json)?\s*|\s*```$', '',candidate,flags=re.I).strip()
                value=json.loads(candidate)
                if isinstance(value,dict):return value
            except (KeyError,IndexError,ValueError,TypeError):
                pass
            try:
                reason=r.json().get('candidates',[{}])[0].get('finishReason','UNKNOWN')
            except (ValueError,TypeError,IndexError):reason='UNKNOWN'
            if reason not in ('STOP','MAX_TOKENS','SAFETY','RECITATION','OTHER'):
                reason='UNKNOWN'
            status.append('INVALID_JSON_'+reason)
    # Provider fallback only after all available Gemini models have failed.
    groq_key=os.environ.get('GROQ_API_KEY')
    if groq_key:
        try:
            gh={'Authorization':'Bearer '+groq_key}
            listing=session.get('https://api.groq.com/openai/v1/models',headers=gh,timeout=25)
            if listing.status_code!=200:
                raise RuntimeError(f'Groq model list HTTP {listing.status_code}')
            choices=[m.get('id','') for m in listing.json().get('data',[])
                     if ('llama' in m.get('id','').lower() or 'gpt-oss' in m.get('id','').lower())
                     and 'vision' not in m.get('id','').lower()]
            priority=['llama-3.3-70b-versatile','openai/gpt-oss-120b','openai/gpt-oss-20b']
            choices.sort(key=lambda x: next((i for i,p in enumerate(priority) if x==p),10))
            for model in choices[:3]:
                r=session.post('https://api.groq.com/openai/v1/chat/completions',headers=gh,
                    json={'model':model,'temperature':0.4,'max_completion_tokens':4096,
                          'response_format':{'type':'json_object'},
                          'messages':[{'role':'system','content':'Return exactly one valid JSON object. No markdown.'},
                                      {'role':'user','content':override_prompt or prompt(topic,kind)}]},timeout=90)
                if r.status_code in (400,404,429,503):
                    status.append('GROQ_'+str(r.status_code));continue
                if r.status_code!=200:
                    raise RuntimeError(f'Groq HTTP {r.status_code}')
                try:
                    raw=r.json()['choices'][0]['message']['content'].strip()
                    if raw.startswith('```'):
                        raw=re.sub(r'^```(?:json)?\s*|\s*```$','',raw,flags=re.I).strip()
                    obj=json.loads(raw)
                    if isinstance(obj,dict):return obj
                except (KeyError,IndexError,TypeError,ValueError):
                    status.append('GROQ_INVALID_JSON')
        except requests.RequestException as e:
            status.append('GROQ_NETWORK_'+type(e).__name__)
        except (ValueError,KeyError,TypeError):
            status.append('GROQ_INVALID_RESPONSE')
    else:status.append('GROQ_KEY_MISSING')
    raise RuntimeError('LLM বৈধ JSON খসড়া দেয়নি; safe diagnostics: '+','.join(status[-6:]))


def check_draft(topic,kind,draft,history):
    required=('title_bn','description_bn','narration_bn','first_comment_bn','visual_queries_en','fact_claims')
    if not isinstance(draft,dict) or any(k not in draft for k in required):raise ValueError('LLM JSON অসম্পূর্ণ')
    if not isinstance(draft['visual_queries_en'],list) or len(draft['visual_queries_en'])<6:raise ValueError('visual query কম')
    if not isinstance(draft['fact_claims'],list):raise ValueError('fact_claims list নয়')
    count=len(draft['narration_bn'].split())
    lo,hi=(600,700) if kind=='short' else (1200,1600)
    if not lo<=count<=hi:raise ValueError(f'স্ক্রিপ্ট শব্দসীমা মানেনি: {count}')
    if not all(x in draft['description_bn'] for x in ('✅','📌','💬')):raise ValueError('SEO template অসম্পূর্ণ')
    if '?' not in draft['title_bn'] and '？' not in draft['title_bn']:raise ValueError('প্রশ্নধর্মী শিরোনাম নেই')
    for field,key in [('title_bn','titles'),('description_bn','descriptions')]:
        value=normalized(draft[field]);old={normalized(x) for x in history.get(key,[])}
        if value in old:raise ValueError(field+' পুরনো লেখার পুনরাবৃত্তি')
    bn_words=re.findall(r'[\u0980-\u09ff]{3,}',draft['narration_bn'])
    if len(bn_words)<lo*0.6 or len(set(bn_words))/len(bn_words)<0.10:
        raise ValueError('স্ক্রিপ্টে বাংলা বৈচিত্র্য নেই বা একই বাক্য ঘুরিয়ে লেখা হয়েছে')
    return {'topic':topic,'kind':kind,'draft':draft,'word_count':count,
            'status':'NEEDS_FACT_AND_FOOTAGE_REVIEW'}

def prepare(history,kind='short',seed=0,session=requests):
    if kind not in ('short','long'):raise ValueError('unknown kind')
    topic=choose_topic(history,seed)
    draft=gemini_draft(topic,kind,session)
    if not isinstance(draft.get('narration_bn'),str):
        raise ValueError('নির্মিত স্ক্রিপ্ট পাওয়া যায়নি')
    lo,hi=(600,700) if kind=='short' else (1200,1600)
    # Gemini may ignore word limits. Extend with *new* specific explanations,
    # never copy filler or silently accept an undersized video.
    for attempt in range(5):
        current=len(draft['narration_bn'].split())
        if lo<=current<=hi:break
        if current>hi:raise ValueError(f'স্ক্রিপ্ট অতিরিক্ত বড়: {current}')
        remaining=lo-current
        target=min(210,max(100,remaining//2+25))
        more=gemini_draft(topic,kind,session,override_prompt=(
            f'শুধু JSON object লেখো: {{"narration_bn":"..."}}। বিষয়: {topic}। '
            f'আগের বাংলা স্ক্রিপ্টটি {current} শব্দ: {draft["narration_bn"][-1200:]}। '
            f'আগের বাক্য বা তথ্য পুনরাবৃত্তি না করে আরও {target} থেকে {min(target+30,hi-current)} '
            'টি নতুন বাংলা শব্দের ব্যাখ্যা লেখো; বিষয়ভিত্তিক সুনির্দিষ্ট তুলনা ও উদাহরণ দাও। '
            'যাচাই না করা সংখ্যা/দুর্ঘটনা/তারিখ বানাবে না। কেবল narration_bn key।'))
        extra=more.get('narration_bn','') if isinstance(more,dict) else ''
        if not isinstance(extra,str) or len(extra.split())<35:
            raise ValueError('অতিরিক্ত ব্যাখ্যা যথেষ্ট নয়')
        if normalized(extra[:80]) in normalized(draft['narration_bn']):
            raise ValueError('একই ব্যাখ্যা আবার এসেছে')
        # Insert before the final sentence, usually the comment/subscribe CTA.
        original = draft['narration_bn'].strip()
        head, sep, tail = original.rstrip('। ').rpartition('।')
        draft['narration_bn'] = (head+'। '+extra.strip()+' '+tail.strip()+'।') if sep and tail.strip() else (original+' '+extra.strip())
    return check_draft(topic,kind,draft,history)
