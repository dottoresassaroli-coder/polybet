#!/usr/bin/env python3
"""
scommesse.py
Segnali "smart money" da Polymarket (logica tipo Sigorum) tradotti in quota minima per SNAI.

Uso:
  python scommesse.py             aggiorna wallet (se vecchi), aggiorna esiti, mostra nuovi pick
  python scommesse.py wallet      forza il ricalcolo della lista dei wallet vincenti
  python scommesse.py risultati   aggiorna solo esiti e statistiche
  python scommesse.py diagnosi    salva risposte grezze delle API in diagnosi.json

Logica:
  1. Prende i migliori wallet "sports" della classifica Polymarket (PnL di sempre).
  2. Tiene solo quelli con molte posizioni chiuse, ROI positivo nel lungo periodo e ancora positivo di recente.
  3. Per ogni partita che inizia nelle prossime ore guarda chi tra questi wallet ha posizioni aperte.
  4. Se almeno N wallet vincenti stanno dalla stessa parte (e pochi dall'altra) genera un pick.
  5. Calcola la quota minima SNAI: gioca solo se SNAI paga almeno quella quota.
  6. Registra tutto in pick.csv e calcola gli esiti su carta (e reali, se inserisci la quota giocata).

Nessuna scommessa viene piazzata in automatico: il pick lo giochi tu, se la quota SNAI lo consente.
"""

import csv
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

try:
    import requests
except ImportError:
    print("Manca la libreria 'requests'. Installala con:  pip install requests")
    sys.exit(1)

import campionati

# ====================== CONFIGURAZIONE ======================

# Selezione wallet
REGOLE = "3"                 # versione del metodo: cambiarla fa ripartire il conteggio dei pick
N_CANDIDATI = 300            # quanti wallet prendere dalla classifica sports di sempre
N_CANDIDATI_MESE = 500       # quanti dalla classifica dell'ultimo mese
MAX_GIORNI_FERMO = 14        # esclude chi non scommette da piu di N giorni
MAX_QUOTA_LIVE = 0.25        # esclude chi piazza piu del 25% delle puntate a partita iniziata
MAX_QUOTA_DOPPI = 0.10       # esclude chi punta su entrambi i lati in piu del 10% dei mercati
MIN_PARTITE_CON_ORARIO = 30  # servono abbastanza partite con orario noto per giudicare lo stile
MIN_POSIZIONI = 80           # posizioni chiuse minime per considerare un wallet
MIN_COSTO_POSIZIONE = 10     # USD: ignora posizioni micro
MIN_ROI_LUNGO = 0.03         # ROI minimo sulle ultime 500 posizioni chiuse (3%)
N_RECENTI = 150              # finestra "recente"
MIN_ROI_RECENTE = 0.0        # ROI minimo sulle ultime N_RECENTI posizioni
GIORNI_VALIDITA_WALLET = 7   # ricalcola la lista ogni N giorni

# Segnale
FINESTRA_ORE = 36            # partite che iniziano entro N ore
MIN_ELITE_STESSA_PARTE = 3   # wallet vincenti minimi dalla stessa parte
MIN_CONSENSO = 0.75          # quota di wallet vincenti dalla stessa parte (sul totale presenti nel mercato)
MIN_USD_PER_WALLET = 20      # valore minimo della posizione per contare un wallet
PREZZO_MIN = 0.20            # esclude longshot estremi
PREZZO_MAX = 0.65            # esclude favoriti forti (sui dati Sigorum erano in pareggio)
SOLO_MONEYLINE = True        # solo mercati vincente partita

# SNAI
MARGINE_SICUREZZA = 0.03     # quota minima = quota equa x (1 + margine)
PUNTATA_FISSA_EURO = 5       # puntata suggerita, sempre fissa
MAX_PICK_PER_RUN = 10

# Regola di stop
PICK_PER_GIUDIZIO = 100      # pick chiusi con CLV dopo cui si decide
CLV_STOP = 0.5               # centesimi: sotto, il metodo non ha vantaggio
CLV_BUONO = 1.5              # centesimi: sopra, segnale positivo

# Tecnico
DATA_API = "https://data-api.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"
PAUSA_TRA_CHIAMATE = 0.25
LETTURE_PARALLELE = 3
CARTELLA = os.path.dirname(os.path.abspath(__file__))
FILE_WALLET = os.path.join(CARTELLA, "wallet_vincenti.json")
FILE_PICK = os.path.join(CARTELLA, "pick.csv")
FILE_DIAGNOSI = os.path.join(CARTELLA, "diagnosi.json")

COLONNE = [
    "id", "creato_utc", "inizio_utc", "evento", "mercato", "esito_polymarket",
    "giocata_snai", "prezzo_pm", "quota_equa", "quota_min_snai",
    "elite_stessa_parte", "elite_altra_parte", "usd_elite",
    "condition_id", "outcome_index", "stato", "pnl_carta_unita",
    "quota_snai_giocata", "puntata_euro", "pnl_reale_euro",
    "sport", "paese", "campionato", "regole", "token", "prezzo_chiusura",
]

# ====================== HTTP ======================

sessione = requests.Session()
sessione.headers.update({"User-Agent": "personal-research-script/1.0", "Accept-Encoding": "gzip"})


class ErroreConnessione(Exception):
    pass


def get(url, params=None, tentativi=4):
    ultimo = None
    for i in range(tentativi):
        try:
            r = sessione.get(url, params=params, timeout=25)
        except requests.exceptions.RequestException as e:
            ultimo = e
            time.sleep(2 * (i + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            ultimo = f"HTTP {r.status_code}"
            time.sleep(4 * (i + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code} su {r.url}\n{r.text[:300]}")
        time.sleep(PAUSA_TRA_CHIAMATE)
        return r.json()
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    raise ErroreConnessione(f"Non riesco a raggiungere {host} ({ultimo}).")


def righe(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        d = payload.get("data")
        if isinstance(d, list):
            return d
    return []


def cursore(payload):
    if isinstance(payload, dict):
        return (payload.get("pagination") or {}).get("next_cursor")
    return None


def campo(d, *chiavi, default=None):
    for k in chiavi:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return default


def num(x):
    if isinstance(x, str):
        x = x.strip().replace(",", ".")
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def lista_json(x):
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        try:
            v = json.loads(x)
            return v if isinstance(v, list) else []
        except ValueError:
            return []
    return []


def parse_dt(s):
    if not s:
        return None
    s = str(s).strip().replace(" ", "T", 1)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.search(r"[+-]\d\d$", s):
        s += ":00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def ora():
    return datetime.now(timezone.utc)


# ====================== 1. WALLET VINCENTI ======================

def indirizzo(r):
    a = campo(r, "proxy_wallet", "proxyWallet", "user_id", "userId", "address", "user", "wallet")
    a = str(a or "").lower()
    return a if a.startswith("0x") else None


def classifica_sports():
    """Candidati: i migliori di sempre piu i migliori dell'ultimo mese, senza doppioni."""
    out = {}
    for periodo, quanti in (("all", N_CANDIDATI), ("month", N_CANDIDATI_MESE)):
        p = get(f"{DATA_API}/v2/leaderboard", {"time_period": periodo, "category": "sports",
                                               "sort_by": "PNL", "limit": quanti})
        for r in righe(p):
            addr = indirizzo(r)
            if addr:
                out.setdefault(addr, r)
    return list(out.items())


def costo_e_pnl(pos):
    pnl = num(campo(pos, "total_pnl", "totalPnl", "realized_pnl", "realizedPnl", "cash_pnl", "cashPnl"))
    costo = num(campo(pos, "entry_cost_usdc", "entryCostUsdc", "initial_value", "initialValue",
                      "total_bought_usdc", "totalBoughtUsdc"))
    if costo <= 0:
        q = num(campo(pos, "total_size", "totalSize", "total_bought", "totalBought", "size", "tokens", "amount"))
        pm = num(campo(pos, "avg_price", "avgPrice", "entry_avg_price_usdc"))
        costo = q * pm
    return costo, pnl


def posizioni_concluse(addr):
    """Ultime 500 posizioni concluse, perdite comprese.

    Le scommesse perse spesso non vengono mai riscattate: per Polymarket restano "OPEN"
    (redeemable, prezzo 0). Guardando solo le "CLOSED" quasi tutti sembrerebbero vincenti.
    """
    unite, taglio = {}, 0
    for stato in ("CLOSED", "OPEN"):
        r = righe(get(f"{DATA_API}/v2/positions", {"user": addr, "status": stato, "limit": 500,
                                                   "sort_by": "TIMESTAMP", "sort_direction": "DESC"}))
        if len(r) >= 500:
            # lista troncata: prima di questa data manca una parte delle posizioni
            taglio = max(taglio, min(num(x.get("last_event_at")) for x in r))
        for x in r:
            if stato == "CLOSED" or x.get("redeemable"):
                unite[x.get("token_id")] = x
    pos = [x for x in unite.values() if num(x.get("last_event_at")) >= taglio]
    pos.sort(key=lambda x: num(x.get("last_event_at")), reverse=True)
    return pos[:500]


def valuta_wallet(addr):
    pos = posizioni_concluse(addr)
    validi = [cp for cp in map(costo_e_pnl, pos) if cp[0] >= MIN_COSTO_POSIZIONE]
    ultima = max((num(x.get("last_event_at")) for x in pos), default=0)
    info = {"posizioni_lette": len(pos), "posizioni_valide": len(validi),
            "giorni_fermo": (time.time() - ultima) / 86400,
            "puntate": [(x.get("condition_id"), x.get("outcome_index"), num(x.get("first_entry_at")))
                        for x in pos if x.get("condition_id")]}
    if len(validi) < MIN_POSIZIONI:
        return None, info
    costo = sum(c for c, _ in validi)
    pnl = sum(x for _, x in validi)
    rec = validi[:N_RECENTI]
    costo_r = sum(c for c, _ in rec)
    pnl_r = sum(x for _, x in rec)
    stats = {
        "n": len(validi),
        "roi": round(pnl / costo, 4) if costo else 0,
        "roi_recente": round(pnl_r / costo_r, 4) if costo_r else 0,
        "win_rate": round(sum(1 for _, x in validi if x > 0) / len(validi), 3),
        "pnl_usd": round(pnl),
    }
    return stats, info


def valuta_protetto(addr):
    try:
        return valuta_wallet(addr)
    except (ErroreConnessione, RuntimeError) as e:
        return e


def aggiorna_wallet():
    cands = classifica_sports()
    if not cands:
        print("Classifica vuota. Lancia 'python scommesse.py diagnosi' e mandami diagnosi.json.")
        sys.exit(1)
    print(f"Ricalcolo wallet vincenti: analizzo {len(cands)} candidati, servono alcuni minuti...")
    elite, scartati, fermi, senza_campi = {}, 0, 0, 0
    puntate = {}
    non_letti, errori_di_fila = 0, 0
    esecutore = ThreadPoolExecutor(LETTURE_PARALLELE)
    try:
        esiti = esecutore.map(valuta_protetto, [a for a, _ in cands])
        for i, ((addr, r), esito) in enumerate(zip(cands, esiti), 1):
            if isinstance(esito, Exception):
                # un guasto temporaneo non deve far perdere tutto il lavoro; se insiste, ci si ferma
                non_letti += 1
                errori_di_fila += 1
                if errori_di_fila >= 5:
                    raise esito
                print(f"  salto {addr[:10]}: {esito}")
                continue
            errori_di_fila = 0
            stats, info = esito
            if info["posizioni_lette"] > 0 and info["posizioni_valide"] == 0:
                senza_campi += 1
            if not (stats and stats["roi"] >= MIN_ROI_LUNGO and stats["roi_recente"] > MIN_ROI_RECENTE):
                scartati += 1
            elif info["giorni_fermo"] > MAX_GIORNI_FERMO:
                fermi += 1
            else:
                stats["nome"] = campo(r, "user_name", "userName", "name", "pseudonym", default="")
                elite[addr] = stats
                puntate[addr] = info["puntate"]
            if i % 50 == 0:
                print(f"  {i}/{len(cands)} analizzati, {len(elite)} promossi")
            if i == 20 and senza_campi >= 15:
                print("Le posizioni non hanno i campi attesi (costo/PnL). "
                      "Lancia 'python scommesse.py diagnosi' e mandami diagnosi.json.")
                sys.exit(1)
    finally:
        esecutore.shutdown(wait=False, cancel_futures=True)
    elite, non_tipster = solo_tipster(elite, puntate)
    with open(FILE_WALLET, "w", encoding="utf-8") as f:
        json.dump({"aggiornato": ora().isoformat(), "regole": REGOLE, "wallet": elite}, f, indent=1)
    print(f"Wallet vincenti: {len(elite)} (scartati {scartati}, bravi ma fermi {fermi}, "
          f"scommesse live o su entrambi i lati {non_tipster}). "
          f"Salvati in {os.path.basename(FILE_WALLET)}")
    if non_letti:
        print(f"Attenzione: {non_letti} wallet non letti per errori di rete. "
              "Per riprovare: python scommesse.py wallet")
    return elite


def orari_partite(conds):
    """Ora di inizio (timestamp) dei mercati sportivi, letta da Gamma a gruppi di 50."""
    conds = sorted(set(conds))

    def lotto(cs):
        out = {}
        for m in righe(get(f"{GAMMA_API}/markets", {"condition_ids": cs, "closed": "true", "limit": 100})):
            ev = (m.get("events") or [{}])[0]
            inizio = parse_dt(m.get("gameStartTime") or ev.get("startTime"))
            if inizio and m.get("gameStartTime"):
                out[m.get("conditionId")] = inizio.timestamp()
        return out

    orari = {}
    with ThreadPoolExecutor(LETTURE_PARALLELE) as ex:
        for r in ex.map(lotto, [conds[i:i + 50] for i in range(0, len(conds), 50)]):
            orari.update(r)
    return orari


def solo_tipster(elite, puntate):
    """Tiene chi scommette prima della partita e da una parte sola, come un tipster.

    Chi gioca soprattutto live, o compra entrambi i lati per guadagnare sul movimento del prezzo,
    possiede le squadre per motivi che non sono una previsione del risultato.
    """
    print(f"Controllo lo stile di gioco di {len(elite)} scommettitori...")
    orari = orari_partite(c for v in puntate.values() for c, _, _ in v)
    tenuti, esclusi = {}, 0
    for addr, stats in elite.items():
        lati, prima, dopo = {}, 0, 0
        for c, idx, entrata in puntate.get(addr, []):
            lati.setdefault(c, set()).add(idx)
            if c in orari and entrata:
                if entrata >= orari[c]:
                    dopo += 1
                else:
                    prima += 1
        doppi = sum(len(v) > 1 for v in lati.values()) / len(lati) if lati else 1
        live = dopo / (prima + dopo) if prima + dopo else 1
        stats["quota_live"], stats["quota_doppi"] = round(live, 3), round(doppi, 3)
        if prima + dopo >= MIN_PARTITE_CON_ORARIO and live <= MAX_QUOTA_LIVE and doppi <= MAX_QUOTA_DOPPI:
            tenuti[addr] = stats
        else:
            esclusi += 1
    return tenuti, esclusi


def carica_wallet(forza=False):
    if not forza and os.path.exists(FILE_WALLET):
        with open(FILE_WALLET, encoding="utf-8") as f:
            d = json.load(f)
        agg = parse_dt(d.get("aggiornato"))
        if agg and ora() - agg < timedelta(days=GIORNI_VALIDITA_WALLET) and d.get("wallet") \
                and d.get("regole") == REGOLE:
            return d["wallet"]
    return aggiorna_wallet()


# ====================== 2. PARTITE IN ARRIVO ======================

def mercati_in_arrivo():
    adesso = ora()
    limite = adesso + timedelta(hours=FINESTRA_ORE)
    mercati, cur = {}, None
    for _ in range(100):  # l'API da' al massimo 100 eventi per pagina
        params = {"tag_slug": "sports", "closed": "false", "limit": 100,
                  "end_date_min": adesso.isoformat(),
                  "end_date_max": (limite + timedelta(days=3)).isoformat()}
        if cur:
            params["after_cursor"] = cur
        p = get(f"{GAMMA_API}/events/keyset", params)
        eventi = p.get("events") or []
        if not eventi:
            break
        for ev in eventi:
            descrizione = campionati.descrivi(ev)
            for m in ev.get("markets") or []:
                if m.get("closed"):
                    continue
                tipo = str(m.get("sportsMarketType") or "").lower()
                if SOLO_MONEYLINE and tipo and tipo != "moneyline":
                    continue
                inizio = parse_dt(campo(m, "gameStartTime") or campo(ev, "startTime", "gameStartTime"))
                if not inizio or not (adesso < inizio <= limite):
                    continue
                cond = campo(m, "conditionId", "condition_id")
                esiti = lista_json(m.get("outcomes"))
                prezzi = [num(x) for x in lista_json(m.get("outcomePrices"))]
                token = [str(t) for t in lista_json(m.get("clobTokenIds"))]
                if not cond or len(esiti) != 2 or len(prezzi) != 2:
                    continue
                mercati[cond] = {
                    "evento": ev.get("title") or "", "domanda": m.get("question") or "",
                    "esiti": esiti, "prezzi": prezzi, "token": token, "inizio": inizio,
                    "event_id": str(ev.get("id") or ev.get("slug") or cond),
                    **descrizione,
                }
        cur = p.get("next_cursor")
        if not cur:
            break
    return mercati


# ====================== 3. CONSENSO DEI WALLET VINCENTI ======================

def posizioni_elite(mercati, elite):
    tok2 = {}
    for cond, m in mercati.items():
        for idx, t in enumerate(m["token"]):
            tok2[t] = (cond, idx)
    presenze = {c: {0: {}, 1: {}} for c in mercati}
    conds = list(mercati)
    for i in range(0, len(conds), 5):
        lotto = conds[i:i + 5]
        p = get(f"{DATA_API}/v2/holders", {"condition": ",".join(lotto), "limit": 1000})
        for g in righe(p):
            lista = g.get("holders") if isinstance(g.get("holders"), list) else [g]
            tok = str(campo(g, "token_id", "token", "tokenId", "asset", default=""))
            for h in lista:
                addr = str(campo(h, "proxy_wallet", "proxyWallet", "address", default="")).lower()
                if addr not in elite:
                    continue
                cond, idx = tok2.get(tok, (None, None))
                if cond is None:
                    t2 = str(campo(h, "token_id", "asset", default=""))
                    cond, idx = tok2.get(t2, (None, None))
                if cond is None:
                    cond = campo(h, "condition_id", "conditionId")
                    idx = campo(h, "outcome_index", "outcomeIndex")
                if cond not in presenze or idx not in (0, 1):
                    continue
                qta = num(campo(h, "amount", "size", "balance", "tokens"))
                presenze[cond][int(idx)][addr] = presenze[cond][int(idx)].get(addr, 0) + qta
    return presenze


def giocata_snai(m, idx):
    esito = str(m["esiti"][idx])
    q = m["domanda"]
    if esito.lower() in ("yes", "no"):
        si = esito.lower() == "yes"
        if "draw" in q.lower():
            return "Pareggio (X)" if si else "Doppia chance 12 (no pareggio)"
        mt = re.search(r"[Ww]ill (.+?) win", q)
        squadra = mt.group(1) if mt else q
        return f"Vittoria {squadra}" if si else f"Doppia chance contro {squadra}"
    return f"Vince {esito}"


def spiega_giocata(r):
    """Segno da cercare sul sito, es. '1X: Majadahonda vince o pareggia'. Vuoto se non e calcio 1X2."""
    esito = str(r.get("esito_polymarket") or "").lower()
    squadre = re.split(r"\s+vs\.?\s+", str(r.get("evento") or ""))
    if not str(r.get("sport") or "").startswith("Calcio") or esito not in ("yes", "no") or len(squadre) != 2:
        return ""
    casa, ospite = (x.strip() for x in squadre)   # nel calcio Polymarket scrive prima chi gioca in casa
    q, si = str(r.get("mercato") or ""), esito == "yes"
    if "draw" in q.lower():
        return "X: pareggio" if si else "12: vince una delle due, niente pareggio"
    mt = re.search(r"[Ww]ill (.+?) win", q)
    squadra = mt.group(1).strip() if mt else ""
    if squadra == casa:
        return f"1: vince {casa}" if si else f"X2: {ospite} vince o pareggia"
    if squadra == ospite:
        return f"2: vince {ospite}" if si else f"1X: {casa} vince o pareggia"
    return ""


def genera_pick(mercati, presenze):
    migliori = {}
    for cond, m in mercati.items():
        lati = {}
        for idx in (0, 1):
            prezzo = m["prezzi"][idx]
            lati[idx] = {a: q for a, q in presenze[cond][idx].items() if q * prezzo >= MIN_USD_PER_WALLET}
        doppi = set(lati[0]) & set(lati[1])
        for idx in (0, 1):
            for a in doppi:
                lati[idx].pop(a, None)
        tot = len(lati[0]) + len(lati[1])
        for idx in (0, 1):
            n = len(lati[idx])
            prezzo = m["prezzi"][idx]
            if n < MIN_ELITE_STESSA_PARTE or tot == 0 or n / tot < MIN_CONSENSO:
                continue
            if not (PREZZO_MIN <= prezzo <= PREZZO_MAX):
                continue
            quota_equa = 1 / prezzo
            pk = {
                "id": f"{cond}:{idx}",
                "creato_utc": ora().strftime("%Y-%m-%d %H:%M"),
                "inizio_utc": m["inizio"].strftime("%Y-%m-%d %H:%M"),
                "evento": m["evento"], "mercato": m["domanda"],
                "esito_polymarket": m["esiti"][idx], "giocata_snai": giocata_snai(m, idx),
                "prezzo_pm": round(prezzo, 3), "quota_equa": round(quota_equa, 2),
                "quota_min_snai": round(quota_equa * (1 + MARGINE_SICUREZZA), 2),
                "elite_stessa_parte": n, "elite_altra_parte": tot - n,
                "usd_elite": round(sum(q * prezzo for q in lati[idx].values())),
                "condition_id": cond, "outcome_index": idx, "stato": "aperto",
                "token": m["token"][idx] if len(m["token"]) == 2 else "", "prezzo_chiusura": "",
                "pnl_carta_unita": "", "quota_snai_giocata": "", "puntata_euro": "", "pnl_reale_euro": "",
                "sport": m["sport"], "paese": m["paese"], "campionato": m["campionato"],
                "regole": REGOLE,
            }
            ev = m["event_id"]
            att = migliori.get(ev)
            if not att or (pk["elite_stessa_parte"], pk["usd_elite"]) > (att["elite_stessa_parte"], att["usd_elite"]):
                migliori[ev] = pk
    lista = sorted(migliori.values(), key=lambda x: (-x["elite_stessa_parte"], -x["usd_elite"]))
    return sorted(lista[:MAX_PICK_PER_RUN], key=lambda x: x["inizio_utc"])


# ====================== 4. REGISTRO ED ESITI ======================

def leggi_registro():
    if not os.path.exists(FILE_PICK):
        return []
    with open(FILE_PICK, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    for r in rows:
        r["regole"] = r.get("regole") or "1"
    return rows


def scrivi_registro(rows):
    with open(FILE_PICK, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLONNE, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (str(v).replace(".", ",") if isinstance(v, float) else v) for k, v in r.items()})


def prezzi_finali(conds):
    finali = {}
    for i in range(0, len(conds), 10):
        lotto = conds[i:i + 10]
        try:
            p = get(f"{DATA_API}/v2/tokens", {"condition": ",".join(lotto)})
            for t in righe(p):
                c = campo(t, "condition_id", "conditionId")
                idx = campo(t, "outcome_index", "outcomeIndex")
                if c is None or idx is None:
                    continue
                if t.get("resolved") and campo(t, "final_price") is not None:
                    finali[(c, int(idx))] = num(t["final_price"])
        except RuntimeError:
            pass
        mancanti = [c for c in lotto if (c, 0) not in finali]
        if mancanti:
            p = get(f"{GAMMA_API}/markets", {"condition_ids": mancanti, "limit": 50})
            for m in righe(p):
                c = campo(m, "conditionId")
                pr = [num(x) for x in lista_json(m.get("outcomePrices"))]
                if m.get("closed") and len(pr) == 2 and max(pr) >= 0.99:
                    finali[(c, 0)], finali[(c, 1)] = pr[0], pr[1]
    return finali


def prezzo_chiusura(r):
    """Prezzo dello stesso esito un minuto prima dell'inizio: serve a misurare il CLV."""
    try:
        token = r.get("token")
        if not token:
            m = []
            for chiuso in ("true", "false"):
                m += [x for x in righe(get(f"{GAMMA_API}/markets", {"condition_ids": [r["condition_id"]],
                                                                       "closed": chiuso}))
                      if x.get("conditionId") == r["condition_id"]]
            token = lista_json(m[0].get("clobTokenIds"))[int(r["outcome_index"])] if m else ""
            r["token"] = token
        inizio = parse_dt(r["inizio_utc"]).timestamp() - 60
        d = righe(get(f"{DATA_API}/v2/prices-history", {"token_id": token, "start": int(inizio - 6 * 3600),
                                                         "end": int(inizio), "bucket_seconds": 300, "limit": 1000}))
        # i punti con resolution_seconds 0 sono istantanee aggiunte in coda (anche il prezzo finale): si scartano
        d = sorted((x for x in d if x.get("timestamp", 0) <= inizio and x.get("resolution_seconds")),
                   key=lambda x: x["timestamp"])
        return num(d[-1]["price"]) if d else None
    except (ErroreConnessione, RuntimeError, IndexError, ValueError, AttributeError):
        return None


def clv(chiusi):
    """CLV medio in centesimi e conteggi a favore / contro."""
    d = [num(r["prezzo_chiusura"]) - num(r["prezzo_pm"]) for r in chiusi if r.get("prezzo_chiusura") not in ("", None)]
    if not d:
        return None
    return {"n": len(d), "medio": 100 * sum(d) / len(d),
            "favore": sum(x > 0.005 for x in d), "contro": sum(x < -0.005 for x in d)}


def aggiorna_esiti(rows):
    soglia = ora() - timedelta(hours=3)
    aperti = [r for r in rows if r["stato"] == "aperto" and (parse_dt(r["inizio_utc"]) or ora()) < soglia]
    if aperti:
        finali = prezzi_finali(sorted({r["condition_id"] for r in aperti}))
        for r in aperti:
            fp = finali.get((r["condition_id"], int(r["outcome_index"])))
            if fp is None:
                continue
            prezzo = num(r["prezzo_pm"])
            if fp >= 0.99:
                r["stato"], r["pnl_carta_unita"] = "vinto", round(1 / prezzo - 1, 4)
            elif fp <= 0.01:
                r["stato"], r["pnl_carta_unita"] = "perso", -1
            else:
                r["stato"], r["pnl_carta_unita"] = "annullato", 0
    for r in rows:
        if not r.get("prezzo_chiusura") and (parse_dt(r["inizio_utc"]) or ora()) < ora() - timedelta(minutes=5):
            p = prezzo_chiusura(r)
            if p is not None:
                r["prezzo_chiusura"] = round(p, 4)
    for r in rows:
        q, s = num(r.get("quota_snai_giocata")), num(r.get("puntata_euro"))
        if q > 1 and s > 0 and r["stato"] in ("vinto", "perso", "annullato"):
            r["pnl_reale_euro"] = round(s * (q - 1), 2) if r["stato"] == "vinto" else (
                -s if r["stato"] == "perso" else 0)
    return rows


def statistiche(rows):
    chiusi = [r for r in rows if r["stato"] in ("vinto", "perso") and r["regole"] == REGOLE]
    print("\n=== STATISTICHE ===")
    if not chiusi:
        print("Nessun pick chiuso ancora.")
        return
    n = len(chiusi)
    v = sum(1 for r in chiusi if r["stato"] == "vinto")
    pnl = sum(num(r["pnl_carta_unita"]) for r in chiusi)
    print(f"Su carta (prezzi Polymarket, 1 unita a pick): {n} chiusi, {v} vinti ({v / n:.0%}), ROI {pnl / n:+.1%}")
    for nome, lo, hi in (("prezzo < 0.40", 0, 0.40), ("0.40-0.55", 0.40, 0.55), ("> 0.55", 0.55, 1)):
        g = [r for r in chiusi if lo <= num(r["prezzo_pm"]) < hi]
        if g:
            print(f"  {nome}: {len(g)} pick, ROI {sum(num(r['pnl_carta_unita']) for r in g) / len(g):+.1%}")
    giocati = [r for r in chiusi if r.get("pnl_reale_euro") not in ("", None)]
    if giocati:
        st = sum(num(r["puntata_euro"]) for r in giocati)
        pr = sum(num(r["pnl_reale_euro"]) for r in giocati)
        print(f"Reale su SNAI: {len(giocati)} giocate, puntato {st:.0f} euro, risultato {pr:+.2f} euro (ROI {pr / st:+.1%})")
    c = clv(chiusi)
    if c:
        print(f"CLV (prezzo all'inizio meno prezzo del pick): {c['medio']:+.2f} centesimi in media, "
              f"{c['favore']} a favore, {c['contro']} contro")
    print(giudizio(chiusi))


def giudizio(chiusi):
    """Regola di stop: dopo PICK_PER_GIUDIZIO pick si decide in base al CLV."""
    c = clv(chiusi)
    n = c["n"] if c else 0
    if n < PICK_PER_GIUDIZIO:
        return f"Giudizio dopo {PICK_PER_GIUDIZIO} pick con CLV misurato (ora {n})."
    if c["medio"] <= CLV_STOP:
        return "STOP: dopo 100 pick il mercato non da ragione agli scommettitori seguiti. Il metodo non ha vantaggio."
    if c["medio"] >= CLV_BUONO:
        return "Segnale positivo: il prezzo si muove a favore dei pick. Si puo continuare, ancora su carta."
    return "Incerto: il vantaggio misurato e troppo piccolo per coprire il margine del bookmaker."


# ====================== 5. DIAGNOSI ======================

def diagnosi():
    out = {}

    def prova(nome, url, params):
        try:
            p = get(url, params)
            r = righe(p)
            out[nome] = {"chiavi_prima_riga": sorted(r[0].keys()) if r and isinstance(r[0], dict) else None,
                         "esempio": r[:2] if r else p}
            print(f"OK  {nome}")
            return r
        except Exception as e:
            out[nome] = {"errore": str(e)}
            print(f"ERR {nome}: {e}")
            return []

    lb = prova("leaderboard", f"{DATA_API}/v2/leaderboard",
               {"time_period": "all", "category": "sports", "limit": 3})
    addr = indirizzo(lb[0]) if lb else None
    if addr:
        prova("positions_closed", f"{DATA_API}/v2/positions",
              {"user": addr, "status": "CLOSED", "limit": 2})
    ev = prova("gamma_events", f"{GAMMA_API}/events",
               {"tag_slug": "sports", "closed": "false", "active": "true", "limit": 2})
    cond = None
    if ev and ev[0].get("markets"):
        cond = ev[0]["markets"][0].get("conditionId")
        out["gamma_market_chiavi"] = sorted(ev[0]["markets"][0].keys())
    if cond:
        prova("holders", f"{DATA_API}/v2/holders", {"condition": cond, "limit": 3})
        prova("tokens", f"{DATA_API}/v2/tokens", {"condition": cond})
    with open(FILE_DIAGNOSI, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, default=str)
    print(f"\nSalvato {os.path.basename(FILE_DIAGNOSI)}: mandalo a Claude se qualcosa non funziona.")


# ====================== MAIN ======================

def stampa_pick(nuovi, gia_visti):
    print("\n=== PICK DI OGGI ===")
    if not nuovi and not gia_visti:
        print("Nessuna partita con consenso sufficiente nelle prossime ore.")
        return
    for p in nuovi + gia_visti:
        tag = "NUOVO" if p in nuovi else "gia segnalato"
        inizio = parse_dt(p["inizio_utc"])
        try:
            from zoneinfo import ZoneInfo
            ora_it = inizio.astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m %H:%M")
        except Exception:
            ora_it = (inizio + timedelta(hours=1)).strftime("%d/%m %H:%M")
        print(f"\n[{tag}] {p['evento']}  (inizio {ora_it} ora italiana)")
        if campionati.etichetta(p):
            print(f"  Sport e nazione:  {campionati.etichetta(p)}")
        print(f"  Giocata:          {p['giocata_snai']}")
        if spiega_giocata(p):
            print(f"                    ({spiega_giocata(p)})")
        print(f"  Quota minima:     {p['quota_min_snai']}   (equa {p['quota_equa']}, prezzo Polymarket {p['prezzo_pm']})")
        print(f"  Wallet vincenti:  {p['elite_stessa_parte']} a favore, {p['elite_altra_parte']} contro, ${p['usd_elite']} investiti")
        print(f"  Puntata:          {PUNTATA_FISSA_EURO} euro, SOLO se la quota è almeno {p['quota_min_snai']}")
    print(f"\nSe giochi un pick, scrivi in {os.path.basename(FILE_PICK)} la quota giocata e la puntata.")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "diagnosi":
            diagnosi()
            return
        rows = aggiorna_esiti(leggi_registro())
        scrivi_registro(rows)
        if cmd == "risultati":
            statistiche(rows)
            return
        elite = carica_wallet(forza=(cmd == "wallet"))
        print(f"Wallet vincenti in uso: {len(elite)}")
        if not elite:
            print("Nessun wallet supera i filtri: abbassa MIN_ROI_LUNGO o MIN_POSIZIONI.")
            return
        mercati = mercati_in_arrivo()
        print(f"Mercati vincente-partita nelle prossime {FINESTRA_ORE} ore: {len(mercati)}")
        pick = genera_pick(mercati, posizioni_elite(mercati, elite)) if mercati else []
        visti = {r["id"] for r in rows}
        # una partita gia segnalata non ne riceve un altro, nemmeno sul risultato opposto
        partite = {(r["evento"], r["inizio_utc"]) for r in rows}
        nuovi = [p for p in pick if p["id"] not in visti and (p["evento"], p["inizio_utc"]) not in partite]
        gia = [r for r in rows if r["stato"] == "aperto" and (parse_dt(r["inizio_utc"]) or ora()) > ora()]
        scrivi_registro(rows + nuovi)
        stampa_pick(nuovi, gia)
        statistiche(rows)
    except ErroreConnessione as e:
        print(f"\n{e}\nSe la tua rete blocca i domini Polymarket, dimmelo: "
              "passiamo a leggere gli stessi dati direttamente dalla blockchain.")
        sys.exit(1)


if __name__ == "__main__":
    main()
