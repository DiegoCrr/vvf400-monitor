import os, json, hashlib, re, logging, sys
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit
import requests
from bs4 import BeautifulSoup

STATE = Path(__file__).with_name('state.json')
SOURCES = [
 ('VVF', 'https://www.vigilfuoco.it/servizi-ai-cittadini/concorsi-pubblici/bando-di-concorso-pubblico-titoli-ed-esami-400-posti-nella-qualifica-di-vigile-del-fuoco-del-corpo', True),
 ('inPA', 'https://www.inpa.gov.it/bandi-e-avvisi/dettaglio-bando-avviso/?concorso_id=2f4e658e4c0341f6858a05935f4e5020', True),
 ('CONAPO - notizie', 'https://www.conapo.it/notizie', False),
 ('CONAPO - amministrazione', 'https://www.conapo.it/notizie/news-dallamministrazione', False),
 ('CONAPO - home', 'https://www.conapo.it/', False),
 ('USB VVF', 'https://vigilidelfuoco.usb.it/tutte-le-notizie/concorsi-vvf.html', False),
]
logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
session = requests.Session()
session.headers['User-Agent'] = 'VVF400 personal public notice monitor/2.0'

def norm(s): return ' '.join(s.split())
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def relevant(s):
    s = re.sub(r'[-_/]+', ' ', s.lower())
    return bool(re.search(r'\b400\b|vf2026 vvf400', s) and re.search(r'concor|vigil|\bvvf\b|vv\.?\s*f|\bposti\b', s))
def dedicated_ok(s):
    return bool(re.search(r'\b400\b', s) and re.search(r'vigil\w*\s+del\s+fuoco', s, re.I) and re.search(r'allegat|avvis|bando', s, re.I))
def canonical(url):
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc.lower(), p.path, p.query, ''))

def parse(html, base, dedicated):
    soup = BeautifulSoup(html, 'html.parser')
    main = soup.select_one('main, [role=main], #main-content') or soup
    for tag in main.select('script,style,nav,header,footer,aside,noscript,form'): tag.decompose()
    body = norm(main.get_text(' ', strip=True))
    if dedicated and not dedicated_ok(body):
        raise ValueError('Contenuto del concorso non riconosciuto')
    if not dedicated and len(body) < 300:
        raise ValueError('Pagina delle notizie incompleta')
    result = {}
    for a in main.select('a[href]'):
        title = norm(a.get_text(' ', strip=True) or a.get('title',''))
        href = canonical(urljoin(base, a['href']))
        if not title or urlsplit(href).scheme not in ('https','http') or href == canonical(base): continue
        if dedicated:
            if not re.search(r'\.pdf\b|allegat|avvis|decret|graduator|convoc|diario|esit|prove|scarica|commission|/download|/allegati|/sites/default/files/', title+' '+href, re.I): continue
        elif not relevant(title+' '+href): continue
        # No tracking fragments; duplicate titles for same URL use longest meaningful title.
        if href not in result or len(title) > len(result[href]): result[href] = title
    return result, digest(body) if dedicated else None

def fetch(url, dedicated):
    attempts = 2 if 'vigilfuoco.it' in url else 1

    for attempt in range(attempts):
        try:
            r = session.get(url, timeout=(20,40))
            r.raise_for_status()
            return parse(r.content, r.url, dedicated)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == attempts - 1:
                raise

def send(msg):
    token, chat = os.environ['BOT_TOKEN'], os.environ['CHAT_ID']
    try:
        r = session.post(f'https://api.telegram.org/bot{token}/sendMessage', json={'chat_id':chat,'text':msg[:4000],'link_preview_options':{'is_disabled':True}}, timeout=(8,20))
        if not r.ok or not r.json().get('ok'):
            desc = r.json().get('description', 'Errore sconosciuto')
            desc = desc.replace(token, '***').replace(chat, '***')
            raise RuntimeError(f'Telegram HTTP {r.status_code}: {desc}')
    except requests.RequestException:
        raise RuntimeError('Telegram: errore di connessione') from None

def save(state):
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True)+'\n', encoding='utf-8'); tmp.replace(STATE)

def check(state):
    sources = state.setdefault('sources', {})
    seen = state.setdefault('seen', {})
    good, bad = [], []
    for name, url, dedicated in SOURCES:
        previous = sources.setdefault(name, {'ready':False,'errors':0,'items':{},'page':None})
        try:
            items, page = fetch(url, dedicated)
        except Exception as exc:
            previous['errors'] += 1
            bad.append(name)
            logging.warning('%s: lettura fallita (%s)', name, type(exc).__name__)
            if previous['errors'] == 3: send(f'⚠️ VVF 400 | {name}\nTre controlli non riusciti. Verifica manualmente:\n{url}')
            save(state); continue
        old = previous['items']
        current = {digest(link):digest(title) for link,title in items.items()}
        if previous['ready']:
            notified = False
            for link, title in items.items():
                key, version = digest(link), digest(title)
                if key in old and old[key] == version: continue
                if seen.get(key) != version:
                    official = 'UFFICIALE' if dedicated else 'SINDACALE'
                    kind = 'Avviso modificato' if key in seen else 'Nuova pubblicazione'
                    send(f'🚒 VVF 400 | {official} | {name}\n{kind}\n{title}\n{link}')
                    seen[key] = version; old[key] = version; save(state); notified = True
            if dedicated and previous['page'] != page and not notified:
                send(f'🚒 VVF 400 | UFFICIALE | {name}\nPagina del concorso modificata. Controlla anche eventuali rimozioni/rettifiche:\n{url}')
        else:
            for key, version in current.items(): seen.setdefault(key,version)
        if previous['errors'] >= 3: send(f'✅ Monitoraggio ripristinato: {name}')
        previous.update(ready=True, errors=0, items=current, page=page)
        good.append(name); save(state)
        logging.info('%s: controllo riuscito (%d riferimenti)', name, len(items))
    return good, bad

def main():
    if not os.getenv('BOT_TOKEN') or not os.getenv('CHAT_ID'):
        raise SystemExit('Configura i secrets BOT_TOKEN e CHAT_ID')
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    first = not state.get('started')
    good, bad = check(state)
    if first or os.getenv('TEST_NOTIFICATION') == 'true':
        send('🚒 Monitor VVF 400 | '+('Prima verifica' if first else 'Test manuale')+'\nFonti lette: '+(', '.join(good) or 'nessuna')+'\nFonti non accessibili: '+(', '.join(bad) or 'nessuna')+'\nLe pubblicazioni già presenti al primo controllo non vengono reinviate.')
        state['started'] = True
    # Commit only non-secret hashes and weekly timestamp; avoids stale public schedule.
    state['week'] = datetime.now(timezone.utc).strftime('%G-W%V')
    save(state)
    if not good: raise SystemExit('Nessuna fonte leggibile: verificare i log')

if __name__ == '__main__': main()
