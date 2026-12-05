"""Fiktiva testfall; inga kommunala personuppgifter eller forskningsrådata."""
from copy import deepcopy
import pytest
from schemamotor.smart_repair import reparera, kontrollera, alternativ


def data():
    days = 7
    horizon = [0, days*1440]
    def worker(pid, absent=()):
        return {"id": pid, "tillganglig": [horizon], "franvaro": list(absent),
                "max_arbetsminuter": 2400,
                "vilofonster": [{"start": i*1440+900, "slut": (i+1)*1440+900, "minuter": 660}
                                for i in range(days-1)] +
                               [{"start": 0, "slut": days*1440, "minuter": 2160}]}
    def shift(sid, day, old, candidates, locked=False):
        return {"id": sid, "start": day*1440+420, "slut": day*1440+900,
                "arbetsminuter": 450, "grund": old, "last": locked,
                "kandidater": [{"person": pid, "kostnad_ore": cost,
                                "kontinuitetspoang": penalty}
                               for pid,cost,penalty in candidates]}
    return {"horisont": horizon, "personal": [worker("A", [(5*1440,6*1440)]),
                    worker("B"), worker("C")],
            "pass": [shift("fre",4,"B",[("B",100,0)],True),
                     shift("lor",5,"A",[("A",100,0),("B",200,0),("C",100,3)]),
                     shift("son",6,"A",[("A",100,0),("B",200,0),("C",100,3)])]}


def test_absence_profiles_and_baseline():
    d = data()
    original = deepcopy(d)
    res = alternativ(d)
    assert d == original
    assert res["stabilitet"]["forslag"] == {"fre":"B","lor":"C","son":"A"}
    assert res["ekonomi"]["forslag"]["lor"] == "C"
    assert res["kontinuitet"]["forslag"]["lor"] == "B"
    for r in res.values():
        assert r["status"] == "OPTIMAL"
        assert not r["vakanser"]
        assert not kontrollera(d,r["forslag"])
        assert r["kraver_godkannande"]


def test_no_eligible_worker_leaves_vacancy():
    d = data()
    d["pass"][1]["kandidater"] = d["pass"][1]["kandidater"][:1]
    r = reparera(d)
    assert r["vakanser"] == ["lor"]
    assert r["forslag"]["lor"] is None


def test_locked_absent_is_blocked():
    d = data()
    d["pass"][1]["last"] = True
    assert reparera(d)["status"] == "BLOCKERAD"


def test_evening_to_morning_disallowed():
    d = data()
    d["pass"][0]["start"] = 4*1440+840
    d["pass"][0]["slut"] = 4*1440+1320
    d["pass"][1]["kandidater"] = d["pass"][1]["kandidater"][1:2]
    # B has only nine hours between duties.
    r = reparera(d)
    assert r["forslag"]["lor"] is None
    assert kontrollera(d,{"fre":"B","lor":"B","son":"A"})


def test_capacity_and_missing_windows():
    d = data()
    d["personal"][1]["max_arbetsminuter"] = 450
    d["pass"][1]["kandidater"] = d["pass"][1]["kandidater"][1:2]
    assert reparera(d)["forslag"]["lor"] is None
    d["personal"][1]["vilofonster"] = []
    with pytest.raises(ValueError):
        reparera(d)


def test_chain_reassignment():
    d = data()
    # B can fill the absent employee's pass only by handing an overlapping
    # existing assignment to C. A greedy direct replacement fails.
    d["pass"][1]["kandidater"] = d["pass"][1]["kandidater"][1:2]
    extra = deepcopy(d["pass"][1])
    extra.update(id="resurs", grund="B",
                 kandidater=[{"person":"B","kostnad_ore":100,"kontinuitetspoang":0},
                             {"person":"C","kostnad_ore":100,"kontinuitetspoang":0}])
    d["pass"].append(extra)
    r = reparera(d)
    assert r["forslag"]["lor"] == "B"
    assert r["forslag"]["resurs"] == "C"
    assert not r["vakanser"]


def test_research_archive_is_local():
    import csv
    import json
    from pathlib import Path
    root = Path(__file__).parent / "fall"
    with (root / "mpp_reference" / "index.csv").open(encoding="utf-8", newline="") as f:
        assert sum(1 for _ in csv.DictReader(f)) == 6912
    archive = json.loads((root / "mpp_reference" / "research_samples.json").read_text(encoding="utf-8"))
    assert archive["license"] == "CC BY 4.0"
    assert len(archive["cases"]) == 5
    assert all(c["data"]["ops"] for c in archive["cases"])


def test_native_hint_is_valid():
    from schemamotor.smart_repair import snabbforslag
    d = data()
    hint = snabbforslag(d)
    assert hint is not None
    assert not kontrollera(d, hint)
