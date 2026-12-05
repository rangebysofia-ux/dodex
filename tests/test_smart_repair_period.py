"""Periodomplanering (användarens beslut 2026-12-05): omplanering inför en period av det rullande grundschemat.

Ingen mertid eller övertid: arbetstiden räknas över perioden och skillnaden förs över som saldo, högst ±11 h.
Semester och utbildning räknas som arbetstid med passets tid i grundschemat. Hårda regler gäller som vanligt.
Bara syntetiska id-koder från six_week_basic.json.
"""
import copy
import io
import json
from pathlib import Path

import pytest

from schemamotor import omplanering, smart_repair, validate
from schemamotor.build import forbered, los

FALL = Path(__file__).resolve().parent / "fall"
AKT = [{"id": 1, "enhet_id": 1, "korning_id": 7, "fran_datum": "2026-09-28"}]
FRAN, TILL = "2026-11-09", "2026-11-22"
SEMESTER = {"franvaro": [{"person": "A1", "fran": "2026-11-09", "till": "2026-11-15", "orsak": "semester"},
                         {"person": "B1", "fran": "2026-11-17", "till": "2026-11-17", "orsak": "utbildning"}]}


@pytest.fixture(scope="module")
def schema():
    indata = json.loads((FALL / "six_week_basic.json").read_text(encoding="utf-8"))
    for n in ("beskrivning", "forvantat"):
        indata.pop(n, None)
    res = los(forbered(copy.deepcopy(indata)), 10, tyst=True)
    assert res["status"] == "OK" and not validate.kontrollera(copy.deepcopy(indata), res)["brott"]
    return indata, res


def bygg(schema, handelser=None, inst=None, fran=FRAN, till=TILL, **kw):
    indata, res = schema
    return omplanering.bygg(indata, AKT, {7: {"resultat": res}}, fran, till, handelser, inst, **kw)


def test_period_ger_ingen_mertid_och_saldo_inom_ram(schema):
    u = bygg(schema, SEMESTER, {"lage": "period"})
    assert u["lage"] == "period" and u["saldo"]
    assert not any(r["typ"] == "ar" for l in u["referens"].values() for r in l)  # inget årstak för övertid
    ut = omplanering.optimera(u, ("stabilitet", "ekonomi"), 5.0, avvagning=False)
    for profil, r in ut["alternativ"].items():
        assert r["status"] in ("OPTIMAL", "FEASIBLE"), r
        assert not smart_repair.kontrollera(u["data"], r["forslag"]) and not r["regelkontroll"]
        k = r["konsekvenser"]
        assert k["ekonomi"]["mertid_h"] == 0 and k["arbetsmiljo"]["mertid_personer"] == 0
        assert k["behov"]["vakanser"] <= k["behov"]["vakanser_fore"]
        assert all(abs(x["utgaende"]) <= 660 for x in k["saldo"].values()), k["saldo"]
        assert k["saldo_max_h"] <= 11


def test_semester_och_utbildning_raknas_som_arbetstid(schema):
    u0 = bygg(schema, None, {"lage": "period"})
    u = bygg(schema, SEMESTER, {"lage": "period"})
    a1 = [m for m in u["meta"].values() if m["i_period"] and m["grund"] == "A1" and m["franvaro"] == "semester"]
    b1 = [m for m in u["meta"].values() if m["i_period"] and m["grund"] == "B1" and m["franvaro"] == "utbildning"]
    assert a1 and b1
    s = u["saldo"]
    assert s["A1"]["kredit"]["semester"] == sum(m["netto"] for m in a1) == s["A1"]["arbetstid_minuter"]
    assert s["B1"]["kredit"]["utbildning"] == sum(m["netto"] for m in b1)
    # den som har semester behöver inte ta igen tiden: basen minskar med passens tid
    assert s["A1"]["bas_minuter"] == u0["saldo"]["A1"]["bas_minuter"] - s["A1"]["kredit"]["semester"]


def test_ingaende_saldo_styr_granserna(schema):
    u = bygg(schema, None, {"lage": "period", "saldo": {"A2": 600, "A3": -600}})
    s = u["saldo"]
    assert s["A2"]["max_minuter"] == s["A2"]["bas_minuter"] + 60 and s["A2"]["min_minuter"] == s["A2"]["bas_minuter"] - 1260
    assert s["A3"]["min_minuter"] == s["A3"]["bas_minuter"] - 60 and s["A3"]["max_minuter"] == s["A3"]["bas_minuter"] + 1260
    p = {x["id"]: x for x in u["data"]["personal"]}
    assert any(g["max_minuter"] == s["A2"]["max_minuter"] for g in p["A2"]["arbetstidsgranser"])
    assert p["A3"]["arbetstidsgolv"][0]["min_minuter"] == s["A3"]["min_minuter"]
    # golvet är en hård regel i modellen: att ta två pass från A3 bryter det
    f = omplanering.fore(u)
    egna = [sid for sid, pid in f.items() if pid == "A3" and u["meta"][sid]["i_period"]][:2]
    fel = smart_repair.kontrollera(u["data"], {**f, **{sid: None for sid in egna}})
    assert any("A3" in x and "minst" in x for x in fel), fel
    # förslag från förra perioden används när inget eget saldo anges
    u2 = bygg(schema, None, {"lage": "period"}, saldo_forslag={"A4": -120})
    assert u2["saldo"]["A4"]["ingaende"] == -120 and u2["saldo"]["A4"]["forslag"] == -120


def test_sjukdom_sanker_grundtiden_utan_kredit(schema):
    u0 = bygg(schema, None, {"lage": "period"})
    u = bygg(schema, {"franvaro": [{"person": "A1", "fran": "2026-11-09", "till": "2026-11-15", "orsak": "sjuk"}]},
             {"lage": "period"})
    sjuk = [m for m in u["meta"].values() if m["i_period"] and m["grund"] == "A1" and m["franvaro"] == "sjuk"]
    assert sjuk
    s = u["saldo"]["A1"]
    assert s["kredit"] == {"sjuk": sum(m["netto"] for m in sjuk)} and s["arbetstid_minuter"] == 0
    assert s["bas_minuter"] == u0["saldo"]["A1"]["bas_minuter"] - sum(m["netto"] for m in sjuk)


def test_akut_ar_oforandrat_och_okant_lage_avvisas(schema):
    u = bygg(schema, SEMESTER)
    assert u["lage"] == "akut" and u["saldo"] is None
    with pytest.raises(omplanering.Omplaneringsfel, match="Okänt läge"):
        bygg(schema, None, {"lage": "langtid"})


def test_period_raknas_inte_som_mertid_over_aret():
    meta = {"x": {"i_period": True, "datum": "2026-11-10", "netto": 480, "grundschema_person": None}}
    hist = [{"plan": {"x": "A1"}, "meta": meta, "lage": "period"}]
    assert not omplanering.faktisk_extra(hist)
    assert omplanering.faktisk_extra([{**hist[0], "lage": "akut"}])["A1"]["2026-11-10"] == 480


def test_startvarde_ger_aldrig_fler_vakanser_an_fore(schema):
    """Lång horisont och kort tid: lösaren startar från planen före och blir aldrig sämre (regression)."""
    u = bygg(schema, SEMESTER, None, "2026-11-09", "2026-12-20")
    ut = omplanering.optimera(u, ("stabilitet",), 5.0, avvagning=False)
    r = ut["alternativ"]["stabilitet"]
    assert r["status"] in ("OPTIMAL", "FEASIBLE"), r.get("status")
    assert len(r["vakanser"]) <= r["konsekvenser"]["behov"]["vakanser_fore"]


def test_excel_har_saldoblad(schema):
    u = bygg(schema, SEMESTER, {"lage": "period"})
    ut = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)
    ut["underlag"] = omplanering.vy(u)
    from schemamotor import export
    from openpyxl import load_workbook
    o = {"namn": "Period", "fran": FRAN, "till": TILL, "utfall": ut, "beslut": None}
    wb = load_workbook(io.BytesIO(export.smart_repair_excel(o, {"profil": "stabilitet"})))
    assert "Saldo" in wb.sheetnames
    rubriker = [c.value for c in wb["Saldo"][1]]
    assert rubriker[0] == "Medarbetare" and "Utgående saldo (h)" in rubriker
    assert wb["Sammanfattning"]["B3"].value.startswith("Periodomplanering")
