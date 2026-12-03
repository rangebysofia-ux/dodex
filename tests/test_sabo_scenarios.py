"""Realistiska men HELT syntetiska 24-platsers SÄBO-scenarier."""
import json
from pathlib import Path

from schemamotor.modell import kontrollera_indata


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples"


def read(name):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def test_bada_scenarierna_ar_strukturellt_giltiga():
    for name in ("sabo-24-bas-6v.json", "sabo-24-helgbrist-6v.json"):
        data = read(name)
        errors = kontrollera_indata(data)
        assert not errors, (name, errors)
        assert data["veckor"] == 6 and data["cykliskt"] is True
        assert len(data["team"]) == 2
        assert len(data["personal"]) == 12
        assert len({p["id"] for p in data["personal"]}) == 12
        assert all(p["id"].startswith(("A", "B", "C", "N")) for p in data["personal"])
        assert all(p["team"] in {"A", "B"} for p in data["personal"])


def test_helgbrist_har_samma_personal_och_storre_behov():
    base = read("sabo-24-bas-6v.json")
    stress = read("sabo-24-helgbrist-6v.json")
    assert base["personal"] == stress["personal"]
    assert stress["behov"]["helg"]["morgon"] > base["behov"]["helg"]["morgon"]
    assert stress["behov"]["helg"]["kvall"] > base["behov"]["helg"]["kvall"]
    assert stress["behov"]["fre"]["kvall"] > stress["behov"]["vardag"]["kvall"]
    # Vid varannan helg arbetar normalt hälften av dag/kväll-gruppen.
    day_evening = [p for p in stress["personal"] if "natt" not in p.get("dygnsdelar", [])]
    assert stress["behov"]["helg"]["morgon"] + stress["behov"]["helg"]["kvall"] > len(day_evening) // 2


def test_teambehov_summerar_till_enhetens_behov():
    for name in ("sabo-24-bas-6v.json", "sabo-24-helgbrist-6v.json"):
        d = read(name)
        for day in ("vardag", "helg"):
            for shift in ("morgon", "kvall", "natt"):
                total = sum(team["behov"].get(day, {}).get(shift, 0) for team in d["team"])
                assert total == d["behov"][day].get(shift, 0)
