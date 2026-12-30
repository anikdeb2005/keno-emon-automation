#!/usr/bin/env python3
"""Read-only OAuth/YouTube connection check. Never prints credentials or tokens."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def form_request(url, data):
    body = urllib.parse.urlencode(data).encode('ascii')
    req = urllib.request.Request(url, data=body, method='POST')
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def main():
    names = ('YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN')
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        print('FAIL: GitHub Actions Secrets অনুপস্থিত: ' + ', '.join(missing))
        return 1
    try:
        token = form_request('https://oauth2.googleapis.com/token', {
            'client_id': os.environ['YOUTUBE_CLIENT_ID'],
            'client_secret': os.environ['YOUTUBE_CLIENT_SECRET'],
            'refresh_token': os.environ['YOUTUBE_REFRESH_TOKEN'],
            'grant_type': 'refresh_token',
        })['access_token']
        req = urllib.request.Request(
            'https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true',
            headers={'Authorization': 'Bearer ' + token},
        )
        with urllib.request.urlopen(req, timeout=25) as response:
            channels = json.load(response).get('items', [])
        if not channels:
            print('FAIL: টোকেন কাজ করছে, কিন্তু অনুমোদিত YouTube চ্যানেল পাওয়া যায়নি।')
            return 1
        print('PASS: OAuth refresh এবং YouTube API read-only সংযোগ কাজ করছে।')
        print('অনুমোদিত চ্যানেল: ' + ', '.join(c['snippet']['title'] for c in channels))
        print('এই পরীক্ষা ভিডিও আপলোড/প্রকাশ/মন্তব্য করে না।')
        return 0
    except urllib.error.HTTPError as e:
        # Do not echo response body; it may contain credential-related detail.
        print('FAIL: OAuth/YouTube HTTP status ' + str(e.code) +
              '। Secret নাম, API enable এবং সঠিক চ্যানেলে consent পরীক্ষা করুন।')
        return 1
    except (urllib.error.URLError, KeyError, ValueError, TimeoutError) as e:
        print('FAIL: সংযোগ পরীক্ষা সফল হয়নি (' + type(e).__name__ + ')।')
        return 1


if __name__ == '__main__':
    sys.exit(main())
