import urllib.parse
import json, re, os, html, urllib.request
FEED = 'https://realandspecial.blogspot.com/feeds/posts/default?alt=json&max-results=150'
BASE = 'https://mauryanaman807-art.github.io/aih-audio'
APK = BASE + '/AIH-Audio.apk'
d = json.load(urllib.request.urlopen(urllib.request.Request(FEED, headers={'User-Agent': 'aih-gen'})))
os.makedirs('v', exist_ok=True)
TPL = open('v-template.html', encoding='utf8').read()
TPLA = open('v-template-audio.html', encoding='utf8').read()
ALIAS = {'2026/10/2026': '2026-oct-post82'}
n = 0
for e in d['feed'].get('entry', []):
    c = e['content']['$t']
    m = re.search(r'data-yt="([A-Za-z0-9_-]{11})"', c)
    link0 = next((l['href'] for l in e['link'] if l['rel'] == 'alternate'), '')
    sm = re.search(r'/([^/]+)\.html', link0)
    slug = sm.group(1) if sm else ''
    ym = re.search(r'/(\d{4})/(\d{2})/([^/]+)\.html', link0)
    if ym:
        slug = ALIAS.get(ym.group(1) + '/' + ym.group(2) + '/' + ym.group(3), slug)
    if not m:
        if slug and os.path.exists('audio/%s.mp3' % slug):
            vid = slug
            tpl = TPLA
        else:
            continue
    else:
        vid = m.group(1)
        tpl = TPL
    title = e['title']['$t']
    link = next((l['href'] for l in e['link'] if l['rel'] == 'alternate'), '')
    text = re.sub(r'<[^>]+>', ' ', c)
    text = re.sub(r'\s+', ' ', html.unescape(text)).strip()
    text = re.sub(r'^\(?\s*(AI[- ]generated[^)]*\)|Image[^)]*\))\s*','',text)
    desc = text[:150]
    page = (tpl.replace('{{SLUG}}', vid).replace('{{TITLE}}', html.escape(title)).replace('{{DESC}}', html.escape(desc))
            .replace('{{VID}}', vid).replace('{{LINK}}', html.escape(link)).replace('{{BASE}}', BASE)
            .replace('{{APK}}', APK).replace('{{LINKQ}}', urllib.parse.quote(link, safe='')))
    path = 'v/%s.html' % vid
    if not os.path.exists(path) or open(path, encoding='utf8').read() != page:
        open(path, 'w', encoding='utf8').write(page)
        n += 1
print('pages written', n)
