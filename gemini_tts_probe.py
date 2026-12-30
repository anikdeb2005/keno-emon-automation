#!/usr/bin/env python3
"""Probe unattended Bangla TTS; never calls YouTube or schedules a video.
Gemini 3.8 TTS API v1beta; one small narration sample only.
"""
import base64
import os
import sys
from pathlib import Path
import requests

MODEL='gemini-3.8-flash-lite-tts'
SAMPLE='লোহার একটি ছোট বল পানিতে ফেললে ডুবে যায়। অথচ বিশাল লোহার জাহাজ সমুদ্রে ভাসে। কেন এমন হয়? উত্তরটি জাহাজ কতটা পানি সরিয়ে দেয়, তার মধ্যে লুকিয়ে আছে।'

def synthesize(text, out='gemini_bn_voice_sample.wav', session=requests):
    key=os.environ.get('GEMINI_API_KEY')
    if not key:raise RuntimeError('GEMINI_API_KEY Secret নেই')
    body={'contents':[{'role':'user','parts':[{'text':text,
        'speech_metadata':{'style':'A natural deep male Bengali documentary narrator from Bangladesh. Warm, clear, restrained, expressive but not theatrical. Speak at a measured conversational pace.'}}]}],
        'generationConfig':{'responseModalities':['AUDIO'],
            'speechConfig':{'voiceConfig':{'voice':'Charon'}}}}
    url='https://generativelanguage.googleapis.com/v1beta/models/'+MODEL+':generateContent'
    r=session.post(url,headers={'x-goog-api-key':key},json=body,timeout=90)
    if r.status_code!=200:
        # Never print provider body or key (can contain sensitive details).
        raise RuntimeError('Gemini TTS HTTP '+str(r.status_code)+'; model availability/quota পরীক্ষা করুন')
    try:
        data=r.json()['candidates'][0]['content']['parts'][0]['inlineData']['data']
        audio=base64.b64decode(data,validate=True)
    except (KeyError,IndexError,ValueError) as e:
        raise RuntimeError('Gemini TTS audio response অসম্পূর্ণ') from e
    if len(audio)<1000 or audio[:4]!=b'RIFF' or audio[8:12]!=b'WAVE':
        raise RuntimeError('বৈধ WAV নয়; পরীক্ষাটি ব্যর্থ')
    Path(out).write_bytes(audio)
    return out

if __name__=='__main__':
    try:
        print('Generated Bangla TTS:',synthesize(SAMPLE))
    except Exception as e:
        print('FAILED:',str(e) if isinstance(e,RuntimeError) else type(e).__name__)
        sys.exit(1)
