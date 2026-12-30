#!/usr/bin/env python3
"""Real moving-footage selector. No synthetic stills and no silent fallback.
Requires Pixabay API key for live search; does not upload or publish.
"""
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import requests

MAX_SIZE = 48 * 1024 * 1024

def candidates(query, api_key=None, session=requests):
    key=api_key or os.environ.get('PIXABAY_API_KEY')
    if not key: raise RuntimeError('PIXABAY_API_KEY নেই; বাস্তব চলমান ফুটেজ খোঁজা যায়নি')
    resp=session.get('https://pixabay.com/api/videos/',
        params={'key':key,'q':query,'video_type':'film','safesearch':'true','per_page':20},timeout=25)
    resp.raise_for_status()
    ranked=[]
    for hit in resp.json().get('hits',[]):
        # Only live-action film, not cartoons or rendered stills; check source rights.
        for quality in ('large','medium','small'):
            video=hit.get('videos',{}).get(quality) or {}
            url=video.get('url','')
            size=int(video.get('size') or 0)
            if url.startswith('https://') and 0<size<=MAX_SIZE and video.get('width',0)>=640:
                ranked.append({'id':str(hit.get('id')),'url':url,'size':size,
                  'width':int(video['width']),'height':int(video.get('height',0)),
                  'duration':int(hit.get('duration',0)),'tags':hit.get('tags',''),
                  'source':hit.get('pageURL',''),'user':hit.get('user',''),
                  'license':'Pixabay Content License; verify source page before use'})
                break
    ranked.sort(key=lambda x:(x['width']>=1280,x['duration']>=4),reverse=True)
    return ranked

def select_unique(query, used_ids, *, api_key=None, session=requests):
    for hit in candidates(query,api_key,session):
        if hit['id'] not in set(map(str,used_ids)) and hit['duration']>=4:
            return hit
    raise RuntimeError('নতুন মানসম্মত চলমান রিয়েল ফুটেজ নেই: প্রকাশনা বন্ধ; ভুয়া ভিডিও নয়')

def download(hit, dest, session=requests):
    host=urlparse(hit['url']).hostname or ''
    if not host.endswith(('.pixabay.com','.pixabayusercontent.com')):
        raise RuntimeError('অপরিচিত ভিডিও হোস্ট; ডাউনলোড বন্ধ')
    dest=Path(dest)
    with session.get(hit['url'],stream=True,timeout=60) as r:
        r.raise_for_status()
        total=0
        with dest.open('wb') as f:
            for chunk in r.iter_content(1024*1024):
                total+=len(chunk)
                if total>MAX_SIZE:
                    dest.unlink(missing_ok=True)
                    raise RuntimeError('ফুটেজ ৪৮MB সীমা ছাড়িয়েছে')
                f.write(chunk)
    with dest.open('rb') as f:header=f.read(32)
    if total<1024 or b'ftyp' not in header:
        dest.unlink(missing_ok=True)
        raise RuntimeError('বৈধ চলমান MP4 পাওয়া যায়নি')
    return dest

def unique_metadata(topic, title, description, thumb_bytes, history):
    """Fail closed on exact reuse; semantic/originality review still required."""
    key=lambda x:hashlib.sha256(x).hexdigest()
    checks={'topic':key(topic.strip().lower().encode()),
            'title':key(title.strip().lower().encode()),
            'description':key(description.strip().lower().encode()),
            'thumbnail':key(thumb_bytes)}
    for upload in history.get('uploads',[]):
        old=upload.get('fingerprints',{})
        if any(old.get(k)==v for k,v in checks.items()):
            raise RuntimeError('বিষয়/টাইটেল/ডেসক্রিপশন/থাম্বনেইল পুনর্ব্যবহার: প্রকাশনা বন্ধ')
    return checks
