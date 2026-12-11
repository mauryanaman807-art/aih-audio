#!/usr/bin/env python3
"""AIH daily audio guard: refuse a mix that lost the approved recipe.

Checks, in order, on each final mp3 before upload:
  1. intro  - first 9.96 s matches lpg.mp3 intro (slide correlation)
  2. gap    - ~1 s of near silence right after the intro
  3. rate   - the voice body is at the approved 1.3x pace (post characters per voice second)
  4. gap    - ~1 s of near silence before the outro
  5. outro  - the tail matches lpg.mp3 from 227.575 s to the end
Exit 1 with a readable reason if any check fails.
"""
import subprocess, sys, os, wave, math
import numpy as np

LPG = 'https://mauryanaman807-art.github.io/aih-audio/audio/lpg.mp3'
INTRO_END = 9.96
OUTRO_START = 227.575
SR = 8000
CHARS_MIN, CHARS_MAX = 14.6, 17.5  # post characters per second of voice, calibrated on the approved 1.3x batch

def sh(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def decode(path, ss=None, t=None, sr=SR):
    out = '/tmp/_guard_%d.wav' % abs(hash((path, ss, t)))
    cmd = ['ffmpeg', '-y', '-loglevel', 'error']
    if ss is not None: cmd += ['-ss', str(ss)]
    cmd += ['-i', path]
    if t is not None: cmd += ['-t', str(t)]
    cmd += ['-ar', str(sr), '-ac', '1', out]
    sh(cmd)
    w = wave.open(out); n = w.getnframes()
    a = np.frombuffer(w.readframes(n), dtype='<i2').astype(np.float64); w.close()
    return a

def corr(a, b):
    n = min(len(a), len(b)); a = a[:n]; b = b[:n]
    da = np.sqrt((a*a).sum()); db = np.sqrt((b*b).sum())
    return float((a*b).sum()/(da*db)) if da and db else 0.0

def slide_corr(seg, ref, max_shift_s=0.6):
    """Best correlation allowing small encoder/alignment shifts."""
    step = SR // 100  # 10 ms
    best = -1.0
    for k in range(-int(max_shift_s*100), int(max_shift_s*100)+1, 2):
        s = k*step
        if s >= 0:
            a, b = seg[s:], ref
        else:
            a, b = seg, ref[-s:]
        best = max(best, corr(a, b))
    return best

def rms_env(a, frame=0.01):
    n = int(SR*frame)
    m = len(a)//n
    return np.sqrt((a[:m*n].reshape(m, n)**2).mean(axis=1))

def env_corr(a, b):
    ea, eb = rms_env(a), rms_env(b)
    n = min(len(ea), len(eb))
    return corr(ea[:n], eb[:n])

def nuclei_rate(a):
    env = rms_env(a)
    thr = env.max()*0.10
    peaks, last = 0, -10
    for i, v in enumerate(env):
        if v > thr and (i-last) >= 8:   # >=80 ms apart
            if i == 0 or env[i-1] <= v:
                peaks += 1; last = i
    dur = len(a)/SR
    return peaks/dur if dur else 0.0

def quiet_runs(a, rel=0.06, minlen=0.3):
    env = rms_env(a, 0.05)
    thr = env.max()*rel
    runs, start = [], None
    for i, v in enumerate(env):
        t = i*0.05
        if v < thr:
            if start is None: start = t
        else:
            if start is not None and t-start >= minlen: runs.append((start, t))
            start = None
    if start is not None and len(a)/SR-start >= minlen: runs.append((start, len(a)/SR))
    return runs

def post_chars(slug):
    import re as _re, html as _html
    fn = '/tmp/_guard_post_%s.html' % slug
    if not os.path.exists(fn):
        sh(['curl', '-sL', '-o', fn, 'https://www.realandspecial.blog/2026/12/%s.html' % slug])
    h = open(fn, encoding='utf-8', errors='replace').read()
    m = _re.search(r"id='article-body'[^>]*>", h)
    if not m: return None
    depth, start, end = 1, m.end(), None
    for t in _re.finditer(r"<(/?)div\b[^>]*>", h[start:]):
        depth += 1 if t.group(1) == '' else -1
        if depth == 0: end = start + t.start(); break
    frag = h[start:end or len(h)]
    frag = _re.sub(r'<(script|style).*?</\1>', ' ', frag, flags=_re.S|_re.I)
    frag = _re.sub(r'<img[^>]*>', ' ', frag, flags=_re.I)
    frag = _re.sub(r'</(p|div|li|h1|h2|h3|h4|blockquote|tr)>', '\n', frag, flags=_re.I)
    frag = _re.sub(r'<[^>]+>', ' ', frag)
    frag = _html.unescape(frag).replace('\u200c','').replace('\u200d','')
    lines = []
    for ln in frag.split('\n'):
        ln = _re.sub(r'\s+', ' ', ln).strip()
        if not ln: continue
        if _re.fullmatch(r'\(?\s*AI[- ]generated illustration\s*\)?\.?', ln, flags=_re.I): continue
        if _re.match(r'^(10-Second|Traffic Push|Teaser|WhatsApp Status|YouTube Community Post)', ln, flags=_re.I): break
        lines.append(ln)
    t = _re.search(r'<title>(.*?)</title>', h, flags=_re.S)
    title = _html.unescape(t.group(1)).split(' — ')[0].strip() if t else ''
    return len(title) + sum(len(x) for x in lines)

def check(path, intro_ref, outro_ref, slug=None):
    fails, notes = [], []
    a = decode(path)
    dur = len(a)/SR
    if dur < 30:
        return ['file is only %.1fs - not a full post' % dur], notes
    # 1 intro
    c = slide_corr(decode(path, 0, INTRO_END), intro_ref)
    notes.append('intro corr %.3f' % c)
    if c < 0.95: fails.append('intro missing or altered (corr %.2f)' % c)
    # 2 gap after intro
    seg = decode(path, INTRO_END, 2.0)
    gaps = quiet_runs(seg, minlen=0.4)
    notes.append('gap after intro %s' % (['%.2f-%.2f' % g for g in gaps][:1] or 'none'))
    if not gaps: fails.append('no ~1s gap after the intro')
    # 3 voice pace: post characters per second of voice
    voice = dur - INTRO_END - 1 - 1 - 10.956
    ch = post_chars(slug) if slug else None
    if ch:
        rate = ch/voice
        notes.append('pace %.1f chars/s over %.0fs voice (%d chars)' % (rate, voice, ch))
        if not (CHARS_MIN <= rate <= CHARS_MAX):
            fails.append('voice is not at the approved 1.3x pace (%.1f chars/s, expected %.1f-%.1f) - it is probably the raw speak tempo' % (rate, CHARS_MIN, CHARS_MAX))
    else:
        notes.append('pace not checked (no slug given)')
    # 4 gap before outro + 5 outro
    tail = decode(path, max(0, dur-13.0), 13.0)
    tgaps = quiet_runs(tail, minlen=0.4)
    notes.append('gap before outro %s' % (['%.2f-%.2f' % g for g in tgaps][-1:] or 'none'))
    if not tgaps: fails.append('no ~1s gap before the outro')
    c2 = env_corr(decode(path, max(0, dur-10.956), 10.956), outro_ref)
    notes.append('outro corr %.3f' % c2)
    if c2 < 0.95: fails.append('outro missing, truncated or replaced (corr %.2f)' % c2)
    return fails, notes

def main():
    args = sys.argv[1:]
    if not args:
        print('usage: guard.py <slug>:<final.mp3> [...]'); sys.exit(2)
    files = []
    for a in args:
        slug, path = (a.split(':', 1) if ':' in a else (None, a))
        files.append((slug, path))
    if not os.path.exists('/tmp/lpg.mp3'):
        sh(['curl', '-sL', '-o', '/tmp/lpg.mp3', LPG])
    intro_ref = decode('/tmp/lpg.mp3', 0, INTRO_END)
    outro_ref = decode('/tmp/lpg.mp3', OUTRO_START, None)
    bad = 0
    for slug, f in files:
        fails, notes = check(f, intro_ref, outro_ref, slug)
        status = 'PASS' if not fails else 'FAIL'
        print('%s %s | %s' % (status, os.path.basename(f), '; '.join(notes)))
        for x in fails:
            print('   - %s' % x)
        bad += 1 if fails else 0
    print('\n%d of %d file(s) failed the recipe guard' % (bad, len(files)))
    sys.exit(1 if bad else 0)

if __name__ == '__main__':
    main()
