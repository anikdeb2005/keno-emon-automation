#!/usr/bin/env python3
"""Upload a prepared real MP4 PRIVATE, then schedule PUBLIC 10 min after upload.
NO generation, NO cron, NO repeat uploads without explicit workflow confirmation.
"""
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
import requests

API='https://www.googleapis.com/youtube/v3/'


def token(session=requests):
    required=('YOUTUBE_CLIENT_ID','YOUTUBE_CLIENT_SECRET','YOUTUBE_REFRESH_TOKEN')
    if any(not os.environ.get(k) for k in required):raise RuntimeError('OAuth Secrets অনুপস্থিত')
    r=session.post('https://oauth2.googleapis.com/token',data={
        'client_id':os.environ['YOUTUBE_CLIENT_ID'],
        'client_secret':os.environ['YOUTUBE_CLIENT_SECRET'],
        'refresh_token':os.environ['YOUTUBE_REFRESH_TOKEN'],
        'grant_type':'refresh_token'},timeout=30)
    r.raise_for_status();return r.json()['access_token']


def validate_video(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size<100_000:raise RuntimeError('বৈধ MP4 নেই')
    with path.open('rb') as f:signature=f.read(32)
    if b'ftyp' not in signature:raise RuntimeError('MP4 signature নেই')
    return path


def checked_response(r,where):
    if r.status_code>=400:
        # No raw request URL, body, key, token or user data in logs.
        raise RuntimeError(f'{where}: YouTube HTTP {r.status_code}; Studio-তে status যাচাই করুন')
    return r


def own_channel(access,session=requests):
    r=checked_response(session.get(API+'channels',params={'part':'snippet','mine':'true'},
         headers={'Authorization':'Bearer '+access},timeout=30),'channel verification')
    channels=r.json().get('items',[])
    if len(channels)!=1:raise RuntimeError('একটি নির্দিষ্ট অনুমোদিত চ্যানেল পাওয়া যায়নি')
    return channels[0]['snippet']['title']


def ensure_not_duplicate(access,title,session=requests):
    r=checked_response(session.get(API+'channels',params={'part':'contentDetails','mine':'true'},
        headers={'Authorization':'Bearer '+access},timeout=30),'uploads playlist')
    items=r.json().get('items',[])
    if len(items)!=1:raise RuntimeError('uploads playlist অনিশ্চিত; নিরাপত্তার জন্য upload বন্ধ')
    playlist=items[0].get('contentDetails',{}).get('relatedPlaylists',{}).get('uploads')
    if not playlist:raise RuntimeError('uploads playlist পাওয়া যায়নি')
    r=checked_response(session.get(API+'playlistItems',params={'part':'snippet','playlistId':playlist,
        'maxResults':50},headers={'Authorization':'Bearer '+access},timeout=30),'recent uploads')
    recent=[x.get('snippet',{}).get('title','').strip() for x in r.json().get('items',[])]
    if title.strip() in recent:raise RuntimeError('একই টাইটেলের ভিডিও আগে আপলোড হয়েছে; পুনরায় নয়')


def upload_private(path,access,meta,session=requests):
    path=validate_video(path);size=path.stat().st_size
    body={'snippet':{'title':meta['title'],'description':meta['description'],
                     'categoryId':'27','defaultLanguage':'bn','defaultAudioLanguage':'bn',
                     'tags':meta.get('tags',[])},
          'status':{'privacyStatus':'private','selfDeclaredMadeForKids':False,
                    'containsSyntheticMedia':bool(meta.get('containsSyntheticMedia',False))}}
    r=checked_response(session.post('https://www.googleapis.com/upload/youtube/v3/videos',
        params={'uploadType':'resumable','part':'snippet,status'},json=body,
        headers={'Authorization':'Bearer '+access,'X-Upload-Content-Type':'video/mp4',
                 'X-Upload-Content-Length':str(size)},timeout=40),'upload init')
    location=r.headers.get('Location','');parsed=urlparse(location)
    if parsed.scheme!='https' or parsed.hostname not in ('www.googleapis.com','youtube.googleapis.com'):
        raise RuntimeError('resumable URL অবিশ্বস্ত')
    with path.open('rb') as f:
        done=checked_response(session.put(location,data=f,headers={
            'Authorization':'Bearer '+access,'Content-Type':'video/mp4',
            'Content-Length':str(size)},timeout=240),'upload body')
    obj=done.json()
    if not obj.get('id') or obj.get('status',{}).get('privacyStatus')!='private':
        raise RuntimeError('PRIVATE upload নিশ্চিত নয়; Studio দেখুন')
    return obj['id']


def schedule_public(video_id,access,session=requests,now=None):
    # Measured from completed upload, not from workflow start.
    now=now or dt.datetime.now(dt.timezone.utc)
    target=now+dt.timedelta(minutes=10)
    when=target.isoformat(timespec='seconds').replace('+00:00','Z')
    r=checked_response(session.put(API+'videos',params={'part':'status'},
        headers={'Authorization':'Bearer '+access},
        json={'id':video_id,'status':{'privacyStatus':'private','publishAt':when,
                                     'selfDeclaredMadeForKids':False}},timeout=30),'schedule update')
    obj=r.json();status=obj.get('status',{})
    if obj.get('id')!=video_id or status.get('publishAt')!=when or status.get('privacyStatus')!='private':
        raise RuntimeError('publishAt নিশ্চিত নয়; ভিডিও PRIVATE আছে কি না Studio-তে দেখুন')
    return when


def main():
    if os.environ.get('CONFIRM_SCHEDULE_PUBLIC')!='YES_UPLOAD_AND_PUBLISH':
        print('NO ACTION: explicit public scheduling confirmation absent');return 2
    video=validate_video(os.environ.get('VIDEO_PATH','ship_REAL_footage_private_review.mp4'))
    meta={'title':'লোহার জাহাজ পানিতে ভাসে কেন? 😱 #shorts #shortsfeed',
          'description':('লোহার জাহাজ ভাসে কীভাবে? প্লবতা ও পানি সরানোর সহজ ব্যাখ্যা।\n'
             'এই ভিডিওতে জানবেন:\n✅ জাহাজ কেন পানি সরায়\n✅ ফাঁপা খোলের ভূমিকা\n'
             '📌 শিক্ষামূলক ব্যাখ্যা; ফুটেজ Pixabay-এর লাইসেন্সযুক্ত স্টক ভিডিও।\n'
             '💬 লোহার বল আর ফাঁপা লোহার বাটি—কোনটি ভাসবে?\n'
             '#ইঞ্জিনিয়ারিং #জাহাজ #প্লবতা #বাংলা #shorts'),
          'tags':['ইঞ্জিনিয়ারিং','জাহাজ','প্লবতা','বাংলা','shorts'],
          'containsSyntheticMedia':False}
    access=token();print('OAuth channel:',own_channel(access))
    ensure_not_duplicate(access,meta['title'])
    video_id=upload_private(video,access,meta)
    print('PRIVATE upload completed; video ID:',video_id)
    try:
        when=schedule_public(video_id,access)
    except Exception:
        print('SCHEDULING FAILED. Uploaded video remains PRIVATE; inspect Studio. ID:',video_id)
        raise
    print('SCHEDULE REQUEST ACCEPTED:',when,'UTC. Verify in YouTube Studio; publication not guaranteed.')
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:
        print('FAILED:', str(e) if isinstance(e,RuntimeError) else type(e).__name__)
        sys.exit(1)
