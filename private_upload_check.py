#!/usr/bin/env python3
"""Explicitly authorized PRIVATE upload diagnostic. No scheduler or public promotion."""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = 'https://oauth2.googleapis.com/token'
API = 'https://www.googleapis.com/youtube/v3'


def request_json(url, *, method='GET', data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=35) as response:
        return json.load(response)


def access_token():
    required = ('YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN')
    if any(not os.environ.get(k) for k in required):
        raise RuntimeError('তিনটি YouTube OAuth Actions Secret পাওয়া যায়নি')
    data = urllib.parse.urlencode({
        'client_id': os.environ['YOUTUBE_CLIENT_ID'],
        'client_secret': os.environ['YOUTUBE_CLIENT_SECRET'],
        'refresh_token': os.environ['YOUTUBE_REFRESH_TOKEN'],
        'grant_type': 'refresh_token',
    }).encode()
    return request_json(TOKEN_URL, method='POST', data=data)['access_token']


def owned_channel(token):
    data = request_json(API + '/channels?part=snippet&mine=true',
                        headers={'Authorization': 'Bearer ' + token})
    items = data.get('items', [])
    if len(items) != 1:
        raise RuntimeError('ঠিক একটি অনুমোদিত চ্যানেল পাওয়া যায়নি; upload বন্ধ')
    return items[0]['snippet']['title']


def make_video(path):
    import imageio_ffmpeg
    exe = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [exe, '-hide_banner', '-loglevel', 'error', '-y',
           '-f', 'lavfi', '-i', 'color=c=0x16283a:s=320x568:r=10:d=3',
           '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono',
           '-t', '3', '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
           '-c:a', 'aac', '-movflags', '+faststart', str(path)]
    subprocess.run(cmd, check=True, timeout=60, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE)
    if not path.is_file() or path.stat().st_size < 1024:
        raise RuntimeError('বৈধ পরীক্ষামূলক MP4 তৈরি হয়নি')


def upload_private(token, path):
    size = path.stat().st_size
    meta = {'snippet': {'title': 'সংযোগ পরীক্ষা — PRIVATE',
                        'description': 'OAuth private upload diagnostic. No public release.',
                        'categoryId': '27', 'defaultLanguage': 'bn'},
            'status': {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False,
                       'containsSyntheticMedia': True}}
    start = urllib.request.Request(
        'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
        data=json.dumps(meta, ensure_ascii=False).encode(), method='POST',
        headers={'Authorization': 'Bearer ' + token,
                 'Content-Type': 'application/json; charset=UTF-8',
                 'X-Upload-Content-Type': 'video/mp4',
                 'X-Upload-Content-Length': str(size)})
    with urllib.request.urlopen(start, timeout=40) as response:
        location = response.headers.get('Location')
    if not location or urllib.parse.urlparse(location).hostname not in ('www.googleapis.com', 'youtube.googleapis.com') or not location.startswith('https://'):
        raise RuntimeError('বিশ্বস্ত resumable upload URL পাওয়া যায়নি')
    req = urllib.request.Request(location, data=path.read_bytes(), method='PUT',
                                 headers={'Authorization': 'Bearer ' + token,
                                          'Content-Type': 'video/mp4',
                                          'Content-Length': str(size)})
    with urllib.request.urlopen(req, timeout=120) as response:
        obj = json.load(response)
    if not obj.get('id') or obj.get('status', {}).get('privacyStatus') != 'private':
        raise RuntimeError('PRIVATE status নিশ্চিত হয়নি; YouTube Studio-তে পরীক্ষা করুন')
    return obj['id']


def main():
    if os.environ.get('CONFIRM_PRIVATE_UPLOAD') != 'YES_PRIVATE_UPLOAD':
        print('DRY RUN: কোনো ভিডিও আপলোড হয়নি। স্পষ্ট confirmation ছাড়া upload নিষিদ্ধ।')
        return 0
    try:
        token = access_token()
        channel = owned_channel(token)
        print('অনুমোদিত চ্যানেল:', channel)
        path = Path('private_test.mp4')
        make_video(path)
        video_id = upload_private(token, path)
        print('PRIVATE upload সফল। YouTube Studio → Content-এ "সংযোগ পরীক্ষা — PRIVATE" দেখুন।')
        print('Video ID:', video_id)
        return 0
    except urllib.error.HTTPError as e:
        print('FAIL: Google API HTTP', e.code, '(response body গোপন রাখা হয়েছে)')
    except Exception as e:
        print('FAIL:', type(e).__name__, str(e) if isinstance(e, RuntimeError) else 'বিস্তারিত গোপন রাখা হয়েছে')
    return 1


if __name__ == '__main__':
    sys.exit(main())
