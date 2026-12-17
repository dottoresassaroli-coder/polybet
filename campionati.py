"""
campionati.py
Sport e nazione di una partita, ricavati dai dati dell'evento Polymarket.

Polymarket indica sport (tag) e campionato (codice), ma non la nazione: quella viene dalla
tabella qui sotto. Se un codice manca, la nazione resta vuota: meglio niente che una sbagliata.
"""

import re

SPORT_DA_TAG = {
    "soccer": "Calcio", "basketball": "Basket", "nba": "Basket", "hockey": "Hockey su ghiaccio",
    "nhl": "Hockey su ghiaccio", "nfl": "Football americano", "cfb": "Football americano",
    "tennis": "Tennis", "baseball": "Baseball", "mlb": "Baseball", "cricket": "Cricket",
    "boxing": "Pugilato", "ufc": "MMA", "mma": "MMA", "table-tennis": "Tennistavolo",
    "volleyball": "Pallavolo", "handball": "Pallamano", "rugby": "Rugby", "darts": "Freccette",
    "golf": "Golf", "chess": "Scacchi", "lacrosse": "Lacrosse",
}
SPORT_DA_CODICE = {"ufl": "Football americano", "cfl": "Football americano", "afl": "Football australiano",
                   "aflw": "Football australiano", "ufc": "MMA", "zuffa": "Pugilato", "mlb": "Baseball"}

PAESE_DA_CODICI = {
    # calcio
    "Italia": "sea itsb serc itc isc bkseriea bkit2 vbsuperlega",
    "Inghilterra": "epl elc el1 el2 enl nln nls efl efa ecs wsl wsl2 creng crichundred crichundredw "
                   "crict20blast crict20blastw crict20blastl2w cricodcw ruprem",
    "Scozia": "scop scoc sclc",
    "Irlanda del Nord": "nirl1",
    "Irlanda": "ire irl1 cricinterprov",
    "Spagna": "lal es2 es3 cdr ssc bkligend bkes2 hbasobal",
    "Germania": "bun bl2 bl3 dfb gsc dehl bkbbl vbbundesliga vbbundesligaw vb2bundesliga vb2bundesligaw "
                "hbbundesliga ttbl",
    "Francia": "fl1 fr2 cde frtc bkfr1 bkfr2 vbliguea vbligueaw vbligueb hblnh rutopft ruprod2",
    "Portogallo": "por pt2 ptc ptsc vbdivisao1",
    "Olanda": "ere ned2 nlc bkned",
    "Belgio": "bel1 bel2 bkbel vbbelligaa",
    "Svizzera": "sui snhl",
    "Austria": "aut atc bkaut",
    "Danimarca": "den bkden hbhandbold",
    "Svezia": "swe swe2 shl hbhandboll",
    "Norvegia": "nor nor2 bknor hbeliteserien",
    "Finlandia": "fin1 liiga bkfin bkfi2",
    "Islanda": "isl1",
    "Isole Faroe": "fro1",
    "Polonia": "pol bkplk vbplusliga",
    "Repubblica Ceca": "cze1 cehl bkcze czechligapro setkamecz",
    "Slovacchia": "svk1 bksvk",
    "Slovenia": "slo bksvn",
    "Croazia": "hr1 bkcro",
    "Serbia": "srb bkkls",
    "Macedonia del Nord": "bkmkd",
    "Ungheria": "hun bkhun hbnbi",
    "Romania": "rou1",
    "Bulgaria": "bul bkbul",
    "Grecia": "gre1 grc bkgr1 bkgr2",
    "Cipro": "bkcyp",
    "Turchia": "tur tur2 trsk bkbsl vbefeler",
    "Ucraina": "ukr1 bkukr setkameua setkawoua",
    "Moldavia": "setkamemd",
    "Bielorussia": "blr1 bkblr",
    "Russia": "rus bkrus",
    "Russia e altri": "khl bkvtb",
    "Estonia": "est1 bkest",
    "Lettonia": "lva1 bklat",
    "Lituania": "ltu1 bklkl",
    "Georgia": "geo1",
    "Azerbaigian": "aze1 aze2 azec",
    "Kazakistan": "kaz1 bkkaz bkkz2",
    "Uzbekistan": "uzb1",
    "Israele": "isr bkisrsl",
    "Gran Bretagna": "bkgbr",
    "Arabia Saudita": "spl skc",
    "Emirati Arabi": "uae1 cruae cricilt20 cricadt10",
    "Qatar": "qat1",
    "Egitto": "egy1",
    "Marocco": "mar1",
    "Sudafrica": "saf1 crsou csa sasa cricsa20 criccsat20w",
    "Cina": "chi chi2 chfa bkcba",
    "Giappone": "jap j1100 ja2 j2100 ja3 bkjpn npb vbsvleague",
    "Corea del Sud": "kor kor2 bkkbl kbo vbvleague",
    "Taiwan": "tpe1 tpew cpbl",
    "Thailandia": "tha1",
    "Indonesia": "idn1 idn2 bkibl",
    "India": "isp ipl cricipl crind cricranji crwpl20",
    "Pakistan": "cricpsl crpak",
    "Bangladesh": "cricbpl crban",
    "Sri Lanka": "lpl crict20lpl",
    "Nepal": "cricnpl",
    "Australia": "aus auc bknbl craus abb cricbbl cricwbbl cricwncl crwncl cricshield she afl aflw",
    "Nuova Zelanda": "bknznbl crnew cricps cricsm",
    "Australia e Nuova Zelanda": "rlnrl",
    "USA": "nfl cfb cbb cwbb ncaab wnba nbasl nwsl usl1 uslc usoc ncaahockey ncaabaseball ncaalax ncaawlax "
           "ufl pll wll cricmlc",
    "USA e Canada": "nba nhl mlb mls ahl",
    "Canada": "canpl canch cfl bkcebl",
    "Messico": "mex mex2 bkmex bklnbp lmb lmp",
    "Guatemala": "gtm",
    "Costa Rica": "fpd",
    "Porto Rico": "bkbsn",
    "Repubblica Dominicana": "lidom",
    "Cuba": "cuba",
    "Argentina": "arg argcopa argpn bkarg bkligarg",
    "Brasile": "bra bra2 bra3 brcm brco bknbb vbsuperliga",
    "Cile": "chi1 chl2",
    "Colombia": "col1 col2",
    "Ecuador": "ecu1",
    "Perù": "per1",
    "Bolivia": "bol1",
    "Paraguay": "par1",
    "Uruguay": "uru1",
    "Venezuela": "ven1 bkvensl lvbp",
    "Europa": "ucl uel col usc unl uwcl uwec euc ueq weuc weuq uef ewq wwcquefa euroleague bkeurocup bkcl "
              "bkfibaqeu bkaba hockeychl vbcl vbeuro hbehfcl rueuchamp rueuchall ttcl tteuropecup",
    "Sud America": "lib sud con sawq",
    "Nord e Centro America": "ccc conl ncag cof nawq",
    "Asia": "acl2 acle afcl afc aswq asean aseanc aseanw bkfibaqas",
    "Africa": "cafcl acn afcq afwq caf bkfibaqaf",
    "Internazionale": "cwc fif fifaw fifwc icwq clf u20wwc atp wta atp-doubles wta-doubles itf utr daviscup "
                      "bjkcup wimbledon boxing zuffa ufc wbc wch wjc mwoh wwoh odi t20 test crint vbvnl vbworlds "
                      "ttworldcup ttworlds wtt wttmen wttwom bkfibaw modus darts pdcdarts",
}
PAESE = {codice: paese for paese, codici in PAESE_DA_CODICI.items() for codice in codici.split()}

FEMMINILI = set("wsl wsl2 nwsl uwcl uwec weuc weuq wwcquefa fifaw u20wwc aseanw tpew cwbb wnba bkfibaw wta "
                "wta-doubles bjkcup wwoh vbbundesligaw vb2bundesligaw vbligueaw setkawoua wttwom aflw "
                "ncaawlax crichundredw cricwbbl cricwncl crwncl crwpl20 crict20blastw crict20blastl2w "
                "cricodcw criccsat20w".split())


def descrivi(ev):
    """Restituisce sport, paese e campionato di un evento Polymarket (stringhe vuote se ignoti)."""
    dati = ev.get("sport") if isinstance(ev.get("sport"), dict) else {}
    codice = str(dati.get("sport") or str(ev.get("slug") or "").split("-")[0]).lower()
    tag = [str(t.get("slug") or "").lower() for t in ev.get("tags") or [] if isinstance(t, dict)]
    if "esports" in tag:
        sport = "Esport"
    else:
        sport = SPORT_DA_CODICE.get(codice) or next((SPORT_DA_TAG[t] for t in tag if t in SPORT_DA_TAG), "")
    if sport and (codice in FEMMINILI or re.search(r"\(W\)|, Women:", str(ev.get("title") or ""))):
        sport += " femminile"
    paese = "Internazionale" if sport == "Esport" else PAESE.get(codice, "")
    serie = ev.get("series") or [{}]
    campionato = str(dati.get("name") or serie[0].get("title") or "")
    return {"sport": sport, "paese": paese, "campionato": campionato}


def etichetta(r):
    """Es. 'Calcio · Spagna · Copa del Rey'."""
    return " · ".join(x for x in (r.get("sport"), r.get("paese"), r.get("campionato")) if x)
