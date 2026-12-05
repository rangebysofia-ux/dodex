"""Adapter för Smart Repair: från aktiverat grundschema till datumlagd omplanering.

Grundschemat (det cykliska, godkända) ändras aldrig. Här rullas det ut på datum
för den valda perioden plus en kontextvecka före och efter, så att vila och
arbetstid räknas med angränsande pass (periodgränser). Pass i kontexten är låsta.

Störningar som användaren registrerar (frånvaro, vakanser, ändrat behov) och
låsningar blir ett uttryckligt delproblem för `smart_repair`. Resultatet granskas
två gånger: av `smart_repair.kontrollera` inom delproblemet och av den fristående
regelkontrollen `validate.py` på den datumlagda planen (dygnsvila, veckovila, rast).

Tider anges lokalt (Europe/Stockholm). Delproblemet räknar i verkliga minuter, så ett nattpass
över bytet till eller från sommartid blir en timme kortare eller längre, och vilan räknas rätt.
Bara id-koder, aldrig namn.
"""
from __future__ import annotations

import copy
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from schemamotor import ob, smart_repair, validate
from schemamotor.build import DAGNAMN, expandera_dagvarden
from schemamotor.planering import Planeringsfel, generera_daterade_pass

DELAR = ("morgon", "kvall", "natt")
DELNAMN = {"morgon": "Dag", "kvall": "Kväll", "natt": "Natt"}
ORSAKER = {"sjuk": "Sjuk", "vab": "Vård av barn", "semester": "Semester", "utbildning": "Utbildning",
           "tjanstledig": "Tjänstledig", "annan": "Annan frånvaro", "vakans": "Vakant", "vakant_tjanst": "Vakant tjänst"}
STANDARD = {
    "timkostnad_kr": 300.0,          # schablon om enheten saknar timkostnad (lön och PO utan OB)
    "mertidsfaktor": 1.0,            # deltid som arbetar mer: timlön
    "overtidsfaktor": 1.8,           # heltid: uppskattad övertid
    "vikariefaktor": 1.15,           # timavlönad vikarie
    "max_extra_minuter_vecka": 540,  # högsta mertid/övertid per kalendervecka och person
    "max_extra_minuter_period": 1080,
    "max_minuter_vecka": 2880,       # 48 h per kalendervecka som tak, även med övertid
    "kontextdagar": 7,
}
MAX_DAGAR = 42
# Lag (ATL) som standard; kollektivavtal kan avvika och värdena kan då ändras per omplanering.
REFERENS = {
    "max_extra_minuter_ar": 12000,     # allmän övertid/mertid högst 200 h per kalenderår (ATL 8 § och 8 a §)
    "berakningsperiod_manader": 4,     # beräkningsperiod för genomsnittlig veckoarbetstid (ATL 10 b §)
    "max_snitt_minuter_vecka": 2880,   # högst 48 h i genomsnitt per vecka under beräkningsperioden
}
STANDARD.update(REFERENS)
STANDARD.update({
    "tillat_enstaka_pass": False,      # lokal regel: inga nya enstaka arbetsdagar (block minst 2 dagar)
    "ob": True,                        # räkna OB (AB 25 § 21) i kostnaden
    # "akut": korttidsfrånvaro, extra tid är mertid/övertid. "period": omplanering inför en period av det rullande
    # grundschemat (användarens beslut 2026-12-05): ingen mertid eller övertid, arbetstiden balanseras över perioden
    # och skillnaden förs över som saldo till nästa period, högst saldo_minuter åt varje håll.
    "lage": "akut",
    "saldo_minuter": 660,              # ±11 h saldo mellan perioder (användarens uppgift)
})
LAGEN = ("akut", "period")
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Stockholm")
except Exception:  # pragma: no cover - saknas tidszonsdata räknas lokala minuter
    TZ = None


class Omplaneringsfel(ValueError):
    """Felaktiga uppgifter för omplaneringen, med text till användaren."""


def _datum(v):
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v))
    except ValueError as e:
        raise Omplaneringsfel(f"Ogiltigt datum: {v!r}. Använd ÅÅÅÅ-MM-DD.") from e


def _utc(dt):
    return dt.replace(tzinfo=TZ).astimezone(timezone.utc) if TZ else dt


def _min(t0, iso):
    """Verkliga minuter från t0 (lokal tid) till en lokal tidpunkt, med sommartid."""
    dt = iso if isinstance(iso, datetime) else datetime.fromisoformat(iso)
    return int((_utc(dt) - _utc(t0)).total_seconds() // 60)


def _sommartid(start_iso, slut_iso):
    """Skillnad i minuter mellan verklig och nominell passlängd (+60 eller −60 när klockan ställs om)."""
    a, b = datetime.fromisoformat(start_iso), datetime.fromisoformat(slut_iso)
    return int(((_utc(b) - _utc(a)) - (b - a)).total_seconds() // 60)


def _overlapp(a, b, c, d):
    return a < d and c < b


def _klocka(t0, m):
    return (t0 + timedelta(minutes=m)).isoformat(timespec="minutes")


def _hhmm(s):
    h, m = str(s).split(":")[:2]
    return int(h) * 60 + int(m)


def _grund_pass(p):
    """Passets nettotid och rast från grundschemat."""
    netto = p.get("netto")
    if not netto:
        s, e = _hhmm(p["start"]), _hhmm(p["slut"])
        e += 1440 if e <= s else 0
        netto = e - s - int(p.get("rast") or 0)
    return int(netto)


def _mall_for(resultat, wd, del_, regler):
    """Vanligaste passtiden för en dygnsdel och veckodag i grundschemat (för nya platser)."""
    c = Counter()
    for rad in resultat["schema"].values():
        for i, p in enumerate(rad):
            if p and p.get("dygnsdel") == del_ and i % 7 == wd:
                c[(p["start"], p["slut"], int(p.get("rast") or 0), _grund_pass(p))] += 1
    if not c:
        for rad in resultat["schema"].values():
            for p in rad:
                if p and p.get("dygnsdel") == del_:
                    c[(p["start"], p["slut"], int(p.get("rast") or 0), _grund_pass(p))] += 1
    if c:
        start, slut, rast, netto = c.most_common(1)[0][0]
        return {"start": start, "slut": slut, "rast": rast, "netto": netto}
    std = {"morgon": ("07:00", "15:30", 30, 480), "kvall": ("13:30", "22:00", 30, 480), "natt": ("21:45", "06:45", 0, 540)}
    start, slut, rast, netto = std[del_]
    if del_ == "morgon" and regler.get("morgon_start"):
        start = regler["morgon_start"]
    return {"start": start, "slut": slut, "rast": rast, "netto": netto}


def _behov_dag(indata, d):
    return expandera_dagvarden(indata.get("behov"), dict)[d.weekday()]


def _kompetenskrav_dag(indata, d):
    ut = []
    for k in indata.get("kompetenskrav") or []:
        per = expandera_dagvarden(k.get("behov"), dict)[d.weekday()]
        for del_, n in per.items():
            if n:
                ut.append((k.get("id") or k["kompetens"], k["kompetens"], del_, int(n)))
    return ut


def faktisk_extra(historik):
    """Mertid/övertid per person och datum i godkända omplaneringar (faktisk planering).

    historik: godkända omplaneringar i beslutsordning, [{plan, meta}]. För varje datum gäller den senast
    godkända som täcker datumet. Extra tid = arbetad tid utöver grundschemats planerade tid samma dag.
    """
    per_datum = {}
    for g in historik or []:
        if g.get("lage") == "period":
            continue  # periodomplanering är planering inom perioden, inte mertid eller övertid
        arb, plan, datum_ = defaultdict(int), defaultdict(int), set()
        for sid, m in (g.get("meta") or {}).items():
            if not m.get("i_period"):
                continue
            datum_.add(m["datum"])
            pid = (g.get("plan") or {}).get(sid)
            if pid:
                arb[(pid, m["datum"])] += int(m["netto"])
            if m.get("grundschema_person"):
                plan[(m["grundschema_person"], m["datum"])] += int(m["netto"])
        for d in datum_:
            per_datum[d] = {pid: max(0, arb[(pid, dd)] - plan[(pid, dd)]) for (pid, dd) in set(arb) | set(plan) if dd == d}
    ut = defaultdict(dict)
    for d, rad in per_datum.items():
        for pid, x in rad.items():
            if x:
                ut[pid][d] = x
    return ut


def _referensperioder(h0, h1, manader):
    """Kalenderår och beräkningsperioder (kalenderaligned, `manader` månader) som horisonten berör."""
    ut = []
    for y in range(h0.year, (h1 - timedelta(days=1)).year + 1):
        ut.append(("ar", date(y, 1, 1), date(y + 1, 1, 1)))
    m = max(1, min(12, int(manader)))
    d = date(h0.year, ((h0.month - 1) // m) * m + 1, 1)
    while d < h1:
        mm = d.month - 1 + m
        nasta = date(d.year + mm // 12, mm % 12 + 1, 1)
        ut.append(("berakningsperiod", d, nasta))
        d = nasta
    return ut


def arbetstidsperioder(fran, till, manader):
    """Horisont och begränsningsperioder för daterad arbetstid."""
    h0 = fran - timedelta(days=fran.weekday() + STANDARD["kontextdagar"])
    h1 = till + timedelta(days=7 - till.weekday() + STANDARD["kontextdagar"])
    return h0, h1, _referensperioder(h0, h1, manader)


def bygg(indata, aktiveringar, korningar, fran, till, handelser=None, installningar=None, godkanda=None,
         historik=None, externa=None, saldo_forslag=None):
    """Bygg Smart Repair-indata och metadata.

    handelser: {"franvaro": [{person, fran, till, orsak} | {pass_id, orsak}],
                "vakanser": [{pass_id} | {person} (vakant tjänst hela perioden)],
                "behov": [{datum, dygnsdel, andring, kompetens?, start?, slut?}],
                "las": {"pass": [...], "dagar": [...], "personer": [...]}}
    installningar: se STANDARD, plus "vikarier": [{id, dygnsdelar, kompetenser?, max_pass?}].
    godkanda: tidigare godkända omplaneringar (faktisk planering) i beslutsordning, [{handelser, plan, meta}].
        Deras tilldelningar blir utgångsläge och deras frånvaro gäller fortfarande.
    historik: alla godkända omplaneringar i enheten, [{plan, meta}], för mertid/övertid över längre perioder.
    externa: pass som enhetens medarbetare har i andra enheter, {person: [{id, start, slut, netto, datum,
        dygnsdel, enhet}]} med lokala ISO-tider. De flyttas inte men räknas i vila och arbetstid.
    saldo_forslag: periodläget, {person: minuter} utgående saldo från förra godkända perioden. Ett saldo i
        installningar["saldo"] går före förslaget.
    """
    h = handelser or {}
    inst = {**STANDARD, **{k: v for k, v in (installningar or {}).items() if v is not None}}
    if indata.get("timkostnad_kr") and not (installningar or {}).get("timkostnad_kr"):
        inst["timkostnad_kr"] = float(indata["timkostnad_kr"])
    if inst["lage"] not in LAGEN:
        raise Omplaneringsfel("Okänt läge för omplaneringen.")
    period_lage = inst["lage"] == "period"
    saldo_in = {}
    start, slut = _datum(fran), _datum(till)
    if slut < start:
        raise Omplaneringsfel("Slutdatum får inte vara före startdatum.")
    if (slut - start).days + 1 > MAX_DAGAR:
        raise Omplaneringsfel(f"Välj en period på högst {MAX_DAGAR} dagar.")
    kontext = int(inst["kontextdagar"])
    h0 = start - timedelta(days=start.weekday() + kontext)          # måndag före, med kontext
    h1 = slut + timedelta(days=(6 - slut.weekday()) + kontext + 1)  # måndag efter, med kontext
    h1 += timedelta(days=(7 - (h1 - h0).days % 7) % 7)
    t0 = datetime.combine(h0, datetime.min.time())
    H = _min(t0, datetime.combine(h1, time()))

    def lok(dag, minut=0):
        """Verklig minut för lokal tid `minut` efter midnatt dag `dag` från horisontens start."""
        return _min(t0, t0 + timedelta(days=dag, minutes=minut))
    try:
        daterade = generera_daterade_pass(aktiveringar, korningar, h0 - timedelta(days=1), h1 - timedelta(days=1))
    except Planeringsfel as e:
        raise Omplaneringsfel(str(e)) from e
    if not aktiveringar:
        raise Omplaneringsfel("Inget aktiverat grundschema gäller för perioden. Godkänn och aktivera ett schema först.")
    # perioden måste täckas helt av ett aktiverat schema
    forsta = min(a["fran_datum"] for a in aktiveringar)
    if start.isoformat() < forsta:
        raise Omplaneringsfel(f"Perioden börjar före det första aktiverade grundschemat ({forsta}).")

    # aktuell körning per dag (för behov och mallar)
    aktiva = sorted(aktiveringar, key=lambda a: (a["fran_datum"], a["id"]), reverse=True)
    korning_for = {d.isoformat(): next(a["korning_id"] for a in aktiva if a["fran_datum"] <= d.isoformat())
                   for d in (start + timedelta(days=i) for i in range((slut - start).days + 1))}
    def resultat_for(kid):
        k = korningar.get(kid) or korningar.get(str(kid))
        return k.get("resultat", k)

    regler = {**(indata.get("regler") or {})}
    personal = {p["id"]: p for p in indata["personal"]}
    vikarier = {v["id"]: v for v in inst.get("vikarier") or []}
    for g in godkanda or []:  # vikarier som redan är bokade i faktisk planering
        for v in g.get("vikarier") or []:
            vikarier.setdefault(v["id"], v)
    for vid in vikarier:
        if vid in personal:
            raise Omplaneringsfel(f"Vikarien {vid} har samma id-kod som en medarbetare.")
    # dygnsbryt per person från den fristående granskningen av grundschemat
    brytpunkter, dagbryt = {}, None
    sedda = set()
    for kid in dict.fromkeys(p["korning_id"] for p in daterade):
        res = resultat_for(kid)
        g = validate.kontrollera(copy.deepcopy(indata), copy.deepcopy(res))
        if kid not in sedda:
            brytpunkter.update(g.get("dygnsbryt_per_person") or {})
            dagbryt = dagbryt or g.get("dygnsbryt")
            sedda.add(kid)
    dagbryt = _hhmm(dagbryt or "15:00")
    vb = validate.veckotid((validate.STANDARD | regler).get("veckobryt", "mån 00:00"))
    veckovila = max(2160, int(regler.get("veckovila_minuter") or 2160))

    # ------------------------------------------------ händelser
    franvaro = defaultdict(list)   # person -> [(a, b, orsak)]
    pass_franvaro = {}             # pass-id -> orsak
    vakant_tjanst = set()
    for f in h.get("franvaro") or []:
        orsak = f.get("orsak") or "annan"
        if orsak not in ORSAKER:
            raise Omplaneringsfel(f"Okänd frånvaroorsak: {orsak}.")
        if f.get("pass_id"):
            pass_franvaro[f["pass_id"]] = orsak
            continue
        pid = f.get("person")
        if pid not in personal and pid not in vikarier:
            raise Omplaneringsfel(f"Frånvaron gäller en okänd medarbetare: {pid!r}.")
        a, b = _datum(f.get("fran")), _datum(f.get("till") or f.get("fran"))
        if b < a:
            raise Omplaneringsfel("Frånvarons slutdatum är före startdatum.")
        if a < start or b > slut:
            raise Omplaneringsfel(f"Frånvaron för {pid} ligger utanför den valda perioden.")
        franvaro[pid].append((lok((a - h0).days), lok((b - h0).days + 1), orsak))
    for v in h.get("vakanser") or []:
        if v.get("pass_id"):
            pass_franvaro[v["pass_id"]] = "vakans"
        elif v.get("person") in personal:
            vakant_tjanst.add(v["person"])
        else:
            raise Omplaneringsfel("En vakans måste ange ett pass eller en medarbetare.")
    # faktisk planering: godkända omplaneringar före denna
    franvaro_godk = defaultdict(list)
    pass_franvaro_godk = {}
    override, godk_nya = {}, {}
    for g in godkanda or []:
        def sparra_tid(sid, orsak):
            m = (g.get("meta") or {}).get(sid) or {}
            pid = m.get("grund")
            if pid is not None:
                franvaro_godk[pid].append((_min(t0, m["start"]), _min(t0, m["slut"]), orsak))

        for f in (g.get("handelser") or {}).get("franvaro") or []:
            if f.get("pass_id"):
                pass_franvaro_godk[f["pass_id"]] = f.get("orsak") or "annan"
                sparra_tid(f["pass_id"], pass_franvaro_godk[f["pass_id"]])
            elif f.get("person") in personal:
                a, b = _datum(f["fran"]), _datum(f.get("till") or f["fran"])
                franvaro_godk[f["person"]].append((lok((a - h0).days), lok((b - h0).days + 1), f.get("orsak") or "annan"))
        for v in (g.get("handelser") or {}).get("vakanser") or []:
            if v.get("pass_id"):
                pass_franvaro_godk[v["pass_id"]] = "vakans"
                sparra_tid(v["pass_id"], "vakans")
        for sid, pid in (g.get("plan") or {}).items():
            gm = (g.get("meta") or {}).get(sid)
            if not gm or not gm.get("i_period"):
                continue
            if pid is not None and pid not in personal and pid not in vikarier:
                continue
            if pid == gm.get("grund") and not sid.startswith("ny:"):
                continue  # oförändrat mot sitt utgångsläge
            override[sid] = pid
            if sid.startswith("ny:"):
                godk_nya[sid] = {**gm, "godkand_av": g.get("id")}
    las = h.get("las") or {}
    lasta_pass, lasta_dagar, lasta_personer = set(las.get("pass") or []), set(las.get("dagar") or []), set(las.get("personer") or [])
    for pid in lasta_personer:
        if pid not in personal:
            raise Omplaneringsfel(f"Okänd medarbetare att låsa: {pid!r}.")

    # ------------------------------------------------ platser
    meta, slots = {}, []
    alla_id = {p["id"] for p in daterade if start.isoformat() <= p["datum"] <= slut.isoformat()}
    alla_id.update(sid for sid, m in godk_nya.items() if start.isoformat() <= m["datum"] <= slut.isoformat())
    for pid_ in list(pass_franvaro):
        if pid_ not in alla_id:
            raise Omplaneringsfel(f"Okänt pass: {pid_!r}.")
    for pid_ in lasta_pass:
        if pid_ not in alla_id:
            raise Omplaneringsfel(f"Okänt pass att låsa: {pid_!r}.")
    planerat = defaultdict(int)  # person -> planerade minuter i horisonten (grundschemat)
    pass_sparr = defaultdict(list)  # person -> passintervall med frånvaro eller vakans
    vecko_ord = defaultdict(int)  # (person, vecka) -> planerade minuter enligt grundschemat
    planerat_dag = defaultdict(int)  # (person, datum) -> planerade minuter enligt grundschemat
    per_dag_del = defaultdict(list)
    for p in daterade:
        a, b = _min(t0, p["start"]), _min(t0, p["slut"])
        if a < 0 or b > H:
            continue
        del_ = p.get("dygnsdel") or (p.get("pass") or {}).get("dygnsdel")
        dst = _sommartid(p["start"], p["slut"])
        netto = max(0, _grund_pass(p["pass"]) + dst)
        i_period = start.isoformat() <= p["datum"] <= slut.isoformat()
        person = p["person_id"]
        if person not in personal:
            raise Omplaneringsfel(f"Grundschemat har personen {person}, som inte finns i enheten. Kontrollera enheten.")
        planerat[person] += netto
        vecko_ord[(person, (date.fromisoformat(p["datum"]) - h0).days // 7)] += netto
        planerat_dag[(person, p["datum"])] += netto
        # frånvaro eller vakans för ett enskilt pass: personen är inte tillgänglig under passet
        faktisk = p["id"] in override
        if faktisk:
            person = override[p["id"]]
        orsak = pass_franvaro.get(p["id"])
        if person is not None and (orsak or (p["id"] in pass_franvaro_godk and not faktisk)):
            pass_sparr[person].append((a, b))
        if person is not None:
            if not orsak and person in vakant_tjanst and i_period:
                orsak = "vakant_tjanst"
            if not orsak:
                orsak = next((o for x, y, o in franvaro.get(person, []) if _overlapp(a, b, x, y)), None)
            if not orsak and not faktisk:
                orsak = pass_franvaro_godk.get(p["id"]) or next(
                    (o for x, y, o in franvaro_godk.get(person, []) if _overlapp(a, b, x, y)), None)
        if not i_period and orsak:
            continue  # frånvaro i kontexten: passet arbetas inte och flyttas inte
        jour = del_ == "jour" or (p.get("pass") or {}).get("jourdel")
        lasad = (not i_period) or bool(jour) or p["id"] in lasta_pass or p["datum"] in lasta_dagar or person in lasta_personer
        if lasad and person is None:
            lasad = False if i_period else lasad
            if not i_period:
                continue  # vakant i faktisk planering utanför perioden
        if lasad and orsak:
            raise Omplaneringsfel(f"Passet {p['datum']} för {person} är låst men personen är registrerad som frånvarande. "
                                  "Lås upp passet eller ta bort frånvaron.")
        m = {"id": p["id"], "datum": p["datum"], "dygnsdel": del_, "start": p["start"], "slut": p["slut"],
             "netto": netto, "rast": int(p["pass"].get("rast") or 0), "grund": person,
             "ursprung": "faktisk" if faktisk else "grundschema", "grundschema_person": p["person_id"],
             "i_period": i_period, "last": lasad, "franvaro": orsak, "valfri": False, "kompetens": None,
             "helg": date.fromisoformat(p["datum"]).weekday() >= 5, "mall": p["pass"].get("mall"), "sommartid": dst}
        meta[p["id"]] = m
        slots.append(m)
        if i_period and del_ in DELAR:
            per_dag_del[(p["datum"], del_)].append(m)

    for sid, gm in godk_nya.items():
        a, b = _min(t0, gm["start"]), _min(t0, gm["slut"])
        if a < 0 or b > H:
            continue
        person = override[sid]
        if person is not None and sid in pass_franvaro:
            pass_sparr[person].append((a, b))
        i_period = start.isoformat() <= gm["datum"] <= slut.isoformat()
        if not i_period and person is None:
            continue
        orsak = None
        if person is not None:
            orsak = pass_franvaro.get(sid) or next((o for x, y, o in franvaro.get(person, []) if _overlapp(a, b, x, y)), None)
            if person in vakant_tjanst and i_period:
                orsak = orsak or "vakant_tjanst"
        if not i_period and orsak:
            continue
        lasad = person is not None and ((not i_period) or sid in lasta_pass or gm["datum"] in lasta_dagar or person in lasta_personer)
        if lasad and orsak:
            raise Omplaneringsfel(f"Passet {gm['datum']} för {person} är låst men personen är registrerad som frånvarande.")
        m = {**{k: gm[k] for k in ("id", "datum", "dygnsdel", "start", "slut", "netto", "rast", "helg", "kompetens")},
             "grund": person, "ursprung": "faktisk", "grundschema_person": None, "i_period": i_period, "last": bool(lasad),
             "franvaro": orsak, "valfri": False, "mall": None, "sommartid": gm.get("sommartid", 0)}
        meta[sid] = m
        slots.append(m)
        if i_period and m["dygnsdel"] in DELAR:
            per_dag_del[(m["datum"], m["dygnsdel"])].append(m)

    # vakanser i grundschemat och ändrat behov (bara i perioden)
    andring = defaultdict(int)
    extra_info = defaultdict(list)
    for g in godkanda or []:
        for b in (g.get("handelser") or {}).get("behov") or []:
            andring[(b["datum"], b["dygnsdel"])] += int(b["andring"])
    kompetenser = {k["id"] for k in indata.get("kompetenser") or []}
    for b in h.get("behov") or []:
        d = _datum(b.get("datum"))
        del_ = b.get("dygnsdel")
        if del_ not in DELAR:
            raise Omplaneringsfel(f"Okänd dygnsdel: {del_!r}.")
        if not start <= d <= slut:
            raise Omplaneringsfel(f"Behovsändringen {d} ligger utanför perioden.")
        n = int(b.get("andring") or 0)
        if b.get("kompetens") and (b["kompetens"] not in kompetenser or n <= 0):
            raise Omplaneringsfel("Välj en registrerad kompetens för ett ökat behov.")
        nyckel = (d.isoformat(), del_)
        andring[nyckel] += n
        if n > 0 and (b.get("kompetens") or b.get("start")):
            extra_info[nyckel].extend([b] * n)
    behov_dag = {}
    nr = 0
    for i in range((slut - start).days + 1):
        d = start + timedelta(days=i)
        ds = d.isoformat()
        res = resultat_for(korning_for[ds])
        bas = _behov_dag(indata, d)
        for del_ in DELAR:
            ordinarie = int(bas.get(del_) or 0)
            behov = max(0, ordinarie + andring[(ds, del_)])
            behov_dag[(ds, del_)] = {"ordinarie": ordinarie, "behov": behov, "andring": andring[(ds, del_)]}
            befintliga = per_dag_del[(ds, del_)]
            extra = extra_info[(ds, del_)]
            if len(extra) > behov:
                raise Omplaneringsfel(f"Fler specificerade pass än det totala behovet {ds} ({DELNAMN[del_]}).")
            antal_nya = max(len(extra), behov - len(befintliga))
            for info in [*extra, *([{}] * (antal_nya - len(extra)))]:
                mall = _mall_for(res, d.weekday(), del_, regler)
                if info.get("start") and info.get("slut"):
                    s_, e_ = _hhmm(info["start"]), _hhmm(info["slut"])
                    e_ += 1440 if e_ <= s_ else 0
                    rast = 30 if e_ - s_ > 300 and del_ != "natt" else 0
                    mall = {"start": info["start"], "slut": info["slut"], "rast": rast, "netto": e_ - s_ - rast}
                nr += 1
                while f"ny:{ds}:{del_}:{nr}" in meta:
                    nr += 1
                s_, e_ = _hhmm(mall["start"]), _hhmm(mall["slut"])
                e_ += 1440 if e_ <= s_ else 0
                ps = datetime.combine(d, datetime.min.time()) + timedelta(minutes=s_)
                pe = datetime.combine(d, datetime.min.time()) + timedelta(minutes=e_)
                ny = bool(info) or (not extra and andring[(ds, del_)] > 0 and len(befintliga) >= ordinarie)
                dst = _sommartid(ps.isoformat(), pe.isoformat())
                m = {"id": f"ny:{ds}:{del_}:{nr}", "datum": ds, "dygnsdel": del_, "grundschema_person": None,
                     "start": ps.isoformat(timespec="minutes"), "slut": pe.isoformat(timespec="minutes"),
                     "netto": max(0, mall["netto"] + dst), "rast": mall["rast"], "grund": None, "sommartid": dst,
                     "ursprung": "behovsokning" if ny else "vakans_grund", "i_period": True, "last": False,
                     "franvaro": None, "valfri": False, "kompetens": info.get("kompetens"), "helg": d.weekday() >= 5,
                     "mall": None}
                meta[m["id"]] = m
                slots.append(m)
                befintliga.append(m)
            overskott = len(befintliga) - behov
            if overskott > 0:
                # Specificerade platser behåller företrädet framför generiska resursplatser.
                flyttbara = (m for m in befintliga if not m["last"] and not m["kompetens"])
                for m in sorted(flyttbara, key=lambda x: (x["franvaro"] is None, x["id"]))[:overskott]:
                    m["valfri"] = True

    # ------------------------------------------------ pass i andra enheter (fasta)
    dagar = (h1 - h0).days
    fasta = defaultdict(list)
    externa_vy = defaultdict(list)
    externa_utanfor = defaultdict(list)
    for pid, lista in (externa or {}).items():
        if pid not in personal:
            continue
        for i, x in enumerate(lista):
            if not h0.isoformat() <= x["datum"] < h1.isoformat():
                externa_utanfor[pid].append(x)
            a, b = max(0, _min(t0, x["start"])), min(H, _min(t0, x["slut"]))
            if a >= b:
                continue
            d = (date.fromisoformat(x["datum"]) - h0).days
            fasta[pid].append({"id": str(x.get("id", i)), "start": a, "slut": b, "dag": max(0, min(dagar - 1, d)),
                               "arbetsminuter": max(0, min(int(x.get("netto") or b - a), b - a)), "dygnsdel": x.get("dygnsdel")})
            externa_vy[pid].append({k: x.get(k) for k in ("datum", "start", "slut", "dygnsdel", "enhet")})

    # ------------------------------------------------ personer
    tk = float(inst["timkostnad_kr"])
    tk_person = {pid: float(p.get("timkostnad_kr") or tk) for pid, p in personal.items()}
    folk = []
    grunddelar = {pid: tuple(p.get("dygnsdelar") or ("morgon", "kvall")) for pid, p in personal.items()}
    for pid, p in personal.items():
        bryt = _hhmm(p.get("dygnsbryt") or brytpunkter.get(pid) or ("06:45" if grunddelar[pid] == ("natt",) else "15:00"))
        folk.append((pid, bryt, False))
    for vid, v in vikarier.items():
        folk.append((vid, dagbryt, True))
        tk_person[vid] = float(v.get("timkostnad_kr") or tk)
    regl = {**validate.STANDARD, **regler}
    # längre referensperioder: kalenderår (mertid/övertid) och beräkningsperiod (genomsnittlig veckoarbetstid)
    extra_hist = faktisk_extra(historik)
    perioder = _referensperioder(h0, h1, inst["berakningsperiod_manader"])
    plan_utanfor = defaultdict(int)  # (person, period-index) -> planerade minuter i perioden utanför horisonten
    for i, (typ, pa, pb) in enumerate(perioder):
        if typ != "berakningsperiod":
            continue
        try:
            ref = [x for x in generera_daterade_pass(aktiveringar, korningar, pa, pb - timedelta(days=1))
                   if not (h0.isoformat() <= x["datum"] < h1.isoformat())]
        except Planeringsfel:
            ref = []
        for x in ref:
            plan_utanfor[(x["person_id"], i)] += max(0, _grund_pass(x["pass"]) + _sommartid(x["start"], x["slut"]))
    referens = defaultdict(list)
    data_personal = []
    # periodläget: bas = arbetstid i perioden enligt läget efter störningarna (frånvarons pass räknas inte, så den
    # som har semester, utbildning eller annan ledighet behöver inte ta igen tiden; semester och utbildning
    # räknas som arbetstid med passets tid i grundschemat)
    saldo_bas, saldo_granser, saldo_info = {}, {}, {}
    if period_lage:
        egna = (inst.get("saldo") or {})
        forslag = saldo_forslag or {}
        ram = int(inst["saldo_minuter"])
        for pid in personal:
            bas = sum(m["netto"] for m in slots if m["i_period"] and m["grund"] == pid and not m["franvaro"])
            kredit = defaultdict(int)
            for m in slots:
                if m["i_period"] and m["grund"] == pid and m["franvaro"] and m["franvaro"] not in ("vakans", "vakant_tjanst"):
                    kredit[m["franvaro"]] += m["netto"]
            in_ = egna.get(pid)
            if in_ is None:
                in_ = forslag.get(pid, 0)
            try:
                in_ = int(round(float(in_)))
            except (TypeError, ValueError):
                raise Omplaneringsfel(f"Saldot för {pid} måste vara ett tal i minuter.")
            lo, hi = min(-ram - in_, 0), max(ram - in_, 0)
            saldo_bas[pid], saldo_granser[pid] = bas, (lo, hi)
            saldo_info[pid] = {"ingaende": in_, "forslag": int(forslag.get(pid, 0)), "bas_minuter": bas, "kredit": dict(kredit),
                               "arbetstid_minuter": kredit.get("semester", 0) + kredit.get("utbildning", 0),
                               "min_minuter": max(0, bas + lo), "max_minuter": bas + hi}
    for pid, bryt, vik in folk:
        fonster = [{"start": lok(d, bryt), "slut": lok(d + 1, bryt), "minuter": smart_repair.DYGNSVILA}
                   for d in range(dagar) if lok(d + 1, bryt) <= H]
        fonster += [{"start": lok(w * 7, vb), "slut": lok((w + 1) * 7, vb), "minuter": veckovila}
                    for w in range(dagar // 7) if lok((w + 1) * 7, vb) <= H]
        gr = []
        if vik:
            v = vikarier[pid]
            maxp = int(v.get("max_pass") or 5)
            maximum = maxp * 600
            for w in range(dagar // 7):
                gr.append({"start": lok(w * 7), "slut": lok((w + 1) * 7), "max_minuter": min(2400, int(inst["max_minuter_vecka"]))})
            rate = 0
            plan = 0
        else:
            plan = planerat[pid]
            if period_lage:
                # arbetstiden balanseras över perioden: saldo in + (arbetat − bas) ska ligga inom ±saldo_minuter
                lo, hi = saldo_granser[pid]
                pa_, pb_ = lok((start - h0).days), lok((slut - h0).days + 1)
                maximum = plan + max(0, hi)
                for w in range(dagar // 7):
                    # aldrig under personens eget grundschema (till exempel nattpersonal med över 48 h en vecka)
                    gr.append({"start": lok(w * 7), "slut": lok((w + 1) * 7),
                               "max_minuter": max(vecko_ord[(pid, w)], int(inst["max_minuter_vecka"]))})
                gr.append({"start": pa_, "slut": pb_, "max_minuter": max(0, saldo_bas[pid] + hi)})
                golv = [{"start": pa_, "slut": pb_, "min_minuter": max(0, saldo_bas[pid] + lo)}] if saldo_bas[pid] + lo > 0 else []
                rate = 0
            else:
                maximum = plan + int(inst["max_extra_minuter_period"])
                for w in range(dagar // 7):
                    tak = min(int(inst["max_minuter_vecka"]), vecko_ord[(pid, w)] + int(inst["max_extra_minuter_vecka"]))
                    # taket följer grundschemat, inte pass som flyttats i faktisk planering, och är aldrig lägre än grunden
                    gr.append({"start": lok(w * 7), "slut": lok((w + 1) * 7), "max_minuter": max(vecko_ord[(pid, w)], tak)})
                grad = float(personal[pid].get("grad", 1))
                faktor = inst["overtidsfaktor"] if grad >= 0.999 else inst["mertidsfaktor"]
                rate = round(tk_person[pid] * faktor * 100 / 60)
            # referensperioder: det som redan är använt utanför horisonten minskar utrymmet i den
            for i, (typ, pa, pb) in enumerate(perioder):
                da, db_ = max(pa, h0), min(pb, h1)
                if da >= db_:
                    continue
                ia, ib = lok((da - h0).days), lok((db_ - h0).days)
                inne = sum(x for (q, d), x in planerat_dag.items() if q == pid and da.isoformat() <= d < db_.isoformat())
                utanfor_extra = sum(x for d, x in extra_hist.get(pid, {}).items()
                                    if pa.isoformat() <= d < pb.isoformat() and not (h0.isoformat() <= d < h1.isoformat()))
                if typ == "ar" and period_lage:
                    continue  # periodomplanering ger ingen mertid eller övertid
                if typ == "ar":
                    tak_ = int(inst["max_extra_minuter_ar"])
                    kvar = tak_ - utanfor_extra
                    gr.append({"start": ia, "slut": ib, "max_minuter": max(0, inne + max(0, kvar))})
                    referens[pid].append({"typ": "ar", "fran": pa.isoformat(), "till": (pb - timedelta(days=1)).isoformat(),
                                          "tak_minuter": tak_, "anvant_minuter": utanfor_extra, "kvar_minuter": max(0, kvar),
                                          "planerat_i_horisont": inne})
                else:
                    tak_ = round(int(inst["max_snitt_minuter_vecka"]) * (pb - pa).days / 7)
                    utanfor = plan_utanfor[(pid, i)] + utanfor_extra + sum(
                        x["netto"] for x in externa_utanfor[pid] if pa.isoformat() <= x["datum"] < pb.isoformat()
                    )
                    gr.append({"start": ia, "slut": ib, "max_minuter": max(0, tak_ - utanfor)})
                    referens[pid].append({"typ": "berakningsperiod", "fran": pa.isoformat(), "till": (pb - timedelta(days=1)).isoformat(),
                                          "tak_minuter": tak_, "anvant_minuter": utanfor, "kvar_minuter": max(0, tak_ - utanfor),
                                          "planerat_i_horisont": inne})
        fr = [(a, b) for a, b, _ in franvaro.get(pid, []) + franvaro_godk.get(pid, [])] + pass_sparr.get(pid, [])
        if pid in vakant_tjanst:
            fr.append((lok((start - h0).days), lok((slut - h0).days + 1)))
        rad = {"id": pid, "tillganglig": [[0, H]], "franvaro": [list(x) for x in fr],
               "vilofonster": fonster, "max_arbetsminuter": maximum, "arbetstidsgranser": gr,
               "planerade_minuter": plan, "merkostnad_ore_per_minut": rate}
        if not vik and period_lage and golv:
            rad["arbetstidsgolv"] = golv
        if not vik:
            rad["fasta_pass"] = fasta.get(pid, [])
            # lokala regler (inte avtal): högst block_max arbetsdagar i följd, nätter och kvällar i rad, block minst 2 dagar
            dr = []
            if int(regl.get("block_max") or 0):
                dr.append({"regel": "BLOCK_MAX", "max_i_rad": int(regl["block_max"])})
            if grunddelar[pid] == ("natt",) and int(regl.get("natt_max_i_rad") or 0):
                dr.append({"regel": "NATT_I_RAD", "max_i_rad": int(regl["natt_max_i_rad"]), "dygnsdel": "natt"})
            if int(regl.get("kvall_max_i_rad") or 0) and regl.get("kvall_i_rad_typ") == "hard":
                dr.append({"regel": "KVALL_I_RAD", "max_i_rad": int(regl["kvall_max_i_rad"]), "dygnsdel": "kvall"})
            if int(regl.get("block_min") or 0) >= 2 and not inst["tillat_enstaka_pass"]:
                dr.append({"regel": "BLOCK_MIN"})
            rad["dagregler"] = dr
        data_personal.append(rad)

    # ------------------------------------------------ lediga helger (varannan helg, regel 5 och 5b)
    hs, he = validate.veckotid(regl["helg_start"]), validate.veckotid(regl["helg_slut"])
    grupper, lediga_helger = [], defaultdict(list)
    for pid, pers in personal.items():
        extra = int(pers.get("extra_helgpass") or 0)
        extra_sids = []
        for w in range(dagar // 7):
            wa, wb = lok(w * 7, hs), min(H, lok((w + 1) * 7, he))
            arbetar = any(m["grund"] == pid and _overlapp(wa, wb, _min(t0, m["start"]), _min(t0, m["slut"])) for m in slots) \
                or any(_overlapp(wa, wb, f["start"], f["slut"]) for f in fasta.get(pid, []))
            if arbetar:
                continue
            fre = (h0 + timedelta(days=w * 7 + 4)).isoformat()
            vecka = (h0 + timedelta(days=w * 7)).isocalendar()[1]
            lediga_helger[pid].append(fre)
            helgpass, fredag = [], []
            for m in slots:
                if m["grund"] == pid or not m["i_period"]:
                    continue
                ma, mb = _min(t0, m["start"]), _min(t0, m["slut"])
                if regl["ingen_fredagskvall_fore_ledig_helg"] and m["datum"] == fre and m["dygnsdel"] in ("kvall", "natt"):
                    fredag.append(m["id"])
                elif _overlapp(wa, wb, ma, mb):
                    (helgpass if date.fromisoformat(m["datum"]).weekday() >= 5 and extra else fredag if extra else helgpass).append(m["id"])
            if fredag and extra:
                grupper.append({"id": f"fredag:{pid}:{w}", "person": pid, "pass": fredag, "max": 0, "regel": "HELG",
                                "text": f"ledig helg vecka {vecka} enligt grundschemat: inget pass fredag kväll eller in i helgen (lokal regel)"})
            elif fredag:
                helgpass += fredag
            if helgpass:
                grupper.append({"id": f"helg:{pid}:{w}", "person": pid, "pass": helgpass, "max": 1 if extra else 0, "regel": "HELG",
                                "text": f"ledig helg vecka {vecka} enligt grundschemat (varannan helg, lokal regel)"
                                        + (f"; högst ett extra helgpass" if extra else "")})
                if extra:
                    extra_sids += helgpass
        if extra and extra_sids:
            grupper.append({"id": f"extra_helg:{pid}", "person": pid, "pass": extra_sids, "max": extra, "regel": "HELG",
                            "text": f"högst {extra} extra helgpass (undantag för medarbetaren)"})

    # ------------------------------------------------ kandidater
    komp = {pid: set(p.get("kompetenser") or []) for pid, p in personal.items()}
    komp.update({vid: set(v.get("kompetenser") or []) for vid, v in vikarier.items()})
    delar_for = {pid: set(d) for pid, d in grunddelar.items()}
    delar_for.update({vid: set(v.get("dygnsdelar") or ("morgon", "kvall")) for vid, v in vikarier.items()})
    grund_per_person_dag = defaultdict(set)
    for m in slots:
        if m["grund"]:
            grund_per_person_dag[m["grund"]].add((m["datum"], m["dygnsdel"]))
    team_for = {p["id"]: p.get("team") or p.get("hemteam") for p in indata["personal"]}
    prognos = float(ob.STANDARD_PROGNOS if indata.get("ob_prognos_procent") is None else indata["ob_prognos_procent"])
    ob_info = {"kr": 0.0, "prognos": False, "saknar_niva": False}
    data_pass = []
    for m in slots:
        a, b = _min(t0, m["start"]), _min(t0, m["slut"])
        ob_kr, ob_prognos = 0.0, False
        if inst["ob"] and m["i_period"]:
            o = ob.pass_kr(m["datum"], m["start"][11:16], m["slut"][11:16], m["rast"], prognos)
            ob_kr, ob_prognos = o["kr"], o["prognos"]
            ob_info["prognos"] |= ob_prognos
            ob_info["saknar_niva"] |= o["saknar_niva"]
        m["ob_kr"] = round(ob_kr, 2)
        kand, ute = [], []
        for pid, _, vik in folk:
            if m["last"]:
                if pid == m["grund"]:
                    kand.append({"person": pid, "kostnad_ore": 0, "kontinuitetspoang": 0})
                continue
            if pid == m["grund"]:
                kand.append({"person": pid, "kostnad_ore": 0, "kontinuitetspoang": 0})
                continue
            if pid in lasta_personer:
                ute.append({"person": pid, "orsak": "medarbetaren är låst och får inga nya pass"})
                continue
            if m["dygnsdel"] not in delar_for[pid]:
                ute.append({"person": pid, "orsak": f"arbetar inte {DELNAMN.get(m['dygnsdel'], m['dygnsdel']).lower()}"})
                continue
            if m["kompetens"] and m["kompetens"] not in komp[pid]:
                ute.append({"person": pid, "orsak": f"saknar kompetensen {m['kompetens']}"})
                continue
            if vik:
                cost = round(m["netto"] * tk_person[pid] * inst["vikariefaktor"] * 100 / 60 + ob_kr * 100)
                kont = 5
            else:
                cost = round(ob_kr * 100)  # OB för passet; mertid/övertid räknas per person utöver planerad tid
                d = date.fromisoformat(m["datum"])
                granne = any((x.isoformat(), m["dygnsdel"]) in grund_per_person_dag[pid]
                             for x in (d - timedelta(days=1), d + timedelta(days=1)))
                kont = 1 if granne else 2
                if m["grund"] and team_for.get(m["grund"]) and team_for.get(pid) and team_for[m["grund"]] != team_for[pid]:
                    kont += 1
            kand.append({"person": pid, "kostnad_ore": int(cost), "kontinuitetspoang": int(kont)})
        data_pass.append({"id": m["id"], "start": a, "slut": b, "arbetsminuter": min(m["netto"], max(1, b - a)) or 1,
                          "grund": m["grund"], "dag": (date.fromisoformat(m["datum"]) - h0).days, "dygnsdel": m["dygnsdel"],
                          "last": m["last"], "valfri": m["valfri"], "kandidater": kand, "uteslutna": ute,
                          "andringsvikt": 1})

    # kompetenskrav per dag och dygnsdel i perioden (mjukt mål direkt efter vakanser)
    krav = []
    for i in range((slut - start).days + 1):
        d = start + timedelta(days=i)
        for kid, kompetens, del_, n in _kompetenskrav_dag(indata, d):
            ids = [m["id"] for m in slots if m["datum"] == d.isoformat() and m["dygnsdel"] == del_ and not m["valfri"]]
            if ids:
                krav.append({"id": f"{kid}:{d.isoformat()}:{del_}", "kompetens": kompetens, "pass": ids,
                             "personer": sorted(pid for pid, k in komp.items() if kompetens in k), "minst": n})

    data = {"horisont": [0, H], "personal": data_personal, "pass": data_pass, "kompetenskrav": krav, "grupper": grupper}
    return {"data": data, "meta": meta, "t0": h0.isoformat(), "fran": start.isoformat(), "till": slut.isoformat(),
            "horisont": [h0.isoformat(), h1.isoformat()], "behov": {f"{k[0]}|{k[1]}": v for k, v in behov_dag.items()},
            "installningar": {k: v for k, v in inst.items() if k != "vikarier"}, "vikarier": list(vikarier.values()),
            "personal": [{"id": p["id"], "grad": p.get("grad", 1), "dygnsdelar": list(grunddelar[p["id"]]),
                          "kompetenser": sorted(komp[p["id"]]), "team": team_for.get(p["id"])} for p in indata["personal"]],
            "externa": dict(externa_vy), "referens": dict(referens), "lediga_helger": dict(lediga_helger),
            "lokala_regler": {"block_max": regl.get("block_max"), "natt_max_i_rad": regl.get("natt_max_i_rad"),
                              "kvall_max_i_rad": regl.get("kvall_max_i_rad") if regl.get("kvall_i_rad_typ") == "hard" else None,
                              "block_min": None if inst["tillat_enstaka_pass"] else regl.get("block_min"),
                              "helg": True, "fredagskvall": bool(regl["ingen_fredagskvall_fore_ledig_helg"])},
            "avvikelser": (["Enstaka extrapass tillåts i den här omplaneringen (lokal regel om block minst 2 dagar är avstängd)."]
                           if inst["tillat_enstaka_pass"] and int(regl.get("block_min") or 0) >= 2 else []),
            "ob": ob_info, "tidszon": "Europe/Stockholm" if TZ else None, "timkostnad_person": tk_person,
            "rastregel": {"grans": int(regl["rast_grans_minuter"]), "minuter": int(regl["rast_minuter"])},
            "lage": inst["lage"], "saldo": saldo_info if period_lage else None,
            "indata": indata}


def daterad_plan(aktiveringar, korningar, h0, h1, historik=None):
    """Enhetens planering på datum [h0, h1): grundschemat med godkända omplaneringar (faktisk planering).

    Används för att visa pass i andra enheter för samma medarbetare. Ger [{id, person, datum, start, slut,
    netto, dygnsdel}] med lokala ISO-tider. Frånvaro och vakanser i faktisk planering tar bort passet.
    """
    try:
        daterade = generera_daterade_pass(aktiveringar, korningar, h0, h1 - timedelta(days=1))
    except Planeringsfel as e:
        raise Omplaneringsfel(str(e)) from e
    pass_ = {}
    for p in daterade:
        if not (h0.isoformat() <= p["datum"] < h1.isoformat()):
            continue
        pass_[p["id"]] = {"id": p["id"], "person": p["person_id"], "datum": p["datum"], "start": p["start"], "slut": p["slut"],
                          "netto": max(0, _grund_pass(p["pass"]) + _sommartid(p["start"], p["slut"])),
                          "dygnsdel": p.get("dygnsdel") or (p.get("pass") or {}).get("dygnsdel")}
    grund_id = set(pass_)
    for g in historik or []:
        for sid, m in (g.get("meta") or {}).items():
            if not m.get("i_period") or not (h0.isoformat() <= m["datum"] < h1.isoformat()):
                continue
            if sid not in grund_id and not sid.startswith("ny:"):
                continue  # grundpassets aktivering har ersatts
            pid = (g.get("plan") or {}).get(sid)
            if pid is None:
                pass_.pop(sid, None)
            else:
                pass_[sid] = {"id": sid, "person": pid, "datum": m["datum"], "start": m["start"], "slut": m["slut"],
                              "netto": int(m["netto"]), "dygnsdel": m["dygnsdel"]}
    return sorted(pass_.values(), key=lambda x: (x["start"], x["id"]))


def fore(underlag):
    """Planen efter störningarna men före omplaneringen: frånvarande lämnar sina pass."""
    return {sid: (None if m["franvaro"] else m["grund"]) for sid, m in underlag["meta"].items()}


def kapacitet(underlag, plan):
    """Behov mot bemannade per dag och dygnsdel i perioden: under- och överkapacitet."""
    rader = []
    raknat = Counter()
    for sid, pid in plan.items():
        m = underlag["meta"][sid]
        if pid and m["i_period"] and m["dygnsdel"] in DELAR:
            raknat[(m["datum"], m["dygnsdel"])] += 1
    for nyckel, b in sorted(underlag["behov"].items()):
        ds, del_ = nyckel.split("|")
        n = raknat[(ds, del_)]
        rader.append({"datum": ds, "dygnsdel": del_, "helg": date.fromisoformat(ds).weekday() >= 5,
                      "veckodag": DAGNAMN[date.fromisoformat(ds).weekday()], "behov": b["behov"],
                      "ordinarie_behov": b["ordinarie"], "bemannade": n, "diff": n - b["behov"]})
    return rader


def _sammanfatta_kap(rader):
    ut = {}
    for grupp, filt in (("dag", lambda r: r["dygnsdel"] == "morgon" and not r["helg"]),
                        ("kvall", lambda r: r["dygnsdel"] == "kvall" and not r["helg"]),
                        ("natt", lambda r: r["dygnsdel"] == "natt" and not r["helg"]),
                        ("helg", lambda r: r["helg"])):
        v = [r for r in rader if filt(r)]
        ut[grupp] = {"under": sum(-r["diff"] for r in v if r["diff"] < 0), "over": sum(r["diff"] for r in v if r["diff"] > 0),
                     "behov": sum(r["behov"] for r in v)}
    return ut


def granska_plan(underlag, plan):
    """Fristående regelkontroll (validate.py) av den datumlagda planen: dygnsvila, veckovila och rast."""
    t0 = date.fromisoformat(underlag["horisont"][0])
    dagar = (date.fromisoformat(underlag["horisont"][1]) - t0).days
    indata = copy.deepcopy(underlag["indata"])
    personal = [{"id": p["id"], "grad": p["grad"], "dygnsdelar": p["dygnsdelar"]} for p in underlag["personal"]]
    personal += [{"id": v["id"], "grad": 1.0, "dygnsdelar": list(v.get("dygnsdelar") or ["morgon", "kvall"])}
                 for v in underlag["vikarier"]]
    ind = {"veckor": dagar // 7, "cykliskt": False, "personal": personal, "regler": indata.get("regler") or {},
           "behov": {}}
    schema = {p["id"]: [None] * dagar for p in personal}
    for sid, pid in plan.items():
        if not pid:
            continue
        m = underlag["meta"][sid]
        d = (date.fromisoformat(m["datum"]) - t0).days
        if not 0 <= d < dagar:
            continue
        s, e = m["start"][11:16], m["slut"][11:16]
        schema[pid][d] = {"start": s, "slut": e, "dygnsdel": m["dygnsdel"], "rast": m["rast"], "netto": m["netto"],
                          "maltidsuppehall": m["dygnsdel"] == "natt" and not m["rast"]}
    g = validate.kontrollera(ind, {"schema": schema})
    return [b for b in g["brott"] if b["regel"] in ("DYGNSVILA", "VECKOVILA", "RAST")]


def placera_raster(underlag, plan, steg=15):
    """Placera rasten i varje bemannat pass i perioden (lag: rast efter högst fem timmars arbete).

    Rasten får bara ligga så att ingen arbetsdel blir längre än gränsen (standard 5 h). Inom det fönstret
    sprids rasterna så att så få som möjligt har rast samtidigt i samma dygnsdel, och helst mitt i passet.
    Pass med måltidsuppehåll (natt utan rast) får ingen rast. Returnerar {pass: {start, slut} | None}.
    """
    meta = underlag["meta"]
    grans = (underlag.get("rastregel") or {}).get("grans", 300)
    ut, lagda = {}, defaultdict(list)  # (datum-del) -> [(a, b)]
    t0 = datetime.fromisoformat(underlag["horisont"][0] + "T00:00")
    kandidater = []
    for sid, pid in plan.items():
        m = meta[sid]
        if not pid or not m["i_period"] or not m.get("rast"):
            continue
        a, b = _min(t0, m["start"]), _min(t0, m["slut"])
        r = int(m["rast"])
        tidigast, senast = max(a, b - r - grans), min(a + grans, b - r)
        kandidater.append((senast - tidigast, sid, a, b, r, tidigast, senast))
    for _, sid, a, b, r, tidigast, senast in sorted(kandidater):
        m = meta[sid]
        if tidigast > senast:
            ut[sid] = None  # går inte att placera; regelkontrollen visar brottet
            continue
        mitt = (a + b - r) // 2
        val = [t for t in range(tidigast, senast + 1, steg)] or [tidigast]
        if senast not in val:
            val.append(senast)
        nyckel = (m["datum"], m["dygnsdel"])
        basta = min(val, key=lambda t: (sum(1 for x, y in lagda[nyckel] if x < t + r and t < y), abs(t - mitt)))
        lagda[nyckel].append((basta, basta + r))
        s0 = datetime.fromisoformat(m["start"])
        ut[sid] = {"start": (s0 + timedelta(minutes=basta - a)).isoformat(timespec="minutes"),
                   "slut": (s0 + timedelta(minutes=basta - a + r)).isoformat(timespec="minutes")}
    return ut


def granska_raster(underlag, plan, raster):
    """Oberoende kontroll av placerade raster: inom passet, rätt längd och ingen arbetsdel över gränsen."""
    meta = underlag["meta"]
    grans = (underlag.get("rastregel") or {}).get("grans", 300)
    fel = []
    for sid, pid in plan.items():
        m = meta[sid]
        if not pid or not m["i_period"]:
            continue
        a, b = datetime.fromisoformat(m["start"]), datetime.fromisoformat(m["slut"])
        langd = (b - a).total_seconds() / 60
        r = (raster or {}).get(sid)
        if not m.get("rast"):
            if langd > grans and m["dygnsdel"] != "natt":
                fel.append({"regel": "RAST", "niva": "lag", "person": pid, "text": f"{m['datum']} {m['start'][11:16]}–{m['slut'][11:16]}: över {grans / 60:g} h utan rast."})
            continue
        if not r:
            fel.append({"regel": "RAST", "niva": "lag", "person": pid, "text": f"{m['datum']} {m['start'][11:16]}–{m['slut'][11:16]}: rasten kan inte placeras."})
            continue
        ra, rb = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["slut"])
        fore_, efter_ = (ra - a).total_seconds() / 60, (b - rb).total_seconds() / 60
        if ra < a or rb > b or (rb - ra).total_seconds() / 60 < int(m["rast"]) or fore_ > grans or efter_ > grans:
            fel.append({"regel": "RAST", "niva": "lag", "person": pid,
                        "text": f"{m['datum']} {m['start'][11:16]}–{m['slut'][11:16]}: rasten {r['start'][11:16]}–{r['slut'][11:16]} ger arbete över {grans / 60:g} h i följd."})
    return fel


def konsekvenser(underlag, fore_plan, efter_plan, resultat=None):
    """Behov, arbetsmiljö, ekonomi och kvalitet för en plan jämfört med läget efter störningarna."""
    meta, inst = underlag["meta"], underlag["installningar"]
    period = {sid for sid, m in meta.items() if m["i_period"]}
    vik = {v["id"] for v in underlag["vikarier"]}
    grad = {p["id"]: float(p["grad"]) for p in underlag["personal"]}

    def tid(plan):
        t = Counter()
        for sid, pid in plan.items():
            if pid:
                t[pid] += meta[sid]["netto"]
        return t

    def vak(plan):
        return [sid for sid in period if plan[sid] is None and not meta[sid]["valfri"]]

    tf, te = tid(fore_plan), tid(efter_plan)
    planerat = Counter()
    for sid, m in meta.items():
        ord_ = m.get("grundschema_person", m["grund"])
        if ord_:
            planerat[ord_] += m["netto"]
    andrade = [sid for sid in period if efter_plan[sid] != fore_plan[sid]]
    berorda = sorted({efter_plan[s] for s in andrade if efter_plan[s]} | {fore_plan[s] for s in andrade if fore_plan[s]})
    mertid = {pid: te[pid] - planerat[pid] for pid in te if pid not in vik and te[pid] > planerat[pid]}
    saldo = None
    if underlag.get("saldo"):
        # periodomplanering: ingen mertid eller övertid; skillnaden mot basen blir saldo till nästa period
        mertid = {}
        arb = Counter()
        for sid, pid in efter_plan.items():
            if pid and meta[sid]["i_period"]:
                arb[pid] += meta[sid]["netto"]
        saldo = {pid: {"ingaende": x["ingaende"], "andring": arb[pid] - x["bas_minuter"],
                       "utgaende": x["ingaende"] + arb[pid] - x["bas_minuter"], "arbetat": arb[pid], "bas": x["bas_minuter"],
                       "semester_utbildning": x["arbetstid_minuter"]}
                 for pid, x in underlag["saldo"].items()}
    tk = float(inst["timkostnad_kr"])
    tkp = underlag.get("timkostnad_person") or {}
    kr_mertid = sum(m / 60 * tkp.get(p, tk) * (inst["overtidsfaktor"] if grad.get(p, 1) >= 0.999 else inst["mertidsfaktor"])
                    for p, m in mertid.items())
    vik_min = sum(meta[s]["netto"] for s in period if efter_plan[s] in vik)
    kr_vik = sum(meta[s]["netto"] / 60 * tkp.get(efter_plan[s], tk) * inst["vikariefaktor"] for s in period if efter_plan[s] in vik)
    # OB för pass som får en annan person än planerat (den frånvarandes OB ingår inte; den är inte merkostnad här)
    kr_ob = sum(meta[s].get("ob_kr") or 0 for s in andrade if efter_plan[s] and efter_plan[s] != meta[s]["grund"]
                and (saldo is None or efter_plan[s] in vik))  # i periodläget flyttas egen personals OB bara mellan personer
    # referensperioder: minsta kvarvarande utrymme efter planen
    ref_kvar = None
    t0r = date.fromisoformat(underlag["horisont"][0])
    for pid, lista in (underlag.get("referens") or {}).items():
        for r in lista:
            arb = sum(meta[s]["netto"] for s, q in efter_plan.items() if q == pid and r["fran"] <= meta[s]["datum"] <= r["till"]
                      and meta[s]["datum"] < underlag["horisont"][1] and meta[s]["datum"] >= t0r.isoformat())
            if r["typ"] == "ar":
                kvar = r["kvar_minuter"] - max(0, arb - r["planerat_i_horisont"])
            else:
                kvar = r["kvar_minuter"] - arb
            if ref_kvar is None or kvar < ref_kvar[0]:
                ref_kvar = (kvar, pid, r["typ"])
    helg_extra = sum(1 for s in andrade if meta[s]["helg"] and efter_plan[s] and efter_plan[s] != meta[s]["grund"])
    # kortaste vila mellan två pass för de berörda
    t0 = datetime.fromisoformat(underlag["horisont"][0] + "T00:00")
    kortast = None
    for pid in berorda:
        tider = sorted((_min(t0, meta[s]["start"]), _min(t0, meta[s]["slut"])) for s, p in efter_plan.items() if p == pid)
        for (a1, b1), (a2, b2) in zip(tider, tider[1:]):
            kortast = (a2 - b1) if kortast is None else min(kortast, a2 - b1)
    bemannade = [s for s in period if efter_plan[s] and not meta[s]["valfri"]]
    ordinarie = [s for s in bemannade if efter_plan[s] == meta[s]["grund"]]
    nya_dygnsdel = sum(1 for s in andrade if efter_plan[s] and efter_plan[s] not in vik and meta[s]["dygnsdel"] and
                       not any(m["grund"] == efter_plan[s] and m["dygnsdel"] == meta[s]["dygnsdel"] for m in meta.values()))
    kap = kapacitet(underlag, efter_plan)
    ut = {
        "behov": {"vakanser_fore": len(vak(fore_plan)), "vakanser": len(vak(efter_plan)),
                  "tackta": len(vak(fore_plan)) - len(vak(efter_plan)),
                  "tackningsgrad": round(100 * (1 - len(vak(efter_plan)) / max(1, len([s for s in period if not meta[s]["valfri"]]))), 1),
                  "kompetensbrist": sum(k["saknas"] for k in (resultat or {}).get("kompetensbrist", [])),
                  "kapacitet": _sammanfatta_kap(kap)},
        "arbetsmiljo": {"andrade_pass": len(andrade), "berorda_personer": len(berorda),
                        "mertid_personer": len(mertid), "max_mertid_h": round(max(mertid.values(), default=0) / 60, 1),
                        "kortaste_vila_h": round(kortast / 60, 1) if kortast is not None else None,
                        "extra_helgpass": helg_extra, "pass_pa_ovan_dygnsdel": nya_dygnsdel,
                        "referens_minsta_kvar_h": round(ref_kvar[0] / 60, 1) if ref_kvar else None,
                        "referens_typ": ref_kvar[2] if ref_kvar else None},
        "ekonomi": {"mertid_h": round(sum(mertid.values()) / 60, 1), "vikarie_h": round(vik_min / 60, 1),
                    "ob_kr": round(kr_ob), "ob_prognos": bool((underlag.get("ob") or {}).get("prognos")),
                    "merkostnad_kr": round(kr_mertid + kr_vik + kr_ob), "timkostnad_kr": tk,
                    "individuell_timkostnad": any(v != tk for v in tkp.values()),
                    "schablon": not underlag["indata"].get("timkostnad_kr")},
        "kvalitet": {"ordinarie_andel": round(100 * len(ordinarie) / max(1, len(bemannade)), 1),
                     "vikariepass": sum(1 for s in period if efter_plan[s] in vik),
                     "kontinuitetspoang": (resultat or {}).get("kontinuitetspoang")},
    }
    if saldo:  # bara i periodomplanering
        ut["saldo"] = saldo
        ut["saldo_max_h"] = round(max(abs(x["utgaende"]) for x in saldo.values()) / 60, 1)
    return ut


def optimera(underlag, profiler=("stabilitet", "ekonomi", "kontinuitet", "balanserad"), tid_per_steg=2.0,
             vikter=None, avvagning=True, max_punkter=6):
    """Kör Smart Repair för profilerna och utvärdera varje förslag. Ändrar ingenting."""
    data, meta = underlag["data"], underlag["meta"]
    f = fore(underlag)
    fel_fore = smart_repair.kontrollera(data, {**f})
    brott_fore = granska_plan(underlag, f) + granska_raster(underlag, f, placera_raster(underlag, f))
    texter_fore = {(b["person"], b["text"]) for b in brott_fore}
    ut = {"fore": {"plan": f, "kapacitet": kapacitet(underlag, f), "raster": placera_raster(underlag, f),
                   "konsekvenser": konsekvenser(underlag, f, f), "kontroll": fel_fore},
          "alternativ": {}, "avvagning": None}
    startforslag = (smart_repair.snabbforslag(data) or {}) if profiler or avvagning else {}
    for profil in profiler:
        r = smart_repair.reparera(data, profil, tid_per_steg, vikter if profil == "balanserad" else None,
                                 startforslag=startforslag)
        if "forslag" in r:
            plan = r["forslag"]
            r["raster"] = placera_raster(underlag, plan)
            brott = [b for b in granska_plan(underlag, plan) + granska_raster(underlag, plan, r["raster"])
                     if (b["person"], b["text"]) not in texter_fore]
            r["konsekvenser"] = konsekvenser(underlag, f, plan, r)
            r["kapacitet"] = kapacitet(underlag, plan)
            r["regelkontroll"] = brott
            r["andringar"] = [{**d, "fore_plan": f[d["pass"]]} for d in r["andringar"]]
            r["andrade_mot_fore"] = [sid for sid in plan if plan[sid] != f[sid] and meta[sid]["i_period"]]
            if brott:
                r["status"] = "VALIDERINGSFEL"
        r["profiltext"] = smart_repair.PROFILTEXT[profil]
        ut["alternativ"][profil] = r
    if avvagning:
        a = smart_repair.avvagning(data, tid_per_steg, max_punkter, startforslag=startforslag)
        for p in a.get("punkter", []):
            plan = p["forslag"]
            p["antal_vakanser"] = p["vakanser"]
            p["vakanser"] = [sid for sid, pid in plan.items() if pid is None and not meta[sid]["valfri"]]
            p["kompetensbrist"] = smart_repair.kompetensbrist(data, plan)
            p["konsekvenser"] = konsekvenser(underlag, f, plan, p)
            p["kapacitet"] = kapacitet(underlag, plan)
            p["blockerande"] = smart_repair.forklara_vakanser(data, plan)
            p["raster"] = placera_raster(underlag, plan)
            p["regelkontroll"] = [b for b in granska_plan(underlag, plan) + granska_raster(underlag, plan, p["raster"])
                                  if (b["person"], b["text"]) not in texter_fore]
            p["status"] = "VALIDERINGSFEL" if p["fel"] or p["regelkontroll"] else ("OPTIMAL" if p["bevisad"] else "FEASIBLE")
            p["optimalitet"] = "bevisad" if p["bevisad"] else "genomforbar"
            p["andrade_mot_fore"] = [sid for sid in p["forslag"] if p["forslag"][sid] != f[sid] and meta[sid]["i_period"]]
        ut["avvagning"] = a
    return ut


def holly_kontext(underlag, utfall, vald=None):
    """Strukturerat underlag för Holly (förklarande assistent). Inga namn, inga instruktioner, inga ändringar."""
    alt = utfall.get("alternativ") or {}
    return {
        "version": 1,
        "syfte": "Förklara omplaneringens alternativ för en chef. Förslagen kräver godkännande och ändrar inte grundschemat.",
        "period": {"fran": underlag["fran"], "till": underlag["till"]},
        "fore": utfall["fore"]["konsekvenser"],
        "alternativ": {p: {"status": r.get("status"), "optimalitet": r.get("optimalitet"), "beskrivning": r.get("profiltext"),
                           "konsekvenser": r.get("konsekvenser"), "andrade_pass": len(r.get("andrade_mot_fore") or []),
                           "vakanser": [{"pass": s, **{k: underlag["meta"][s][k] for k in ("datum", "dygnsdel", "start", "slut")},
                                         "hinder": (r.get("blockerande") or {}).get(s, [])[:5]} for s in r.get("vakanser") or []
                                        if underlag["meta"][s]["i_period"]]}
                       for p, r in alt.items()},
        "vald_profil": vald,
        "regler": "Hårda regler (dygnsvila 11 h, veckovila 36 h, arbetstidsgränser, frånvaro, låsta pass) viktas aldrig bort.",
    }


def vy(underlag):
    """Det gränssnittet behöver av underlaget (utan solverdata och enhetens indata)."""
    return {k: underlag.get(k) for k in ("meta", "t0", "fran", "till", "horisont", "behov", "installningar", "vikarier", "personal",
                                         "externa", "referens", "lediga_helger", "lokala_regler", "avvikelser", "ob", "tidszon",
                                         "rastregel", "lage", "saldo")}


def valt_alternativ(utfall, vald):
    vald = vald or {}
    if vald.get("punkt") is not None:
        punkter = (utfall.get("avvagning") or {}).get("punkter") or []
        i = vald["punkt"]
        return punkter[i] if 0 <= i < len(punkter) else None
    return (utfall.get("alternativ") or {}).get(vald.get("profil") or "stabilitet")


def vald_plan(utfall, vald):
    r = valt_alternativ(utfall, vald)
    return (r or {}).get("forslag")


def holly_kontext_lagrad(o):
    return {**holly_kontext(o["utfall"]["underlag"], o["utfall"], o.get("vald")),
            "omplanering": o["id"], "beslut": o.get("beslut")}
