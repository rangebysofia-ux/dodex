"""Smart Repair, utbyggnad: sommartid, rastplacering, lokala regler (lediga helger, dagar i följd), längre
referensperioder (år och beräkningsperiod), pass i andra enheter, OB och individuell timkostnad.

Bara syntetiska id-koder från six_week_basic.json. Hårda regler och lokala regler är villkor och viktas aldrig.
"""
import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from schemamotor import omplanering, smart_repair, validate
from schemamotor.build import forbered, los

FALL = Path(__file__).resolve().parent / "fall"


@pytest.fixture(scope="module")
def schema():
    indata = json.loads((FALL / "six_week_basic.json").read_text(encoding="utf-8"))
    for n in ("beskrivning", "forvantat"):
        indata.pop(n, None)
    res = los(forbered(copy.deepcopy(indata)), 10, tyst=True)
    assert res["status"] == "OK" and not validate.kontrollera(copy.deepcopy(indata), res)["brott"]
    return indata, res


def bygg(schema, fran, till, aktiverad="2026-09-28", indata=None, **kw):
    ind, res = schema
    akt = [{"id": 1, "enhet_id": 1, "korning_id": 7, "fran_datum": aktiverad}]
    return omplanering.bygg(indata or ind, akt, {7: {"resultat": res}}, fran, till, **kw)


def pass_for(u, person, pred=lambda m: True):
    return [sid for sid, m in sorted(u["meta"].items(), key=lambda x: x[1]["start"])
            if m["grund"] == person and m["i_period"] and pred(m)]


# ---------------------------------------------------------------- sommartid

def test_sommartid_natt_blir_en_timme_langre(schema):
    """Natten mot söndag 2026-10-25 ställs klockan tillbaka: nattpasset är en timme längre i verklig tid."""
    u = bygg(schema, "2026-10-19", "2026-10-25")
    natt = [m for m in u["meta"].values() if m["datum"] == "2026-10-24" and m["dygnsdel"] == "natt"]
    assert natt and all(m["sommartid"] == 60 for m in natt)
    vanlig = [m for m in u["meta"].values() if m["datum"] == "2026-10-21" and m["dygnsdel"] == "natt"]
    assert vanlig and all(m["sommartid"] == 0 for m in vanlig) and natt[0]["netto"] == vanlig[0]["netto"] + 60
    dp = {p["id"]: p for p in u["data"]["pass"]}
    s = dp[natt[0]["id"]]
    assert s["slut"] - s["start"] == 9 * 60 + 60
    # horisonten (tre veckor) är en timme längre än 21 dygn
    assert u["data"]["horisont"][1] == 21 * 1440 + 60
    assert u["tidszon"] == "Europe/Stockholm"


def test_sommartid_var_natt_blir_kortare_och_losning_ar_giltig(schema):
    u = bygg(schema, "2027-03-22", "2027-03-28", aktiverad="2027-03-01")
    natt = [m for m in u["meta"].values() if m["datum"] == "2027-03-27" and m["dygnsdel"] == "natt"]
    assert natt and all(m["sommartid"] == -60 for m in natt)
    sid = pass_for(u, "A1")[0]
    u = bygg(schema, "2027-03-22", "2027-03-28", aktiverad="2027-03-01", handelser={"franvaro": [{"pass_id": sid, "orsak": "sjuk"}]})
    r = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)["alternativ"]["stabilitet"]
    assert r["status"] in ("OPTIMAL", "FEASIBLE") and not r["regelkontroll"]
    assert not smart_repair.kontrollera(u["data"], r["forslag"])


# ---------------------------------------------------------------- rast

def test_rasten_placeras_inom_fem_timmar_och_sprids(schema):
    u = bygg(schema, "2026-12-07", "2026-12-13")
    f = omplanering.fore(u)
    raster = omplanering.placera_raster(u, f)
    assert raster and not omplanering.granska_raster(u, f, raster)
    for sid, r in raster.items():
        m = u["meta"][sid]
        a, b = datetime.fromisoformat(m["start"]), datetime.fromisoformat(m["slut"])
        ra, rb = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["slut"])
        assert a <= ra and rb <= b and (rb - ra).seconds // 60 == m["rast"]
        assert (ra - a).seconds <= 5 * 3600 and (b - rb).seconds <= 5 * 3600
    # samtidiga pass i samma dygnsdel får inte alla rast samtidigt när fönstret tillåter spridning
    per = {}
    for sid, r in raster.items():
        m = u["meta"][sid]
        per.setdefault((m["datum"], m["dygnsdel"], m["start"], m["slut"]), set()).add(r["start"])
    assert any(len(v) > 1 for v in per.values())
    # granskningen fångar en rast som ger mer än fem timmars arbete i följd
    sid = next(iter(raster))
    m = u["meta"][sid]
    fel = dict(raster)
    fel[sid] = {"start": m["start"], "slut": (datetime.fromisoformat(m["start"]) + timedelta(minutes=m["rast"])).isoformat(timespec="minutes")}
    assert any(b["regel"] == "RAST" for b in omplanering.granska_raster(u, f, fel))


# ---------------------------------------------------------------- lokala regler

def test_ledig_helg_far_inga_pass_och_ingen_fredagskvall(schema):
    """Varannan helg (lokal regel 5b) och ingen fredagskväll före ledig helg (5) är villkor i omplaneringen."""
    u0 = bygg(schema, "2026-12-07", "2026-12-13")
    helg = [sid for sid, m in u0["meta"].items() if m["i_period"] and m["datum"] in ("2026-12-12", "2026-12-13") and m["grund"]]
    franv = [{"person": u0["meta"][s]["grund"], "fran": u0["meta"][s]["datum"], "till": u0["meta"][s]["datum"], "orsak": "sjuk"}
             for s in helg[:3]]
    u = bygg(schema, "2026-12-07", "2026-12-13", handelser={"franvaro": franv})
    grupper = u["data"]["grupper"]
    assert grupper and all(g["regel"] == "HELG" and g["max"] == 0 for g in grupper)
    lediga = u["lediga_helger"]
    assert lediga
    utfall = omplanering.optimera(u, ("stabilitet", "ekonomi"), 2.0, avvagning=False)
    for r in utfall["alternativ"].values():
        assert not smart_repair.kontrollera(u["data"], r["forslag"])
        for sid, pid in r["forslag"].items():
            m = u["meta"][sid]
            if not pid or pid == m["grund"] or not m["i_period"]:
                continue
            fre = (date.fromisoformat(m["datum"]) - timedelta(days=(date.fromisoformat(m["datum"]).weekday() - 4) % 7)).isoformat()
            if m["datum"] in ("2026-12-12", "2026-12-13") or (m["datum"] == "2026-12-11" and m["dygnsdel"] in ("kvall", "natt")):
                assert "2026-12-11" not in lediga.get(pid, []), (sid, pid)
    # vakansförklaringen kan visa regeln
    koder = {x["kod"] for r in utfall["alternativ"].values() for h in (r.get("blockerande") or {}).values() for c in h for x in c["regler"]}
    assert koder <= set(smart_repair.DAGREGLER) | {"HELG", "BLOCK_MIN", "DYGNSVILA", "VECKOVILA", "ARBETSTID", "OVERLAPP",
                                                   "FRANVARO", "BEHORIGHET", "BYTE"}


def test_dagregler_och_avvikelse_for_enstaka_pass_syns(schema):
    u = bygg(schema, "2026-12-07", "2026-12-13")
    regler = {r["regel"] for p in u["data"]["personal"] for r in p.get("dagregler", [])}
    assert {"BLOCK_MAX", "BLOCK_MIN"} <= regler and "NATT_I_RAD" in regler
    assert not u["avvikelser"]
    u = bygg(schema, "2026-12-07", "2026-12-13", installningar={"tillat_enstaka_pass": True})
    assert not any(r["regel"] == "BLOCK_MIN" for p in u["data"]["personal"] for r in p.get("dagregler", []))
    assert u["avvikelser"] and "lokal regel" in u["avvikelser"][0]


# ---------------------------------------------------------------- referensperioder

def test_arsgrans_for_mertid_fran_tidigare_omplaneringar(schema):
    """A2 har redan 199 h mertid i år i godkända omplaneringar: högst 1 h till i omplaneringen."""
    historik = [{"plan": {"x": "A2"}, "meta": {"x": {"i_period": True, "datum": "2026-03-02", "netto": 199 * 60,
                                                    "grundschema_person": None}}}]
    u = bygg(schema, "2026-12-07", "2026-12-13", historik=historik)
    ref = {r["typ"]: r for r in u["referens"]["A2"]}
    assert ref["ar"]["anvant_minuter"] == 199 * 60 and ref["ar"]["kvar_minuter"] == 60
    assert ref["berakningsperiod"]["fran"] == "2026-09-01" and ref["berakningsperiod"]["till"] == "2026-12-31"
    p = next(x for x in u["data"]["personal"] if x["id"] == "A2")
    ar = [g for g in p["arbetstidsgranser"] if g["slut"] - g["start"] > 8 * 1440]
    assert ar
    # omplanering med många frånvarande: A2 får aldrig mer än 1 h utöver planerat i året
    sjuka = [{"person": q, "fran": "2026-12-07", "till": "2026-12-13", "orsak": "sjuk"} for q in ("A1", "A3")]
    u = bygg(schema, "2026-12-07", "2026-12-13", historik=historik, handelser={"franvaro": sjuka})
    r = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)["alternativ"]["stabilitet"]
    plan_a2 = sum(m["netto"] for sid, m in u["meta"].items() if m.get("grundschema_person") == "A2")
    arb_a2 = sum(u["meta"][sid]["netto"] for sid, pid in r["forslag"].items() if pid == "A2")
    assert arb_a2 <= plan_a2 + 60
    assert not smart_repair.kontrollera(u["data"], r["forslag"])


def test_faktisk_extra_senaste_godkanda_galler_per_datum():
    a = {"plan": {"s1": "P"}, "meta": {"s1": {"i_period": True, "datum": "2026-01-05", "netto": 480, "grundschema_person": None}}}
    b = {"plan": {"s1": None}, "meta": {"s1": {"i_period": True, "datum": "2026-01-05", "netto": 480, "grundschema_person": None}}}
    assert omplanering.faktisk_extra([a])["P"] == {"2026-01-05": 480}
    assert "P" not in omplanering.faktisk_extra([a, b])


# ---------------------------------------------------------------- pass i andra enheter

def test_pass_i_annan_enhet_blockerar_och_syns(schema):
    u0 = bygg(schema, "2026-12-07", "2026-12-13")
    sid = next(s for s, m in sorted(u0["meta"].items()) if m["i_period"] and m["dygnsdel"] == "morgon" and m["grund"])
    m = u0["meta"][sid]
    sjuk = m["grund"]
    # alla andra har ett pass i en annan enhet samma tid
    ext = {q["id"]: [{"id": "e1", "datum": m["datum"], "start": m["start"], "slut": m["slut"], "netto": 480, "dygnsdel": "morgon",
                      "enhet": "annan enhet"}] for q in schema[0]["personal"] if q["id"] != sjuk}
    u = bygg(schema, "2026-12-07", "2026-12-13", externa=ext, handelser={"franvaro": [{"pass_id": sid, "orsak": "sjuk"}]})
    assert next(iter(u["externa"].values()))[0]["datum"] == m["datum"]
    assert all(p.get("fasta_pass") for p in u["data"]["personal"] if p["id"] in ext)
    r = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)["alternativ"]["stabilitet"]
    assert r["forslag"][sid] is None
    assert any(x["kod"] in ("OVERLAPP", "DYGNSVILA") for h in r["blockerande"].get(sid, []) for x in h["regler"])


# ---------------------------------------------------------------- kostnad

def test_ob_och_individuell_timkostnad(schema):
    indata = copy.deepcopy(schema[0])
    for p in indata["personal"]:
        if p["id"] == "A2":
            p["timkostnad_kr"] = 450
    u = bygg(schema, "2026-12-21", "2026-12-27", indata=indata)
    jul = [m for m in u["meta"].values() if m["datum"] == "2026-12-24" and m["i_period"]]
    vardag = [m for m in u["meta"].values() if m["datum"] == "2026-12-22" and m["i_period"] and m["dygnsdel"] == "morgon"]
    assert all(m["ob_kr"] > 0 for m in jul) and all(m["ob_kr"] == 0 for m in vardag)
    a2 = next(p for p in u["data"]["personal"] if p["id"] == "A2")
    a3 = next(p for p in u["data"]["personal"] if p["id"] == "A3")
    assert a2["merkostnad_ore_per_minut"] > a3["merkostnad_ore_per_minut"]
    # utan OB blir kandidatkostnaden noll för egen personal
    u2 = bygg(schema, "2026-12-21", "2026-12-27", indata=indata, installningar={"ob": False})
    assert all(c["kostnad_ore"] == 0 for p in u2["data"]["pass"] for c in p["kandidater"])
    sid = next(m["id"] for m in jul if m["grund"])
    u = bygg(schema, "2026-12-21", "2026-12-27", indata=indata, handelser={"franvaro": [{"pass_id": sid, "orsak": "sjuk"}]})
    r = omplanering.optimera(u, ("ekonomi",), 2.0, avvagning=False)["alternativ"]["ekonomi"]
    if r["forslag"][sid]:
        assert r["konsekvenser"]["ekonomi"]["ob_kr"] > 0
