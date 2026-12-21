#!/usr/bin/env python3
"""
pagina.py
Crea la pagina per il telefono (site/index.html) a partire da pick.csv.
Va lanciato dopo scommesse.py. Nella pagina finiscono solo i pick su carta:
le colonne con quote giocate, puntate e risultati reali non vengono mai lette.

  python pagina.py            pagina vera
  python pagina.py esempio    site/esempio.html con pick inventati, per vedere la grafica
"""

import json
import os
import sys
from datetime import timedelta
from html import escape
from zoneinfo import ZoneInfo

import campionati
import scommesse as s

ROMA = ZoneInfo("Europe/Rome")
CARTELLA_SITO = os.path.join(s.CARTELLA, "site")
GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]

CSS = """
:root{--bg:#f3f5f4;--card:#fff;--ink:#16211c;--muto:#5c6b64;--linea:#dce3df;--verde:#0b6b45;--rosso:#a8322a;--avviso:#fff3d6}
@media(prefers-color-scheme:dark){:root{--bg:#101613;--card:#1a221e;--ink:#eaf1ed;--muto:#9dada5;--linea:#2c3832;--verde:#5fd3a0;--rosso:#f08d84;--avviso:#3b3013}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:20px 16px 40px}
h1{font-size:22px;margin:0}h2{font-size:17px;margin:28px 0 10px}
p{margin:6px 0}.muto{color:var(--muto);font-size:14px}
.giudizio{font-weight:600}
.iniziata{opacity:.6}.iniziata .quota,.iniziata .muto.favore{display:none}
.stato{display:none;font-weight:600;color:var(--muto)}.iniziata .stato{display:block}
.card{background:var(--card);border:1px solid var(--linea);border-radius:12px;padding:16px;margin:12px 0}
.tipo{font-weight:600;color:var(--verde);margin-top:0}
.gioca{font-size:20px;font-weight:700;margin:8px 0}
small{display:block;font-size:14px;font-weight:400;color:var(--muto)}
.quota{display:flex;justify-content:space-between;align-items:baseline;border-top:1px solid var(--linea);margin-top:12px;padding-top:12px}
.quota b{font-size:30px;color:var(--verde);font-variant-numeric:tabular-nums}
.avviso{background:var(--avviso);border-radius:12px;padding:12px 16px;margin:12px 0}
button{width:100%;min-height:48px;margin-top:16px;border:0;border-radius:12px;background:var(--verde);color:var(--bg);font:600 16px system-ui,sans-serif}
ul{list-style:none;margin:0;padding:0}li{display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid var(--linea)}
.vinto{color:var(--verde)}.perso{color:var(--rosso)}[hidden]{display:none}
"""

JS = """
const ora=Date.now();let visibili=0;const iniziate=document.getElementById('iniziate');
// una partita gia cominciata non si gioca piu: resta in grigio finche non arriva il risultato
document.querySelectorAll('[data-inizio]').forEach(e=>{if(+e.dataset.inizio>ora){visibili++;}else{e.classList.add('iniziata');iniziate.appendChild(e);}});
document.getElementById('vuoto').hidden=visibili>0;
document.getElementById('titolo-iniziate').hidden=!iniziate.children.length;
const eta=(ora-+document.body.dataset.agg)/36e5;
// di notte i controlli sono sospesi: fino a mezzogiorno una pausa lunga e normale
if(eta>(new Date().getHours()>=12?1.5:13))document.getElementById('vecchio').hidden=false;
const ricarica=()=>location.replace(location.pathname+'?t='+Date.now());
document.getElementById('ricarica').onclick=ricarica;
// dall'icona il telefono riapre la pagina gia caricata: se ha piu di 2 minuti la si riscarica
const vecchia=()=>document.visibilityState==='visible'&&Date.now()-ora>12e4&&navigator.onLine;
document.addEventListener('visibilitychange',()=>{if(vecchia())ricarica();});
window.addEventListener('pageshow',()=>{if(vecchia())ricarica();});
"""


def quando(dt):
    d = dt.astimezone(ROMA)
    return f"{GIORNI[d.weekday()]} {d:%d/%m} ore {d:%H:%M}"


def it(x, dec=2):
    return f"{x:.{dec}f}".replace(".", ",")


def vecchie(r):
    return "" if r["regole"] == s.REGOLE else "<br>Vecchie regole: non conta nei 300"


def spiegazione(r):
    testo = s.spiega_giocata(r)
    return f'<small>({escape(testo)})</small>' if testo else ""


def scheda(r):
    inizio = s.parse_dt(r["inizio_utc"])
    return f"""<article class="card" data-inizio="{int(inizio.timestamp() * 1000)}">
<p class="tipo">{escape(campionati.etichetta(r))}</p>
<p class="muto">{quando(inizio)}</p>
<p>{escape(r["evento"])}</p>
<p class="gioca">{escape(r["giocata_snai"])}{spiegazione(r)}</p>
<p class="stato">Iniziata: in attesa del risultato</p>
<p class="muto favore">{escape(str(r["elite_stessa_parte"]))} scommettitori vincenti a favore, {escape(str(r["elite_altra_parte"]))} contro</p>
<div class="quota"><span>Gioca solo se la quota è almeno</span><b>{it(s.num(r["quota_min_snai"]))}</b></div>
</article>"""


def pagina(rows, adesso, n_wallet, esempio=False):
    aperti = sorted((r for r in rows if r["stato"] == "aperto"), key=lambda r: r["inizio_utc"])
    futuri = [r for r in aperti if (s.parse_dt(r["inizio_utc"]) or adesso) > adesso]
    finiti = [r for r in rows if r["stato"] in ("vinto", "perso")]
    chiusi = [r for r in finiti if r["regole"] == s.REGOLE]   # i pick delle vecchie regole non contano
    if chiusi:
        vinti = sum(r["stato"] == "vinto" for r in chiusi)
        roi = sum(s.num(r["pnl_carta_unita"]) for r in chiusi) / len(chiusi) * 100
        riassunto = (f"<p>{len(chiusi)} pick chiusi, {vinti} vinti. "
                     f"Rendimento su carta: <b>{'+' if roi >= 0 else ''}{it(roi, 1)}%</b></p>")
        c = s.clv(chiusi)
        if c:
            riassunto += (f"<p>CLV: <b>{'+' if c['medio'] >= 0 else ''}{it(c['medio'], 2)} centesimi</b> "
                          f"({c['favore']} a favore, {c['contro']} contro)</p>")
        riassunto += f'<p class="giudizio">{escape(s.giudizio(chiusi))}</p>'
        riassunto += ('<p class="muto">Il CLV dice se dopo il pick il prezzo si e mosso nella nostra direzione. '
                      'Conta piu del rendimento, che con pochi pick dipende dal caso.</p>')
    else:
        riassunto = (f'<p class="muto">Nessun pick chiuso con le regole attuali. '
                     f'Il giudizio arriva dopo {s.PICK_PER_GIUDIZIO} pick.</p>')
    ultimi = "".join(
        f'<li><span>{escape(r["giocata_snai"])}{spiegazione(r)}<br><span class="muto">{escape(r["evento"])}<br>{escape(campionati.etichetta(r))}{vecchie(r)}</span></span>'
        f'<b class="{r["stato"]}">{r["stato"].capitalize()}</b></li>'
        for r in sorted(finiti, key=lambda r: r["inizio_utc"], reverse=True)[:10])
    return f"""<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>PolyBet</title><link rel="manifest" href="manifest.json">
<link rel="icon" href="icona.png"><link rel="apple-touch-icon" href="icona.png">
<style>{CSS}</style></head>
<body data-agg="{int(adesso.timestamp() * 1000)}"><main>
<h1>PolyBet</h1>
<p class="muto">Ultimo controllo: {quando(adesso)}</p>
{'<p class="avviso"><b>Esempio.</b> Partite e risultati inventati, solo per vedere la grafica.</p>' if esempio else ''}
<p class="avviso" id="vecchio" hidden><b>Dati vecchi.</b> I controlli automatici sono in ritardo: potrebbero mancare dei pick e le quote minime potrebbero essere cambiate.</p>
<h2>Pick</h2>
{"".join(scheda(r) for r in aperti)}
<div class="card" id="vuoto"{' hidden' if futuri else ''}><p><b>Nessun pick adesso.</b></p>
<p class="muto">Nessuna partita delle prossime {s.FINESTRA_ORE} ore supera i filtri. Non si gioca.</p></div>
<h2 id="titolo-iniziate" hidden>Partite in corso</h2>
<div id="iniziate"></div>
<button id="ricarica">Ricarica</button>
<h2>Prova su carta</h2>
{riassunto}
<ul>{ultimi}</ul>
<p class="muto">Scommettitori vincenti seguiti: {n_wallet}</p>
</main><script>{JS}</script></body></html>"""


def righe_esempio(adesso):
    def riga(ore, evento, giocata, prezzo, quota, stato="aperto", pnl="", favore=3,
             mercato="", esito="No"):
        return {"inizio_utc": (adesso + timedelta(hours=ore)).strftime("%Y-%m-%d %H:%M"), "evento": evento,
                "giocata_snai": giocata, "prezzo_pm": prezzo, "quota_min_snai": quota, "elite_stessa_parte": favore,
                "elite_altra_parte": 0, "stato": stato, "pnl_carta_unita": pnl, "regole": s.REGOLE,
                "prezzo_chiusura": prezzo + 0.01 if stato != "aperto" else "",
                "mercato": mercato, "esito_polymarket": esito,
                "sport": "Calcio", "paese": "Spagna", "campionato": "Copa del Rey"}
    return [riga(-1, "Squadra I vs. Squadra L", "Vince Squadra I", 0.5, 2.06, mercato="Squadra I vs. Squadra L"),
            riga(5, "Squadra A vs. Squadra B", "Vittoria Squadra A", 0.45, 2.29, favore=4,
                 mercato="Will Squadra A win?", esito="Yes"),
            riga(9, "Squadra C vs. Squadra D", "Doppia chance contro Squadra C", 0.6, 1.72, mercato="Will Squadra C win?"),
            riga(-20, "Squadra E vs. Squadra F", "Vince Squadra E", 0.5, 2.06, "vinto", 1.0),
            riga(-30, "Squadra G vs. Squadra H", "Pareggio (X)", 0.3, 3.43, "perso", -1)]


def main():
    esempio = len(sys.argv) > 1 and sys.argv[1] == "esempio"
    adesso = s.ora()
    n_wallet = 0
    if os.path.exists(s.FILE_WALLET):
        with open(s.FILE_WALLET, encoding="utf-8") as f:
            n_wallet = len(json.load(f).get("wallet") or {})
    rows = righe_esempio(adesso) if esempio else s.leggi_registro()
    os.makedirs(CARTELLA_SITO, exist_ok=True)
    nome = "esempio.html" if esempio else "index.html"
    with open(os.path.join(CARTELLA_SITO, nome), "w", encoding="utf-8") as f:
        f.write(pagina(rows, adesso, n_wallet, esempio))
    with open(os.path.join(CARTELLA_SITO, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "PolyBet", "short_name": "PolyBet", "start_url": "./", "display": "standalone",
                   "background_color": "#f3f5f4", "theme_color": "#0b6b45",
                   "icons": [{"src": "icona.png", "sizes": "512x512", "type": "image/png"}]}, f)
    print(f"Creata site/{nome}")


if __name__ == "__main__":
    main()
