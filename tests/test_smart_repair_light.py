"""Smart Repair i lättversionen (light/omplanering.js) mot Python (omplanering.py och smart_repair.py).

Lättversionen bygger samma underlag (samma pass, tider, sommartid, lediga helger) och söker heuristiskt. Varje
förslag granskas här med Pythons regelkontroll, skriven oberoende av JavaScript-koden: inga hårda eller lokala
regler får brytas. Heuristiken får aldrig kallas bevisat optimal och kan inte ge färre vakanser än CP-SAT.
Bara syntetiska id-koder från six_week_basic.json.
"""
import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from schemamotor import omplanering, smart_repair, validate
from schemamotor.build import forbered, los

ROT = Path(__file__).resolve().parent.parent
FALL = ROT / "tests" / "fall"
AKT = [{"id": 1, "enhet_id": 1, "korning_id": 7, "fran_datum": "2026-09-28"}]

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node saknas")


@pytest.fixture(scope="module")
def schema():
    indata = json.loads((FALL / "six_week_basic.json").read_text(encoding="utf-8"))
    for n in ("beskrivning", "forvantat"):
        indata.pop(n, None)
    res = los(forbered(copy.deepcopy(indata)), 10, tyst=True)
    assert res["status"] == "OK" and not validate.kontrollera(copy.deepcopy(indata), res)["brott"]
    return indata, res


def kor_js(tmp_path, schema, fran, till, handelser=None, installningar=None, profiler=("stabilitet",), sekunder=1):
    indata, res = schema
    fil = tmp_path / "in.json"
    fil.write_text(json.dumps({"indata": indata, "akt": AKT, "korningar": {"7": {"resultat": res}}, "fran": fran, "till": till,
                               "handelser": handelser or {}, "installningar": installningar or {}, "profiler": list(profiler),
                               "sekunder": sekunder}), encoding="utf-8")
    ut = subprocess.run(["node", str(ROT / "tests" / "js" / "omplanering_test.js"), str(fil)], capture_output=True, text=True,
                        timeout=120, check=True)
    return json.loads(ut.stdout)


def kor_py(schema, fran, till, handelser=None, installningar=None):
    indata, res = schema
    return omplanering.bygg(indata, AKT, {7: {"resultat": res}}, fran, till, handelser, installningar)


def storningar(u):
    hel = [s for s, m in sorted(u["meta"].items()) if m["i_period"] and m["grund"]]
    return {"franvaro": [{"person": u["meta"][hel[0]]["grund"], "fran": "2026-12-08", "till": "2026-12-10", "orsak": "sjuk"},
                         {"pass_id": hel[7], "orsak": "vab"}],
            "vakanser": [], "behov": [{"datum": "2026-12-12", "dygnsdel": "morgon", "andring": 1}],
            "las": {"pass": [], "dagar": [], "personer": []}}


def test_samma_underlag_och_giltiga_forslag(tmp_path, schema):
    h = storningar(kor_py(schema, "2026-12-07", "2026-12-13"))
    u = kor_py(schema, "2026-12-07", "2026-12-13", h)
    js = kor_js(tmp_path, schema, "2026-12-07", "2026-12-13", h, profiler=("stabilitet", "ekonomi", "kontinuitet", "balanserad"))
    assert "fel" not in js, js.get("fel")
    # samma pass med samma tider, nettotid och ursprung
    assert sorted(js["underlag"]["meta"]) == sorted(u["meta"])
    for sid, m in u["meta"].items():
        j = js["underlag"]["meta"][sid]
        for k in ("datum", "dygnsdel", "start", "slut", "netto", "grund", "i_period", "last", "franvaro", "valfri", "ursprung", "sommartid"):
            assert j[k] == m[k], (sid, k, j[k], m[k])
    assert js["fore"]["plan"] == omplanering.fore(u)
    py = omplanering.optimera(u, ("stabilitet",), 2.0, avvagning=False)["alternativ"]["stabilitet"]
    for profil, r in js["alternativ"].items():
        assert r["status"] == "FEASIBLE" and r["optimalitet"] == "genomforbar", profil  # aldrig "bevisad"
        assert not r["regelkontroll"], r["regelkontroll"]
        assert smart_repair.kontrollera(u["data"], r["forslag"]) == [], profil  # Pythons oberoende kontroll
        assert len(r["vakanser"]) >= len(py["vakanser"])  # CP-SAT är bevisat bäst på vakanser
        assert len(r["vakanser"]) < 3  # störningarna ger tre vakanser före omplaneringen
        for s, p in r["forslag"].items():
            m = u["meta"][s]
            if not m["i_period"] or m["last"]:
                assert p == (None if m["franvaro"] else m["grund"]), s
        assert set(r["konsekvenser"]) == {"behov", "arbetsmiljo", "ekonomi", "kvalitet"}


def test_lediga_helger_och_dagregler_som_i_python(tmp_path, schema):
    u = kor_py(schema, "2026-12-07", "2026-12-13")
    js = kor_js(tmp_path, schema, "2026-12-07", "2026-12-13")
    assert js["underlag"]["lediga_helger"] == u["lediga_helger"]
    py = sorted((g["person"], tuple(sorted(g["pass"])), g["max"]) for g in u["data"]["grupper"])
    jg = sorted((pid, tuple(g["pass"]), g["max"]) for pid, l in js["grupper"].items() for g in l)
    assert jg == py
    pyd = {p["id"]: sorted(r["regel"] for r in p.get("dagregler", [])) for p in u["data"]["personal"]}
    assert {k: sorted(v) for k, v in js["dagregler"].items() if k in pyd} == pyd


def test_sommartid_som_i_python(tmp_path, schema):
    u = kor_py(schema, "2026-10-19", "2026-10-25")
    js = kor_js(tmp_path, schema, "2026-10-19", "2026-10-25")
    natt = [s for s, m in u["meta"].items() if m["datum"] == "2026-10-24" and m["dygnsdel"] == "natt"]
    assert natt and all(js["underlag"]["meta"][s]["sommartid"] == 60 == u["meta"][s]["sommartid"] for s in natt)
    assert all(js["underlag"]["meta"][s]["netto"] == u["meta"][s]["netto"] for s in u["meta"])


def test_rast_och_avvikelse(tmp_path, schema):
    js = kor_js(tmp_path, schema, "2026-12-07", "2026-12-13", installningar={"tillat_enstaka_pass": True})
    assert js["underlag"]["avvikelser"] and "lokal regel" in js["underlag"]["avvikelser"][0]
    r = js["alternativ"]["stabilitet"]
    meta = js["underlag"]["meta"]
    for sid, pid in r["forslag"].items():
        m = meta[sid]
        if pid and m["i_period"] and m["rast"]:
            ra = r["raster"][sid]
            assert m["start"] <= ra["start"] < ra["slut"] <= m["slut"]


def test_fel_pa_svenska(tmp_path, schema):
    js = kor_js(tmp_path, schema, "2026-12-13", "2026-12-07")
    assert js["fel"] == "Slutdatum får inte vara före startdatum."


def test_periodomplanering_som_i_python(tmp_path, schema):
    h = {"franvaro": [{"person": "A1", "fran": "2026-12-08", "till": "2026-12-10", "orsak": "semester"}]}
    inst = {"lage": "period", "saldo": {"A2": 300, "A3": -600}}
    u = kor_py(schema, "2026-12-07", "2026-12-13", h, inst)
    js = kor_js(tmp_path, schema, "2026-12-07", "2026-12-13", h, inst, profiler=("stabilitet", "ekonomi"))
    assert "fel" not in js, js.get("fel")
    assert js["underlag"]["lage"] == "period"
    for pid, x in u["saldo"].items():
        j = js["underlag"]["saldo"][pid]
        for k in ("ingaende", "bas_minuter", "arbetstid_minuter", "min_minuter", "max_minuter"):
            assert j[k] == x[k], (pid, k)
    for profil, r in js["alternativ"].items():
        assert smart_repair.kontrollera(u["data"], r["forslag"]) == [], profil  # golv och tak som i Python
        k = r["konsekvenser"]
        assert k["ekonomi"]["mertid_h"] == 0 and all(abs(x["utgaende"]) <= 660 for x in k["saldo"].values())
