"""Kompetenskrav per team (beslut 43, docs/kompetens.md): modell, teamfördelning med kompetensbyten, granskning
i Python och lättversionen."""
import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from schemamotor.build import expandera_dagvarden, fordela_team, forbered, los
from schemamotor.modell import kontrollera_indata
from schemamotor.validate import kontrollera

ROT = Path(__file__).resolve().parent.parent
FALL = json.loads((ROT / "tests" / "fall" / "kompetens_team.json").read_text(encoding="utf-8"))
nod = pytest.mark.skipif(not shutil.which("node"), reason="Node saknas")
USK = {p["id"] for p in FALL["personal"] if "usk" in p.get("kompetenser", [])}


def kor(kod):
    return json.loads(subprocess.run(["node", "-e", kod], capture_output=True, text=True, timeout=120, check=True, cwd=ROT).stdout)


def test_modellen():
    assert kontrollera_indata(FALL) == []
    fel = copy.deepcopy(FALL)
    fel["kompetenskrav"][0]["team"] = "T9"
    assert any("team som inte finns" in f for f in kontrollera_indata(fel))


def litet():
    # två team med behov 2 på dagen; team A har ingen undersköterska, team B har två
    team = [{"id": "A", "behov": [{"morgon": 2}] * 7}, {"id": "B", "behov": [{"morgon": 2}] * 7}]
    schema = {q: [{"dygnsdel": "morgon"}] for q in ("a1", "a2", "b1", "b2")}
    hem = {"a1": "A", "a2": "A", "b1": "B", "b2": "B"}
    komp = {"b1": {"usk"}, "b2": {"usk"}}
    krav = [{"id": f"K{t}", "kompetens": "usk", "team": t, "behov": expandera_dagvarden({"alla": {"morgon": 1}}, dict)} for t in ("A", "B")]
    return team, schema, hem, komp, krav


def test_kompetensbyte_i_teamfordelningen():
    team, schema, hem, komp, krav = litet()
    fordela_team(schema, team, hem, 1)  # utan krav: alla hemma
    assert [schema[q][0]["team"] for q in ("a1", "a2", "b1", "b2")] == ["A", "A", "B", "B"]
    team, schema, hem, komp, krav = litet()
    rader = fordela_team(schema, team, hem, 1, krav, komp)
    i_a = [q for q in schema if schema[q][0]["team"] == "A"]
    assert len(i_a) == 2 and sum(1 for q in i_a if "usk" in komp.get(q, ())) == 1  # en byttes, antalet är detsamma
    assert all(r["saknas"] == 0 for r in rader)


@nod
def test_kompetensbyte_i_lattversionen():
    ut = kor(r"""
const M = require("./light/motor.js");
const team = [{ id: "A", behov: Array(7).fill([0, 2, 0, 0]) }, { id: "B", behov: Array(7).fill([0, 2, 0, 0]) }];
const krav = ["A", "B"].map(t => ({ id: "K" + t, kompetens: "usk", team: t, behov: Array(7).fill([0, 1, 0, 0]) }));
const schema = { a1: [{ dygnsdel: "morgon" }], a2: [{ dygnsdel: "morgon" }], b1: [{ dygnsdel: "morgon" }], b2: [{ dygnsdel: "morgon" }] };
M.fordelaTeam(schema, team, { a1: "A", a2: "A", b1: "B", b2: "B" }, 1, krav, { b1: new Set(["usk"]), b2: new Set(["usk"]) });
process.stdout.write(JSON.stringify(Object.fromEntries(Object.entries(schema).map(([q, r]) => [q, r[0].team]))));""")
    i_a = [q for q, t in ut.items() if t == "A"]
    assert len(i_a) == 2 and sum(1 for q in i_a if q.startswith("b")) == 1


@pytest.fixture(scope="module")
def res():
    return los(forbered(copy.deepcopy(FALL)), tid_per_steg=8, arbetare=4, tyst=True)


def test_motorn_tacker_varje_team(res):
    assert res["status"] == "OK" and res["kpi"]["kompetensvakanser"] == 0 and res["kpi"]["vakanta_pass"] == 0
    for d in range(FALL["veckor"] * 7):
        for t in ("T1", "T2", "T3"):
            assert any(r[d] and r[d]["dygnsdel"] == "morgon" and r[d].get("team") == t for q, r in res["schema"].items() if q in USK), (d, t)
    assert all("team" in r for r in res["kompetens_tackning"])
    g = kontrollera(FALL, res["schema"])
    assert g["giltigt"] and not [v for v in g["varningar"] if v["regel"] == "KOMPETENS"]


@nod
def test_granskningen_raknar_per_team(res):
    s = copy.deepcopy(res["schema"])
    # flytta varje undersköterska i team 1 till team 2 en måndag: team 1 saknar då kompetensen
    for q, r in s.items():
        if q in USK and r[0] and r[0].get("team") == "T1":
            r[0]["team"] = "T2"
    py = [v["text"] for v in kontrollera(FALL, s)["varningar"] if v["regel"] == "KOMPETENS"]
    js = kor(r"""
const G = require("./light/granskning.js"), ind = %s, s = %s;
process.stdout.write(JSON.stringify(G.kontrollera(ind, s).varningar.filter(v => v.regel === "KOMPETENS").map(v => v.text)));""" % (json.dumps(FALL), json.dumps(s)))
    assert py == js and len(py) == 1 and "i Team 1" in py[0] and "0 av 1" in py[0]


@nod
def test_lattversionen(tmp_path):
    ut = kor(r"""
const M = require("./light/motor.js"), G = require("./light/granskning.js");
const ind = require("./tests/fall/kompetens_team.json"), r = M.los(ind, { sekunder: 5 }), g = G.kontrollera(ind, r.schema);
process.stdout.write(JSON.stringify({ kpi: r.kpi, brott: g.brott.length, k: g.varningar.filter(v => v.regel === "KOMPETENS").length, schema: r.schema }));""")
    assert ut["kpi"]["hardregelbrott"] == 0 and ut["brott"] == 0
    assert ut["kpi"]["kompetensvakanser"] == ut["k"]
    py = kontrollera(FALL, ut["schema"])  # den oberoende Python-granskningen håller med
    assert py["giltigt"] and len([v for v in py["varningar"] if v["regel"] == "KOMPETENS"]) == ut["k"]
