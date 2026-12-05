"""Smart Repair i webbtjänsten: från aktiverat grundschema till godkänd faktisk planering.

Kedjan: motorn lägger grundschemat, det granskas, godkänns och aktiveras. Sedan registreras störningar,
Smart Repair optimeras i bakgrunden, ett alternativ godkänns och exporteras. Grundschemat ändras aldrig.
Behörighet, enhetsavgränsning och revisionslogg testas. Bara syntetiska id-koder från six_week_basic.json.
"""
import copy
import io
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from schemamotor import omplanering, smart_repair, validate
from schemamotor.build import forbered, los

FALL = Path(__file__).resolve().parent / "fall"
FRAN = "2026-11-23"           # aktiveringen, en måndag
PERIOD = ("2026-12-07", "2026-12-13")


@pytest.fixture(scope="module")
def schema():
    indata = json.loads((FALL / "six_week_basic.json").read_text(encoding="utf-8"))
    for n in ("beskrivning", "forvantat"):
        indata.pop(n, None)
    indata["kompetenser"] = [{"id": "del", "namn": "Läkemedelsdelegering", "kort": "DEL"}]
    indata["kompetenskrav"] = [{"id": "K1", "kompetens": "del", "behov": {"alla": {"kvall": 1}}}]
    for p in indata["personal"]:
        if p["id"] in ("A1", "A3", "A5", "B1", "C1"):
            p["kompetenser"] = ["del"]
    res = los(forbered(copy.deepcopy(indata)), 10, tyst=True)
    assert res["status"] == "OK" and not validate.kontrollera(copy.deepcopy(indata), res)["brott"]
    return indata, res


def _underlag(schema, handelser=None, inst=None, godkanda=None):
    indata, res = schema
    akt = [{"id": 1, "enhet_id": 1, "korning_id": 7, "fran_datum": FRAN}]
    return omplanering.bygg(indata, akt, {7: {"resultat": res}}, *PERIOD, handelser, inst, godkanda)


def _forsta_pass(u, person, datum=None):
    return next(sid for sid, m in sorted(u["meta"].items(), key=lambda x: x[1]["start"])
                if m["grund"] == person and m["i_period"] and (datum is None or m["datum"] == datum))


# ---------------------------------------------------------------- adaptern

def test_horisont_hela_veckor_med_last_kontext(schema):
    u = _underlag(schema)
    h0, h1 = u["horisont"]
    assert h0 == "2026-11-30" and h1 == "2026-12-21"  # kontextvecka före och efter
    assert u["data"]["horisont"] == [0, 21 * 1440]
    kontext = [m for m in u["meta"].values() if not m["i_period"]]
    assert kontext and all(m["last"] for m in kontext)
    # varje person har dygns- och veckovilofönster som täcker horisonten
    for p in u["data"]["personal"]:
        assert sum(1 for w in p["vilofonster"] if w["minuter"] >= 2160) == 3
        assert all(w["minuter"] >= 660 for w in p["vilofonster"])
    # utan störningar är grundschemat redan en giltig lösning
    assert not smart_repair.kontrollera(u["data"], omplanering.fore(u))


def test_franvaro_for_ett_pass_ger_inte_tillbaka_passet(schema):
    """Regression: frånvaro för ett enskilt pass ska göra personen otillgänglig under passet."""
    u0 = _underlag(schema)
    sid = _forsta_pass(u0, "N1")
    u = _underlag(schema, {"franvaro": [{"pass_id": sid, "orsak": "sjuk"}]})
    ut = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)
    r = ut["alternativ"]["stabilitet"]
    assert r["forslag"][sid] != "N1"
    assert not r["regelkontroll"]


def test_samtidiga_storningar_och_konsekvenser(schema):
    u0 = _underlag(schema)
    natt = _forsta_pass(u0, "N2")
    h = {"franvaro": [{"person": "A1", "fran": "2026-12-08", "till": "2026-12-10", "orsak": "sjuk"},
                      {"person": "A2", "fran": "2026-12-08", "till": "2026-12-08", "orsak": "vab"},
                      {"pass_id": natt, "orsak": "sjuk"}],
         "behov": [{"datum": "2026-12-11", "dygnsdel": "kvall", "andring": 4, "kompetens": "del"}],
         "las": {"personer": ["A5"], "dagar": ["2026-12-13"]}}
    u = _underlag(schema, h, {"vikarier": [{"id": "V1", "dygnsdelar": ["morgon", "kvall"], "kompetenser": ["del"]}]})
    ut = omplanering.optimera(u, ("stabilitet", "ekonomi", "kontinuitet", "balanserad"), 2.0)
    f = ut["fore"]["konsekvenser"]["behov"]["vakanser"]
    assert f > 0
    for profil, r in ut["alternativ"].items():
        assert r["status"] in ("OPTIMAL", "FEASIBLE"), profil
        assert not smart_repair.kontrollera(u["data"], r["forslag"])
        assert not r["regelkontroll"]  # fristående validate.py utan nya brott
        k = r["konsekvenser"]
        assert k["behov"]["vakanser"] <= f
        assert set(k) == {"behov", "arbetsmiljo", "ekonomi", "kvalitet"}
        assert k["ekonomi"]["merkostnad_kr"] >= 0
        plan = r["forslag"]
        # låst medarbetare och låst dag är oförändrade
        for sid, m in u["meta"].items():
            if m["grund"] == "A5" or (m["datum"] == "2026-12-13" and not m["franvaro"]):
                assert plan[sid] == m["grund"], sid
            if m["dygnsdel"] == "natt" and plan[sid]:
                assert plan[sid] in ("N1", "N2")  # dagpersonal tar inte natt
        assert all(plan[s] != "A1" for s, m in u["meta"].items() if "2026-12-08" <= m["datum"] <= "2026-12-10")
    # det nya kvällspasset kräver kompetens
    ny = [m for m in u["meta"].values() if m["ursprung"] == "behovsokning"]
    assert ny and all(m["kompetens"] == "del" for m in ny)
    assert all(ut["alternativ"]["stabilitet"]["forslag"][m["id"]] in (None, "A1", "A3", "A5", "B1", "C1", "V1") for m in ny)
    # avvägningen går från få ändringar till få vakanser
    p = ut["avvagning"]["punkter"]
    assert p and all(a["antal_vakanser"] > b["antal_vakanser"] for a, b in zip(p, p[1:]))


def test_last_pass_med_franvaro_avvisas(schema):
    u0 = _underlag(schema)
    sid = _forsta_pass(u0, "B1")
    with pytest.raises(omplanering.Omplaneringsfel):
        _underlag(schema, {"franvaro": [{"pass_id": sid, "orsak": "sjuk"}], "las": {"pass": [sid]}})
    with pytest.raises(omplanering.Omplaneringsfel):
        _underlag(schema, {"franvaro": [{"person": "B1", "fran": "2026-12-20", "till": "2026-12-21"}]})


# ---------------------------------------------------------------- webbtjänsten

@pytest.fixture
def klient(tmp_path, monkeypatch, schema):
    monkeypatch.setenv("SCHEMA_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("SCHEMA_LOSENORD", "enbart-testlosenord")
    monkeypatch.delenv("SCHEMA_HEMLIGHET", raising=False)
    monkeypatch.delenv("SCHEMA_LOKAL_DEMO", raising=False)
    monkeypatch.delenv("SCHEMA_GODKANNARE", raising=False)
    from schemawebb import db
    db.anslut(tmp_path / "data" / "schemasystem.db")
    from schemawebb.app import app
    indata, res = schema
    with TestClient(app) as k:
        assert k.post("/api/logga-in", json={"losenord": "enbart-testlosenord"}).status_code == 200
        eid = k.post("/api/enheter", json={"namn": "Syntetisk enhet", "indata": indata}).json()["id"]
        kid = k.post(f"/api/enheter/{eid}/importerad-korning", json={"namn": "Grundschema", "indata": indata, "resultat": res}).json()["id"]
        assert k.post(f"/api/korningar/{kid}/aktivera", json={"fran_datum": FRAN}).status_code == 201
        yield k, db, eid, kid


def _vanta(k, oid):
    for _ in range(240):
        o = k.get(f"/api/smart-repair/{oid}").json()
        if o["status"] in ("klar", "fel"):
            return o
        time.sleep(0.25)
    raise AssertionError("omplaneringen blev inte klar")


def test_flode_godkann_export_och_logg(klient):
    k, db, eid, kid = klient
    grund_fore = copy.deepcopy(db.korning(kid))
    kropp = {"fran": PERIOD[0], "till": PERIOD[1], "tid_per_steg_s": 1,
             "handelser": {"franvaro": [{"person": "A1", "fran": "2026-12-08", "till": "2026-12-09", "orsak": "sjuk"}]}}
    f = k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json=kropp)
    assert f.status_code == 200 and f.json()["fore"]["konsekvenser"]["behov"]["vakanser"] >= 0
    oid = k.post(f"/api/enheter/{eid}/smart-repair", json=kropp).json()["id"]
    o = _vanta(k, oid)
    assert o["status"] == "klar", o.get("fel")
    alt = o["utfall"]["alternativ"]
    assert set(alt) == {"stabilitet", "ekonomi", "kontinuitet", "balanserad"}
    assert all(a["optimalitet"] in ("bevisad", "genomforbar") for a in alt.values())
    # Excel med före, efter och ändringar
    x = k.get(f"/api/smart-repair/{oid}/excel?profil=ekonomi")
    assert x.status_code == 200
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(x.content))
    assert {"Sammanfattning", "Före", "Efter", "Ändringar", "Vakanser", "Kapacitet"} <= set(wb.sheetnames)
    # Holly: strukturerat underlag, inga ändringar
    hk = k.get(f"/api/smart-repair/{oid}/holly").json()
    assert hk["version"] == 1 and set(hk["alternativ"]) == set(alt)
    # godkänn
    r = k.post(f"/api/smart-repair/{oid}/beslut", json={"beslut": "godkand", "profil": "stabilitet", "kommentar": "test"})
    assert r.status_code == 200 and r.json()["beslut"] == "godkand"
    assert k.post(f"/api/smart-repair/{oid}/beslut", json={"beslut": "forkastad"}).status_code == 409
    # grundschemat är orört
    efter = db.korning(kid)
    assert efter["resultat"] == grund_fore["resultat"] and efter["indata"] == grund_fore["indata"]
    # nästa omplanering utgår från den faktiska planeringen och spärrar A1:s frånvaro
    f2 = k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json={"fran": PERIOD[0], "till": PERIOD[1]}).json()
    assert f2["bas_godkanda"] == [oid]
    plan = o["utfall"]["alternativ"]["stabilitet"]["forslag"]
    for sid, m in f2["underlag"]["meta"].items():
        if sid in plan and m["i_period"]:
            assert f2["fore"]["plan"][sid] == plan[sid], sid
    # en äldre beräkning kan inte godkännas efter att en annan godkänts
    oid2 = k.post(f"/api/enheter/{eid}/smart-repair", json=kropp).json()["id"]
    _vanta(k, oid2)
    oid3 = k.post(f"/api/enheter/{eid}/smart-repair", json={**kropp, "handelser": {}}).json()["id"]
    _vanta(k, oid3)
    assert k.post(f"/api/smart-repair/{oid2}/beslut", json={"beslut": "godkand", "profil": "stabilitet"}).status_code == 200
    assert k.post(f"/api/smart-repair/{oid3}/beslut", json={"beslut": "godkand", "profil": "stabilitet"}).status_code == 409
    logg = [r["handelse"] for r in k.get(f"/api/enheter/{eid}/revisionslogg").json()]
    for h in ("omplanering_skapad", "omplanering_beraknad", "omplanering_godkand", "omplanering_export"):
        assert h in logg
    # loggen och omplaneringen innehåller bara id-koder
    assert "Syntetisk" not in json.dumps(hk, ensure_ascii=False)


def test_fel_indata_ger_svenska_meddelanden(klient):
    k, db, eid, kid = klient
    r = k.post(f"/api/enheter/{eid}/smart-repair", json={"fran": "2026-12-07", "till": "2026-12-01"})
    assert r.status_code == 422 and "Slutdatum" in r.json()["fel"][0]
    r = k.post(f"/api/enheter/{eid}/smart-repair", json={"fran": "2026-11-02", "till": "2026-11-08"})
    assert r.status_code == 422 and "aktiv" in r.json()["fel"][0]
    r = k.post(f"/api/enheter/{eid}/smart-repair", json={"fran": PERIOD[0], "till": PERIOD[1],
                                                         "handelser": {"franvaro": [{"person": "X9", "fran": PERIOD[0]}]}})
    assert r.status_code == 422 and "okänd" in r.json()["fel"][0]
    # en enhet utan aktiverat schema
    e2 = k.post("/api/enheter", json={"namn": "Tom", "indata": db.enhet(eid)["indata"]}).json()["id"]
    r = k.post(f"/api/enheter/{e2}/smart-repair/forhandsvisa", json={"fran": PERIOD[0], "till": PERIOD[1]})
    assert r.status_code == 422 and "aktiverat" in r.json()["fel"][0]


def test_behorighet_och_enhetsavgransning(klient, monkeypatch):
    k, db, eid, kid = klient
    e2 = k.post("/api/enheter", json={"namn": "Annan", "indata": db.enhet(eid)["indata"]}).json()["id"]
    assert k.post("/api/anvandare", json={"namn": "chef1", "losenord": "chefslosenord1"}).json()["roll"] == "chef"
    assert k.post("/api/logga-in", json={"anvandare": "chef1", "losenord": "chefslosenord1"}).status_code == 200
    assert k.post("/api/anvandare", json={"namn": "sl1", "losenord": "schemalosenord1", "roll": "schemalaggare"}).status_code == 201
    assert k.put("/api/anvandare/sl1/enheter", json={"enheter": [e2]}).status_code == 200
    oid = k.post(f"/api/enheter/{eid}/smart-repair", json={"fran": PERIOD[0], "till": PERIOD[1], "tid_per_steg_s": 1}).json()["id"]
    _vanta(k, oid)
    # schemaläggaren når bara sin enhet
    assert k.post("/api/logga-in", json={"anvandare": "sl1", "losenord": "schemalosenord1"}).status_code == 200
    assert {e["id"] for e in k.get("/api/enheter").json()} == {e2}
    assert k.get(f"/api/enheter/{eid}").status_code == 403
    assert k.get(f"/api/korningar/{kid}").status_code == 403
    assert k.post(f"/api/korningar/{kid}/aktivera", json={"fran_datum": FRAN}).status_code == 403
    assert k.get(f"/api/enheter/{eid}/smart-repair/grundscheman").status_code == 403
    assert k.get(f"/api/enheter/{eid}/smart-repair").status_code == 403
    assert k.get(f"/api/smart-repair/{oid}").status_code == 403
    assert k.get(f"/api/smart-repair/{oid}/excel").status_code == 403
    assert k.get(f"/api/enheter/{eid}/revisionslogg").status_code == 403
    assert k.get(f"/api/enheter/{e2}/smart-repair").status_code == 200
    assert k.put("/api/anvandare/sl1/enheter", json={"enheter": []}).status_code == 403  # bara chef
    # med SCHEMA_GODKANNARE=chef får schemaläggaren inte godkänna
    monkeypatch.setenv("SCHEMA_GODKANNARE", "chef")
    assert k.put("/api/anvandare/sl1/enheter", json={"enheter": []}).status_code == 403
    k.post("/api/logga-in", json={"anvandare": "chef1", "losenord": "chefslosenord1"})
    k.put("/api/anvandare/sl1/enheter", json={"enheter": []})
    k.post("/api/logga-in", json={"anvandare": "sl1", "losenord": "schemalosenord1"})
    assert k.post(f"/api/smart-repair/{oid}/beslut", json={"beslut": "godkand", "profil": "stabilitet"}).status_code == 403
    # utan inloggning
    k.post("/api/logga-ut")
    assert k.get(f"/api/smart-repair/{oid}").status_code == 401
    logg = db.revisionslogg(eid)
    assert all(r["anvandare"] != "sl1" or r["handelse"] != "omplanering_godkand" for r in logg)


def test_pass_i_annan_enhet_via_anstallnings_id(klient, schema):
    """Samma anställnings-id i två enheter: passen i den andra enheten syns och räknas i vila och arbetstid."""
    k, db, eid, kid = klient
    indata, res = schema
    ind = copy.deepcopy(db.enhet(eid)["indata"])
    for p in ind["personal"]:
        if p["id"] == "A2":
            p["anstallning"] = "ANST-1"
    assert k.put(f"/api/enheter/{eid}", json={"namn": "Syntetisk enhet", "indata": ind}).status_code == 200
    ind2 = copy.deepcopy(indata)
    for p in ind2["personal"]:
        if p["id"] == "B1":
            p["anstallning"] = "ANST-1"  # samma medarbetare heter B1 i den andra enheten
    e2 = k.post("/api/enheter", json={"namn": "Grannenheten", "indata": ind2}).json()["id"]
    k2 = k.post(f"/api/enheter/{e2}/importerad-korning", json={"namn": "Grund 2", "indata": ind2, "resultat": res}).json()["id"]
    assert k.post(f"/api/korningar/{k2}/aktivera", json={"fran_datum": FRAN}).status_code == 201
    f = k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json={"fran": PERIOD[0], "till": PERIOD[1]}).json()
    ext = f["underlag"]["externa"]
    assert set(ext) == {"A2"} and ext["A2"] and all(x["enhet"] == "annan enhet" for x in ext["A2"])
    # ogiltigt anställnings-id ger ett svenskt felmeddelande
    ind["personal"][1]["anstallning"] = "Anna Svensson"
    from schemamotor.modell import kontrollera_indata
    assert any("id-kod" in f for f in kontrollera_indata(ind))


def test_kontolistan_visar_enhetsavgransning(klient):
    k, db, eid, kid = klient
    k.post("/api/anvandare", json={"namn": "chef2", "losenord": "chefslosenord2"})
    k.post("/api/logga-in", json={"anvandare": "chef2", "losenord": "chefslosenord2"})
    k.post("/api/anvandare", json={"namn": "sl2", "losenord": "schemalosenord2", "roll": "schemalaggare"})
    assert k.put("/api/anvandare/sl2/enheter", json={"enheter": [eid]}).status_code == 200
    lista = {u["namn"]: u for u in k.get("/api/anvandare").json()}
    assert lista["sl2"]["enheter"] == [eid] and lista["chef2"]["enheter"] == []


def test_periodomplanering_saldo_foreslas_fran_forra_perioden(klient):
    """Utgående saldo i en godkänd periodomplanering föreslås som ingående saldo i nästa period."""
    k, db, eid, kid = klient
    kropp = {"fran": "2026-11-30", "till": "2026-12-06", "tid_per_steg_s": 1,
             "installningar": {"lage": "period", "saldo": {"A2": 120}},
             "handelser": {"franvaro": [{"person": "A1", "fran": "2026-12-01", "till": "2026-12-02", "orsak": "semester"}]}}
    f = k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json=kropp).json()
    assert f["underlag"]["lage"] == "period" and f["underlag"]["saldo"]["A2"]["ingaende"] == 120
    assert f["underlag"]["saldo"]["A1"]["arbetstid_minuter"] > 0  # semestern räknas som arbetstid
    oid = k.post(f"/api/enheter/{eid}/smart-repair", json=kropp).json()["id"]
    o = _vanta(k, oid)
    assert o["status"] == "klar", o.get("fel")
    r = o["utfall"]["alternativ"]["stabilitet"]
    assert r["konsekvenser"]["ekonomi"]["mertid_h"] == 0
    ut = r["konsekvenser"]["saldo"]["A2"]["utgaende"]
    assert k.post(f"/api/smart-repair/{oid}/beslut", json={"beslut": "godkand", "profil": "stabilitet"}).status_code == 200
    nasta = {"fran": PERIOD[0], "till": PERIOD[1], "installningar": {"lage": "period"}}
    f2 = k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json=nasta).json()
    assert f2["underlag"]["saldo"]["A2"]["forslag"] == ut == f2["underlag"]["saldo"]["A2"]["ingaende"]
    # eget saldo går före förslaget
    nasta["installningar"]["saldo"] = {"A2": 0}
    assert k.post(f"/api/enheter/{eid}/smart-repair/forhandsvisa", json=nasta).json()["underlag"]["saldo"]["A2"]["ingaende"] == 0
    x = k.get(f"/api/smart-repair/{oid}/excel")
    from openpyxl import load_workbook
    assert "Saldo" in load_workbook(io.BytesIO(x.content)).sheetnames


def test_heldagsfranvaro_fangar_nattpass_fore_perioden(schema):
    indata, res = schema
    akt = [{"id": 1, "enhet_id": 1, "korning_id": 7, "fran_datum": FRAN}]
    u0 = _underlag(schema)
    natt = next(m for m in u0["meta"].values()
                if m["i_period"] and m["dygnsdel"] == "natt" and m["slut"][:10] > m["datum"])
    dag = natt["slut"][:10]
    u = omplanering.bygg(indata, akt, {7: {"resultat": res}}, dag, dag, {
        "franvaro": [{"person": natt["grund"], "fran": dag}],
    })
    assert natt["id"] not in u["meta"]


def test_kompetensbehov_kvar_vid_overkapacitet(schema):
    indata, res = copy.deepcopy(schema)
    indata["behov"] = {"alla": {"morgon": 0, "kvall": 0, "natt": 0}}
    u = _underlag((indata, res), {"behov": [
        {"datum": PERIOD[0], "dygnsdel": "kvall", "andring": 1, "kompetens": "del"},
    ]})
    kravpass = next(m for m in u["meta"].values() if m["kompetens"] == "del")
    assert kravpass["ursprung"] == "behovsokning" and not kravpass["valfri"]
    pass_ = next(p for p in u["data"]["pass"] if p["id"] == kravpass["id"])
    assert pass_["kandidater"]
    assert {k["person"] for k in pass_["kandidater"]} <= {
        p["id"] for p in indata["personal"] if "del" in p.get("kompetenser", [])
    }


def test_samtidiga_beslut_och_andrat_underlag(klient):
    from concurrent.futures import ThreadPoolExecutor

    k, db, eid, _ = klient
    endpoint = f"/api/enheter/{eid}/smart-repair"
    kropp = {"fran": PERIOD[0], "till": PERIOD[1], "profiler": ["stabilitet"], "avvagning": False}
    oid = k.post(endpoint, json=kropp).json()["id"]
    o = _vanta(k, oid)
    assert o["status"] == "klar", o.get("fel")
    beslut = {"beslut": "godkand", "profil": "stabilitet"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        status = list(pool.map(lambda _: k.post(f"/api/smart-repair/{oid}/beslut", json=beslut).status_code, range(2)))
    assert sorted(status) == [200, 409]
    assert sum(r["handelse"] == "omplanering_godkand" for r in db.revisionslogg(eid)) == 1

    oid = k.post(endpoint, json=kropp).json()["id"]
    assert _vanta(k, oid)["status"] == "klar"
    e = db.enhet(eid)
    e["indata"]["timkostnad_kr"] = 400
    assert k.put(f"/api/enheter/{eid}", json={"namn": e["namn"], "indata": e["indata"]}).status_code == 200
    svar = k.post(f"/api/smart-repair/{oid}/beslut", json=beslut)
    assert svar.status_code == 409 and "Planeringsunderlaget" in svar.json()["detail"]


def test_sankt_tak_hojs_inte_av_flyttbara_pass_i_faktisk_planering(schema):
    u0 = _underlag(schema)
    pass_ = [m for m in u0["meta"].values() if m["i_period"] and m["grund"] == "A1"]
    assert pass_
    historik = [{"plan": {m["id"]: "A5" for m in pass_}, "meta": u0["meta"]}]
    u = _underlag(schema, inst={"max_extra_minuter_vecka": 0, "max_extra_minuter_period": 0}, godkanda=historik)
    person = next(p for p in u["data"]["personal"] if p["id"] == "A5")
    assert person["max_arbetsminuter"] == person["planerade_minuter"]
    vecka = person["arbetstidsgranser"][1]
    min_orig = sum(m["netto"] for m in u0["meta"].values() if m["grund"] == "A5" and m["i_period"])
    assert vecka["max_minuter"] == min_orig
