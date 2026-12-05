"""OB enligt AB 25 § 21 mom. 1, kalenderstyrt. Översättning av schemawebb/statisk/ob.js (docs/ob.md).

Används av Smart Repair för att räkna OB i merkostnaden för ändrade pass. Samma beloppsnivåer och regler som
ob.js; `tests/test_ob_python.py` jämför de två. Belopp läggs bara till efter kontroll mot primärkälla. Efter
sista kontrollerade nivån räknas en prognos (standard 3 % per år), alltid märkt som prognos och aldrig avtal.
"""
from datetime import date, timedelta
from functools import lru_cache

NIVAER = [
    {"fran": "2025-04-01", "till": "2026-03-31", "A": 126.90, "A_natt": 152.30, "B": 66.10, "B_natt": 76.00, "C": 56.70, "D": 25.60,
     "kalla": "AB 25 § 21, fr.o.m. 2025-04-01"},
    {"fran": "2026-04-01", "till": "2027-03-31", "A": 130.70, "A_natt": 156.90, "B": 68.10, "B_natt": 78.30, "C": 58.40, "D": 26.40,
     "kalla": "AB 25 § 21, fr.o.m. 2026-04-01"},
]
STANDARD_PROGNOS = 3
DYGN = 1440
EPOK = date(1970, 1, 1)
GRANSER = [0, 6 * 60, 7 * 60, 16 * 60, 17 * 60, 18 * 60, 19 * 60, 22 * 60, DYGN]


def dagnr(y, m, d):
    return (date(y, m, 1) - EPOK).days + d - 1  # som Date.UTC: dagar utöver månaden rullar vidare


def _datum(n):
    return EPOK + timedelta(days=n)


def iso(n):
    return _datum(n).isoformat()


def veckodag(n):
    return _datum(n).weekday()


def _ar(n):
    return _datum(n).year


def _pask(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    return dagnr(y, (h + l_ - 7 * m + 114) // 31, (h + l_ - 7 * m + 114) % 31 + 1)


def _lordag_mellan(y, m, d0):
    for d in range(d0, d0 + 7):
        n = dagnr(y, m, d)
        if veckodag(n) == 5:
            return n


@lru_cache(maxsize=None)
def arsdagar(y):
    p, mids, alla = _pask(y), _lordag_mellan(y, 6, 20), _lordag_mellan(y, 10, 31)
    helg = {dagnr(y, 1, 1): "Nyårsdagen", dagnr(y, 1, 6): "Trettondedag jul", p - 2: "Långfredagen", p: "Påskdagen",
            p + 1: "Annandag påsk", dagnr(y, 5, 1): "Första maj", p + 39: "Kristi himmelsfärdsdag", p + 49: "Pingstdagen",
            dagnr(y, 6, 6): "Nationaldagen", mids: "Midsommardagen", alla: "Alla helgons dag", dagnr(y, 12, 25): "Juldagen",
            dagnr(y, 12, 26): "Annandag jul"}
    aftnar = {p - 1: "Påskafton", mids - 1: "Midsommarafton", dagnr(y, 12, 24): "Julafton", dagnr(y, 12, 31): "Nyårsafton"}
    return {"helg": helg, "aftnar": aftnar, "pask": p, "mids": mids, "alla": alla, "tretton": dagnr(y, 1, 6),
            "forsta_maj": dagnr(y, 5, 1), "kristi": p + 39, "national": dagnr(y, 6, 6)}


def helgdag(n):
    return n in arsdagar(_ar(n))["helg"]


def afton(n):
    return arsdagar(_ar(n))["aftnar"].get(n)


def _son_eller_helg(n):
    return veckodag(n) == 6 or helgdag(n)


def _vardag(n):
    return not _son_eller_helg(n)


@lru_cache(maxsize=None)
def _a_fonster(y):
    a, f = arsdagar(y), []

    def nasta_vardag(n, utom_lordag):
        d = n + 1
        while not _vardag(d) or afton(d) or (utom_lordag and veckodag(d) == 5):
            d += 1
        return d
    f.append(((a["pask"] - 3) * DYGN + 18 * 60, (a["pask"] + 2) * DYGN + 7 * 60))
    f.append(((a["mids"] - 2) * DYGN + 18 * 60, nasta_vardag(a["mids"] - 1, False) * DYGN + 7 * 60))
    for af in (dagnr(y, 12, 24), dagnr(y, 12, 31)):
        f.append(((af - 1) * DYGN + 18 * 60, nasta_vardag(af, True) * DYGN + 7 * 60))
    return f


def _i_a(t):
    y = _ar(t // DYGN)
    return any(s <= t < e for x in (y - 1, y) for s, e in _a_fonster(x))


def _i_b(n, minut):
    a, vd = arsdagar(_ar(n)), veckodag(n)

    def lik_helg(d):
        return _son_eller_helg(d) or afton(d) in ("Julafton", "Nyårsafton")
    if vd in (5, 6) or helgdag(n) or afton(n) in ("Julafton", "Nyårsafton"):
        return True
    if lik_helg(n - 1) and lik_helg(n + 1):
        return True
    if minut >= 16 * 60:
        for h in (a["tretton"], a["forsta_maj"], a["kristi"], a["national"], a["alla"], arsdagar(_ar(n) + 1)["tretton"]):
            d = h - 1
            while not _vardag(d):
                d -= 1
            if d == n:
                return True
    if minut < 7 * 60:
        if vd == 0:
            return True
        for h in (a["tretton"], a["forsta_maj"], a["kristi"], a["national"], arsdagar(_ar(n) - 1)["national"]):
            d = h + 1
            while not _vardag(d):
                d += 1
            if d == n:
                return True
    if vd == 4 and minut >= 17 * 60:
        return True
    return False


def kategori(t):
    """Kategori för en minut (absolut minut sedan 1970): A, A_natt, B, B_natt, C, D eller None."""
    n = t // DYGN
    m, vd = t - n * DYGN, veckodag(n)

    def natt_mot(pred):
        return (m >= 22 * 60 and pred(n + 1)) or (m < 6 * 60 and pred(n))
    if _i_a(t):
        return "A_natt" if natt_mot(lambda d: helgdag(d) or bool(afton(d))) else "A"
    if _i_b(n, m):
        return "B_natt" if natt_mot(lambda d: veckodag(d) >= 5 or helgdag(d)) else "B"
    if (m >= 22 * 60 and vd <= 3) or (m < 6 * 60 and 1 <= vd <= 4):
        return "C"
    if 19 * 60 <= m < 22 * 60 and vd <= 4:
        return "D"
    return None


@lru_cache(maxsize=None)
def _dag_kategorier(n):
    return tuple(kategori(n * DYGN + g) for g in GRANSER[:-1])


@lru_cache(maxsize=None)
def prognos_niva(d, procent):
    sista = NIVAER[-1]
    ar0 = int(sista["till"][:4])
    ar_d = int(d[:4]) - (1 if d[5:] < "04-01" else 0)
    steg = ar_d - ar0 + 1
    f = (1 + procent / 100) ** steg
    nv = {"fran": f"{ar0 + steg - 1}-04-01", "till": f"{ar0 + steg}-03-31", "prognos": True,
          "kalla": f"Prognos: {str(procent).replace('.', ',')} % per år från {sista['till'][:4]}-04-01 (inte avtal)"}
    for k in ("A", "A_natt", "B", "B_natt", "C", "D"):
        nv[k] = round(sista[k] * f * 100) / 100
    return nv


def niva(n, prognos=0):
    d = iso(n)
    for v in NIVAER:
        if v["fran"] <= d <= v["till"]:
            return v
    return prognos_niva(d, prognos) if prognos > 0 and d > NIVAER[-1]["till"] else None


def _minut(s):
    h, m = str(s).split(":")[:2]
    return int(h) * 60 + int(m)


def segment(n, start, slut, rast=0, prognos=0):
    """OB-segment för ett pass på dag n (dagnummer). Rasten antas ligga mitt i passet, som i ob.js."""
    s = n * DYGN + _minut(start)
    e = n * DYGN + _minut(slut)
    if e <= s:
        e += DYGN
    rast = int(rast or 0)
    r0 = round((s + e) / 2 - rast / 2)
    delar = [(s, r0), (r0 + rast, e)] if rast else [(s, e)]
    ut = []
    for a, b in delar:
        t = a
        while t < b:
            dag = t // DYGN
            m = t - dag * DYGN
            i = 0
            while GRANSER[i + 1] <= m:
                i += 1
            slut_ = min(b, dag * DYGN + GRANSER[i + 1])
            k = _dag_kategorier(dag)[i]
            if k:
                nv = niva(dag, prognos)
                if ut and ut[-1]["kat"] == k and ut[-1]["niva"] is nv and ut[-1]["manad"] == iso(dag)[:7]:
                    ut[-1]["min"] += slut_ - t
                else:
                    ut.append({"manad": iso(dag)[:7], "kat": k, "min": slut_ - t, "niva": nv})
            t = slut_
    return ut


def pass_kr(datum, start, slut, rast=0, prognos=STANDARD_PROGNOS):
    """OB i kronor för ett pass som börjar `datum` (ÅÅÅÅ-MM-DD), utan avrundning per månad."""
    d = date.fromisoformat(datum)
    kr, minuter, prog, saknar = 0.0, 0, False, False
    for x in segment((d - EPOK).days, start, slut, rast, prognos):
        minuter += x["min"]
        if x["niva"] is None:
            saknar = True
            continue
        prog |= bool(x["niva"].get("prognos"))
        kr += x["min"] / 60 * x["niva"][x["kat"]]
    return {"kr": round(kr, 2), "min": minuter, "prognos": prog, "saknar_niva": saknar}
