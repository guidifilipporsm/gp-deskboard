#!/usr/bin/env python3
# Circuiti per la pagina CIRCUITO del display (16/12/2026): un file piccolo per circuito in circuiti/<uuid>.json.
# Gira DA SOLO su GitHub (.github/workflows/circuiti.yml), mai sul PC. Fonti, tutte pubbliche:
#   - elenco degli eventi (broadcast /events?seasonYear=, ~1 MB: per questo non lo chiede mai il display): misure,
#     curve, lato della pole (first_grid: 1 = destra, 2 = sinistra, verificato sui PDF), anni, disegno SVG;
#   - CircuitInformation.pdf dell'edizione piu' recente: record e top speed. Esce la domenica di gara: prima del
#     weekend vale quello dell'anno prima, che contiene gia' tutti i record fino a quel momento.
# Dal disegno si prendono i punti della pista e la posizione di traguardo, intermedi e long lap; linee ed etichette
# si rifanno qui, a misura fissa per il riquadro 252x164 del display. Il file contiene solo numeri e nomi.
#
# Robustezza: un circuito senza dati (nuovo, non ancora pubblicato) = avviso, nessun file, il display non mostra la
# pagina. Un circuito che NON torna (PDF cambiato, marcatori non trovati) = errore, resta il file vecchio, gli altri si
# fanno lo stesso e la corsa finisce rossa (GitHub manda la mail). Mai un numero inventato.
#
# Uso: python strumenti/genera_circuiti.py [--foto cartella]
import datetime, io, itertools, json, math, os, re, sys, time
import numpy as np
import requests
from pypdf import PdfReader
from svgelements import SVG, Path, Shape

QUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USCITA = os.path.join(QUI, 'circuiti')
BROADCAST = 'https://api.pulselive.motogp.com/motogp/v1'
PDF = 'https://resources.motogp.com/files/results/%d/%s/CircuitInformation.pdf'
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
           'Accept': 'application/json, text/plain, */*'}     # come quando.py della cattura (il WAF le accetta)
FORMATO = 1
W, H, PX = 252, 164, 13          # riquadro del disegno e altezza del font delle etichette (Condensed Bold)
LARGH, ALT = (17, 14, 14, 14), 14   # etichette FL, I1, I2, I3
NOMI = ('FL', 'I1', 'I2', 'I3')
MAX_PUNTI, MAX_PUNTI_LL = 240, 48   # limiti del firmware (src/circuito_dati.h)
CATEGORIE = ('MotoGP', 'Moto2', 'Moto3')
# Etichette messe a mano (Filippo): centro nelle coordinate del disegno, larghezza e altezza. Chiave = id della pista.
# Se un giorno il disegno cambia e li' coprirebbero la pista, si torna da soli alla disposizione automatica.
A_MANO = {'af57cc25-cf15-4f68-b775-ddaea8fec828': {'I3': (632.2, 445.6, 13, 12)}}   # Mugello: I3 dentro il ricciolo della 12

dist = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
class NonTorna(Exception): pass
class Manca(Exception): pass


def scarica(url, **kw):
    for k in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60, **kw)
            if r.status_code in (200, 403, 404): return r      # 403 = WAF o file assente: mai insistere
        except requests.RequestException as e:
            r = None; print(f'  {url}: {e}')
        time.sleep(20 * (k + 1))
    return r


# ---- Record dal PDF -----------------------------------------------------------------------------
def nome_breve(s):
    parti = s.split()
    i = next((k for k, p in enumerate(parti) if k and p == p.upper() and len(p) > 1), None)
    if i is None: raise NonTorna(f'nome del pilota non riconosciuto nel PDF: "{s}"')
    return f"{parti[0][0]}. {' '.join(parti[i:]).title()}"


def record_dal_pdf(dati):
    """pypdf in modo "layout": ogni riga tiene insieme record, anno, pilota e valore. Versione FISSA in circuiti.yml:
    pdftotext e' un programma diverso su Windows e su Linux e impaginava in modo diverso (16/12)."""
    t = '\n'.join(p.extract_text(extraction_mode='layout') for p in PdfReader(io.BytesIO(dati)).pages)
    t = t.split('CIRCUIT DATA')[0]      # sotto c'e' la tabella dell'edizione prima
    righe = {k: [] for k in ('All-Time Lap Record', 'Best Race Lap', 'Top Speed')}
    for l in t.splitlines():
        for k in righe:
            if k not in l: continue
            l = l.split(k, 1)[1]
            anno = re.search(r'(?<!\d)20\d\d(?!\d)', l)
            if not anno: raise NonTorna(f'PDF: {k} senza anno: "{l.strip()}"')
            l = l[:anno.start()] + ' ' + l[anno.end():]      # nel formato 2025 l'anno cade in mezzo al nome
            nome = re.match(r'\s*(\S.*?)\s*\(\w{3}\)', l)
            tempo, kmh = re.search(r"(\d)'(\d\d)\.(\d{3})", l), re.search(r'(\d{3}\.\d) Km/h', l)
            v = kmh and round(float(kmh[1]) * 10) if k == 'Top Speed' else tempo and int(tempo[1]) * 60000 + int(tempo[2]) * 1000 + int(tempo[3])
            if not nome or not v: raise NonTorna(f'PDF: {k} non letto: "{l.strip()}"')
            righe[k].append([nome_breve(nome[1]), int(anno[0]), v])
    giri, gare, vel = righe.values()
    if not len(giri) == len(gare) == len(vel) == 3:
        raise NonTorna(f'PDF diverso dal previsto: {len(giri)} giri, {len(gare)} gare, {len(vel)} velocita')
    r = {}
    for i, c in enumerate(CATEGORIE):
        if not 60000 < giri[i][2] <= gare[i][2] < 180000: raise NonTorna(f'PDF: tempi incoerenti {c} {giri[i]} {gare[i]}')
        if not 1800 < vel[i][2] < 4000: raise NonTorna(f'PDF: top speed {c} {vel[i]}')
        r[c] = {'giro': giri[i], 'gara': gare[i], 'velocita': vel[i]}
    if not vel[0][2] > vel[1][2] > vel[2][2]: raise NonTorna(f'PDF: top speed in ordine strano {vel}')
    return r


# ---- Disegno: pista, long lap, marcatori ----------------------------------------------------------
def colore(c):
    return None if c is None or c.value is None else '#%02x%02x%02x' % (c.red, c.green, c.blue)


def campiona(forma, n):
    p = Path(forma.d(transformed=True)) if not isinstance(forma, Path) else abs(forma)    # rettangoli ruotati: la rotazione va applicata
    lung = p.length(error=1e-3)
    return [(float(q.x), float(q.y)) for q in (p.point(i / n, error=1e-3) for i in range(n + 1))], lung


def tratti(forma):      # i pezzi separati (M ... Z) di un percorso
    return [Path(s) for s in Path(forma).as_subpaths()]


def mezzeria_anello(forma):
    """Pista disegnata come CONTORNO pieno (disegni nuovi, dal GP JPN 2026): bordo esterno e interno. La linea di mezzo
    e' il punto a meta' fra ogni punto di un bordo e il piu' vicino dell'altro."""
    s = sorted((campiona(x, 900) for x in tratti(forma)), key=lambda x: -x[1])
    if len(s) < 2: raise NonTorna('pista: contorno senza bordo interno')
    B = np.array(s[1][0]); r = []
    for q in s[0][0]:
        d = np.hypot(B[:, 0] - q[0], B[:, 1] - q[1]); i = d.argmin()
        if not 5 < d[i] < 16: continue         # angoli vivi: il punto dopo copre
        m = ((q[0] + B[i, 0]) / 2, (q[1] + B[i, 1]) / 2)
        if not r or dist(r[-1], m) > .5: r.append((float(m[0]), float(m[1])))
    if len(r) < 500: raise NonTorna(f'pista: mezzeria con solo {len(r)} punti')
    if max(dist(a, b) for a, b in zip(r, r[1:] + r[:1])) > 25: raise NonTorna('pista: mezzeria interrotta')
    return r


def mezzeria_striscia(forma):
    """Long lap come contorno pieno: un solo bordo chiuso. Si cerca il punto da cui piegarlo in due meta' che corrono
    vicine; la linea di mezzo sta fra l'una e l'altra."""
    q = np.array(campiona(tratti(forma)[0], 400)[0][:-1]); n = len(q); best = None
    for s in range(n // 2):
        u = np.arange(n // 2 + 1); a, b = q[(s + u) % n], q[(s - u) % n]; d = np.hypot(*(a - b).T).mean()
        if best is None or d < best[0]: best = (d, (a + b) / 2)
    if best[0] > 12: raise NonTorna(f'long lap: contorno non riconosciuto ({best[0]:.1f})')
    return [tuple(map(float, x)) for x in best[1]]


def leggi_svg(testo, destre, sinistre):
    pista = ll = None; etichette, trattini, curve, scacchi = [], [], [], []; altro = 0
    for e in SVG.parse(testo_file(testo), reify=True).elements():
        if not isinstance(e, Shape): continue
        st, fi = colore(e.stroke), colore(e.fill)
        if st == '#a0a0a0': pista = campiona(e, 900)[0]; continue
        if st == '#606060': ll = campiona(e, 300)[0]; continue
        if fi == '#a0a0a0': pista = mezzeria_anello(e); continue
        if fi == '#606060': ll = mezzeria_striscia(e); continue
        b = e.bbox()
        if not b: continue
        altro += 1
        c, w, h = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), b[2] - b[0], b[3] - b[1]
        if fi == '#444444': curve.append(c); continue
        if fi == '#c6c6c6': continue
        if fi == '#ff0000' and w > 30: etichette.append(c); continue
        if fi == '#fafafa': scacchi.append(c); continue
        if not 20 < math.hypot(w, h) < 95: continue
        q, _ = campiona(e, 60)                 # trattino: forma lunga e sottile, anche inclinata
        a, z = max(((x, y) for i, x in enumerate(q) for y in q[:i]), key=lambda t: dist(*t))
        area = abs(sum(q[i - 1][0] * q[i][1] - q[i][0] * q[i - 1][1] for i in range(len(q)))) / 2
        if 28 < dist(a, z) < 90 and area / dist(a, z) < 7: trattini.append((a, z))
    if pista and not altro:                    # solo la pista (Adelaide, 12/2026): si disegna senza marcatori
        if (sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pista, pista[1:])) > 0) != (destre > sinistre): pista = pista[::-1]
        return pista, [], [], []
    if not pista or not curve or not scacchi or not trattini: raise NonTorna('disegno senza pista, curve, traguardo o trattini')
    if dist(pista[0], pista[-1]) < 1: pista = pista[:-1]
    n = len(pista)
    vicino = lambda q: min(range(n), key=lambda i: dist(pista[i], q))
    def seg(p, a, b):
        u = max(0, min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / dist(a, b) ** 2))
        return dist(p, (a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])))
    # Senso di marcia: piu' curve a destra = orario. Controllo: i numeri delle curve devono avanzare lungo la pista
    area = sum(pista[i - 1][0] * pista[i][1] - pista[i][0] * pista[i - 1][1] for i in range(n))
    k = [vicino(c) for c in curve]
    avanti = sum(1 if 0 < (b - a) % n < n / 2 else -1 for a, b in zip(k, k[1:])) > 0
    gira = (area > 0) != (destre > sinistre) if destre != sinistre else not avanti
    if gira: pista = pista[::-1]
    if gira == avanti: print('  avviso: numeri delle curve in ordine diverso dal senso di marcia (vale quello delle curve dx/sx)')
    # Etichette -> trattino piu' vicino -> punto della pista. Scarto i residui nascosti di altri circuiti (doppioni)
    trovati = []
    for c in etichette:
        a, b = min(trattini, key=lambda t: min(dist(t[0], c), dist(t[1], c)))
        if min(dist(a, c), dist(b, c)) > 70: a = b = None
        i = min(range(n), key=lambda i: seg(pista[i], a, b)) if a else vicino(c)
        trovati.append((i, c, min(dist(c, s) for s in scacchi)))
    if not trovati: raise NonTorna('nessuna etichetta')
    if os.environ.get('SPIEGA'): print('  trovati', trovati, 'trattini', [tuple(map(lambda v: (round(v[0]), round(v[1])), t)) for t in trattini])
    fl = min(trovati, key=lambda x: x[2])
    altri = sorted((((x[0] - fl[0]) % n, x[1]) for x in trovati if abs(x[0] - fl[0]) > 5 ), key=lambda x: x[0])
    if len(altri) != 3: raise NonTorna(f'intermedi trovati: {len(altri)} invece di 3')
    pista = pista[fl[0]:] + pista[:fl[0]]
    return pista, ll or [], [0] + [x[0] for x in altri], [fl[1]] + [x[1] for x in altri]


def testo_file(t):
    import io
    return io.StringIO(t)


def semplifica(p, eps):      # Douglas-Peucker
    if len(p) < 3: return p
    a, b = p[0], p[-1]; L = dist(a, b)
    d = [abs((b[0] - a[0]) * (a[1] - q[1]) - (a[0] - q[0]) * (b[1] - a[1])) / L if L > 1e-6 else dist(a, q) for q in p[1:-1]]
    i = max(range(len(d)), key=d.__getitem__)
    return [a, b] if d[i] <= eps else semplifica(p[:i + 2], eps)[:-1] + semplifica(p[i + 1:], eps)


def disponi(pista, ll, idx, centri, a_mano):
    """Adatta la pista al riquadro e mette le etichette: si parte dalla direzione di quelle ufficiali e ci si sposta solo
    se coprirebbero la pista, un'altra etichetta, o se sembrerebbero di un altro tratto."""
    P, LL = np.array(pista), np.array(ll).reshape(-1, 2); n = len(P)
    A = np.vstack([P, LL]); mi, D = A.min(0), A.max(0) - A.min(0); best = None
    for pad in range(3, 25, 2):
        k = min((W - 2 * pad) / D[0], (H - 2 * pad) / D[1]); off = (np.array([W, H]) - D * k) / 2 - mi * k
        T, G = P * k + off, LL * k + off; occ = np.vstack([T, G]); tutti = []
        for m, i in enumerate(idx):
            q = T[i]; u = np.array(centri[m]) * k + off - q; au = math.atan2(u[1], u[0]); c = []
            spazio = lambda R: np.hypot(np.maximum(np.maximum(R[0] - occ[:, 0], 0), occ[:, 0] - R[2]),
                                        np.maximum(np.maximum(R[1] - occ[:, 1], 0), occ[:, 1] - R[3])).min()
            if NOMI[m] in a_mano:
                x, y, w, h = a_mano[NOMI[m]]; x, y = np.array([x, y]) * k + off; R = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                if spazio(R) >= 2.2: tutti.append([(0, R)]); continue
                if pad == 3: print(f'  avviso: {NOMI[m]} messa a mano coprirebbe la pista, posizione automatica')
            lontano = np.abs((np.arange(n) - i + n // 2) % n - n // 2) > n * .03
            for th in np.arange(24) * math.pi / 12:
                for r in range(11, 37, 2):
                    x, y = q[0] + r * math.cos(th), q[1] + r * math.sin(th); w = LARGH[m]
                    R = (x - w / 2, y - ALT / 2, x + w / 2, y + ALT / 2)
                    if R[0] < 0 or R[1] < 0 or R[2] > W or R[3] > H: continue
                    dm = spazio(R)
                    if dm < 2.2: continue
                    dv = abs((th - au + math.pi) % (2 * math.pi) - math.pi)
                    co = dv * 9 + (r - 11) * .9 + max(0, 4 - dm) * 3
                    s = q + np.linspace(0, 1, 14)[:, None] * (np.array([x, y]) - q)
                    if np.hypot(s[:, None, 0] - T[None, lontano, 0], s[:, None, 1] - T[None, lontano, 1]).min() < 2: co += 45
                    if lontano[np.hypot(T[:, 0] - x, T[:, 1] - y).argmin()]: co += 14
                    for j, i2 in enumerate(idx):
                        if j == m: continue
                        z = T[i2]
                        if R[0] - 5 < z[0] < R[2] + 5 and R[1] - 5 < z[1] < R[3] + 5: co += 60
                        if math.hypot(x - z[0], y - z[1]) < r: co += 25
                    c.append((co, R))
            tutti.append(sorted(c, key=lambda z: z[0])[:14])
        if any(not c for c in tutti): continue
        for comb in itertools.product(*tutti):
            co = sum(c[0] for c in comb) - k * (D[0] + D[1]) * .35
            if best and co >= best[0]: continue
            if any(a[1][0] < b[1][2] + 3 and a[1][2] > b[1][0] - 3 and a[1][1] < b[1][3] + 3 and a[1][3] > b[1][1] - 3
                   for a, b in itertools.combinations(comb, 2)): continue
            best = (co, T, G, [c[1] for c in comb])
    if not best: raise NonTorna('nessuna disposizione delle etichette')
    _, T, G, riq = best; segni = []
    for m, i in enumerate(idx):
        a, b = T[(i - 4) % n], T[(i + 4) % n]; L = math.hypot(*(b - a)); nx, ny = -(b - a)[1] / L * 5, (b - a)[0] / L * 5; q = T[i]
        # decimi di pixel: centro, meta' del trattino; pixel interi: angolo e misure della casella
        segni.append([round(q[0] * 10), round(q[1] * 10), round(nx * 10), round(ny * 10), round(riq[m][0]), round(riq[m][1]),
                      round(riq[m][2] - riq[m][0]), round(riq[m][3] - riq[m][1])])
    chiusa = [tuple(p) for p in T] + [tuple(T[0])]; met = len(chiusa) // 2
    for eps in (.15, .2, .3, .5):
        p = semplifica(chiusa[:met + 1], eps)[:-1] + semplifica(chiusa[met:], eps)[:-1]
        g = semplifica([tuple(x) for x in G], eps) if len(G) else []
        if len(p) <= MAX_PUNTI and len(g) <= MAX_PUNTI_LL: break
    else: raise NonTorna(f'troppi punti: {len(p)} e {len(g)}')
    piatta = lambda q: [round(v * 10) for x in q for v in x]
    return piatta(p), piatta(g), segni


# ---- Un circuito ------------------------------------------------------------------------------------
def intero(v): return int(v) if str(v or '').strip().isdigit() else 0


def circuito(c, uuid, sigla, edizioni):
    t = c.get('track') or {}; a = t.get('assets'); info = (a or {}).get('info') if isinstance(a, dict) else None
    mis = {k: intero(t.get(v)) for k, v in dict(lunghezza='lenght', larghezza='width', rettilineo='longest_straight',
                                               sx='left_corners', dx='right_corners').items()}
    if not info or not info.get('path') or not mis['lunghezza'] or not mis['dx'] + mis['sx']: raise Manca('misure o disegno non ancora pubblicati')
    if not (2000 < mis['lunghezza'] < 8000 and mis['dx'] + mis['sx'] < 40 and mis['rettilineo'] < 2500): raise NonTorna(f'misure strane {mis}')
    r = scarica(info['path'])
    if r is None or r.status_code != 200: raise NonTorna(f'disegno non scaricato ({r.status_code if r is not None else "rete"})')
    pista, ll, idx, centri = leggi_svg(r.text, mis['dx'], mis['sx'])
    p, g, segni = disponi(pista, ll, idx, centri, A_MANO.get(t.get('id'), {}))
    f = {'formato': FORMATO, 'id': uuid, 'sigla': sigla, 'nome': c.get('name') or '', **mis,
         'orario': mis['dx'] > mis['sx'], 'pole': {'1': 'D', '2': 'S'}.get(str(t.get('first_grid')), ''),
         'costruito': intero(c.get('constructed')), 'modificato': intero(c.get('modified')),
         'record_anno': 0, 'record': {}, 'pista': p, 'longlap': g, 'segni': segni}
    if f['modificato'] <= f['costruito']: f['modificato'] = 0
    for anno, sg in edizioni:       # dalla piu' recente: il primo PDF che c'e'
        r = scarica(PDF % (anno, sg))
        if r is None: raise NonTorna('PDF: rete')
        if r.status_code == 200 and r.content[:4] == b'%PDF':
            f['record'] = record_dal_pdf(r.content); f['record_anno'] = anno; break
    return f


def main():
    os.makedirs(USCITA, exist_ok=True); oggi = datetime.datetime.now(datetime.timezone.utc); anni = {}
    for anno in (oggi.year + 1, oggi.year, oggi.year - 1):
        r = scarica(f'{BROADCAST}/events', params={'seasonYear': anno})
        try: v = r.json() if r is not None and r.status_code == 200 else []
        except ValueError: v = []
        anni[anno] = [e for e in v if isinstance(e, dict) and e.get('kind') == 'GP' and (e.get('circuit') or {}).get('id')]
        print(f'{anno}: {len(anni[anno])} GP ({"rete" if r is None else r.status_code})')
        time.sleep(2)
    if not anni[oggi.year]: print('::error::nessun GP della stagione in corso: API non raggiungibile o cambiata'); return 1
    giri = {}                        # uuid -> (circuito piu' recente, sigla, edizioni gia' iniziate)
    for anno in sorted(anni, reverse=True):
        for e in anni[anno]:
            u = e['circuit']['id']     # id del BROADCAST, lo stesso che il display legge con l'evento
            if anno < oggi.year and u not in giri: continue     # non piu' in calendario
            x = giri.setdefault(u, (e['circuit'], e.get('shortname') or '', []))
            if str(e.get('date_start'))[:10] <= oggi.strftime('%Y-%m-%d'): x[2].append((anno, e.get('shortname')))
    errori = cambiati = 0
    for u, (c, sigla, ed) in giri.items():
        if not re.fullmatch(r'[0-9a-f-]{36}', u): print(f'::error::uuid non valido {u}'); errori += 1; continue
        try: f = circuito(c, u, sigla, ed)
        except Manca as x: print(f'::warning::{sigla} {c.get("name")}: {x}'); continue
        except Exception as x: print(f'::error::{sigla} {c.get("name")}: {type(x).__name__} {x} (resta il file di prima)'); errori += 1; continue
        testo = json.dumps(f, ensure_ascii=False, separators=(',', ':')) + '\n'; dove = os.path.join(USCITA, u + '.json')
        prima = open(dove, encoding='utf8').read() if os.path.exists(dove) else ''
        if prima != testo: open(dove, 'w', encoding='utf8', newline='\n').write(testo); cambiati += 1
        m = (f['record'].get('MotoGP') or {}).get('giro')
        print(f'{sigla}: {len(f["pista"]) // 2} punti, {len(testo.encode())} byte, record {f["record_anno"]} {m} {"CAMBIATO" if prima != testo else "uguale"}', flush=True)
        time.sleep(.5)
    print(f'{len(giri)} circuiti, {cambiati} file cambiati, {errori} errori')
    return 1 if errori else 0


if __name__ == '__main__': sys.exit(main())
