"""Smart Repair: hårda regler och mjuka mål i motorn (schemamotor/smart_repair.py).

Fiktiva id-koder, inga personuppgifter. Minuter från en måndag 00:00.
Dygnsvila 11 h, veckovila 36 h och arbetstidsgränser är villkor och får aldrig viktas bort:
varje test som lämnar en vakans visar att motorn hellre lämnar passet obemannat.
"""
import pytest

from schemamotor.smart_repair import (alternativ, avvagning, forklara_vakanser, kompetensbrist, kontrollera,
                                      kostnad, reparera)

DAG = 1440


def person(pid, dagar=14, franvaro=(), max_min=6000, granser=None, bryt=900, **extra):
    return {"id": pid, "tillganglig": [[0, dagar * DAG]], "franvaro": [list(f) for f in franvaro],
            "max_arbetsminuter": max_min,
            "vilofonster": [{"start": d * DAG + bryt, "slut": (d + 1) * DAG + bryt, "minuter": 660} for d in range(dagar - 1)]
                           + [{"start": w * 7 * DAG, "slut": (w + 1) * 7 * DAG, "minuter": 2160} for w in range(dagar // 7)],
            "arbetstidsgranser": granser or [], **extra}


def pass_(sid, dag, start, slut, grund, kand, last=False, **extra):
    s, e = dag * DAG + start, dag * DAG + slut
    if slut <= start:
        e += DAG
    return {"id": sid, "start": s, "slut": e, "arbetsminuter": min(480, e - s), "grund": grund, "last": last,
            "kandidater": [{"person": p, "kostnad_ore": 0, "kontinuitetspoang": 0} if isinstance(p, str) else
                           {"person": p[0], "kostnad_ore": p[1], "kontinuitetspoang": p[2]} for p in kand], **extra}


def data(personal, passlista, dagar=14, **extra):
    return {"horisont": [0, dagar * DAG], "personal": personal, "pass": passlista, **extra}


M, K = (420, 930), (810, 1320)  # dag 07:00–15:30, kväll 13:30–22:00
N = (1305, 405)                 # natt 21:45–06:45


def test_dygnsvila_kvall_till_morgon_blir_vakans():
    """B arbetar kväll dag 2; morgonen dag 3 ger 9 h vila. Hellre vakans än brott mot 11 h."""
    d = data([person("A", franvaro=[(3 * DAG, 4 * DAG)]), person("B")],
             [pass_("k2", 2, *K, "B", ["B"]), pass_("m3", 3, *M, "A", ["A", "B"])])
    r = reparera(d)
    assert r["status"] == "OPTIMAL" and r["forslag"]["m3"] is None and r["vakanser"] == ["m3"]
    assert kontrollera(d, {"k2": "B", "m3": "B"})  # kontrollen fångar brottet
    hinder = r["blockerande"]["m3"]
    assert any(h["person"] == "B" and h["regler"][0]["kod"] == "DYGNSVILA" for h in hinder)
    assert any(h["person"] == "A" and h["regler"][0]["kod"] == "FRANVARO" for h in hinder)


def test_veckovila_36_timmar():
    """C arbetar kväll mån–fre. Söndagsmorgon ger bara 33 h sammanhängande ledigt (fre 22:00–sön 07:00)."""
    pl = [pass_(f"d{i}", i, *K, "C", ["C"], last=True) for i in range(5)]
    pl.append(pass_("son", 6, *M, "A", ["A", "C"]))
    d = data([person("A", franvaro=[(6 * DAG, 7 * DAG)]), person("C")], pl)
    r = reparera(d)
    assert r["forslag"]["son"] is None
    assert any(x["kod"] == "VECKOVILA" for h in r["blockerande"]["son"] if h["person"] == "C" for x in h["regler"])
    fel = kontrollera(d, {**{f"d{i}": "C" for i in range(5)}, "son": "C"})
    assert any("vila" in f for f in fel)


def test_arbetstidsgrans_per_vecka_och_period():
    """B får högst 8 h extra per vecka: ett av två lediga pass kan tas, inte båda."""
    pl = [pass_("m1", 1, *M, "A", ["A", "B"]), pass_("m3", 3, *M, "A", ["A", "B"])]
    d = data([person("A", franvaro=[(0, 7 * DAG)]),
              person("B", granser=[{"start": 0, "slut": 7 * DAG, "max_minuter": 480}])], pl)
    r = reparera(d)
    assert len(r["vakanser"]) == 1
    assert any(x["kod"] == "ARBETSTID" for h in r["blockerande"][r["vakanser"][0]] for x in h["regler"])
    assert kontrollera(d, {"m1": "B", "m3": "B"})
    d["personal"][1]["arbetstidsgranser"] = []
    d["personal"][1]["max_arbetsminuter"] = 480  # periodgräns
    assert len(reparera(d)["vakanser"]) == 1


def test_mertid_kostar_och_ekonomi_valjer_billigast():
    """Heltid (B) kostar övertid, deltid (C) mertid. Ekonomiprofilen väljer C."""
    pl = [pass_("m1", 1, *M, "A", ["A", "B", "C"])]
    d = data([person("A", franvaro=[(DAG, 2 * DAG)]),
              person("B", planerade_minuter=0, merkostnad_ore_per_minut=900),
              person("C", planerade_minuter=0, merkostnad_ore_per_minut=500)], pl)
    r = reparera(d, "ekonomi")
    assert r["forslag"]["m1"] == "C" and r["kostnad_ore"] == 480 * 500
    assert kostnad(d, {"m1": "B"}) == 480 * 900
    # mertid räknas bara utöver planerad tid
    d["personal"][1]["planerade_minuter"] = 480
    assert kostnad(d, {"m1": "B"}) == 0


def test_kompetenskrav_mjukt_efter_vakanser():
    """Kvällen kräver en med delegering. Motorn väljer D (har kompetensen) framför B, men lämnar aldrig vakans för den."""
    pl = [pass_("k1", 1, *K, "A", ["A", "B", "D"]), pass_("k1b", 1, *K, "E", ["E"], last=True)]
    krav = [{"id": "del", "pass": ["k1", "k1b"], "personer": ["A", "D"], "minst": 1}]
    d = data([person("A", franvaro=[(DAG, 2 * DAG)]), person("B"), person("D"), person("E")], pl, kompetenskrav=krav)
    r = reparera(d)
    assert r["forslag"]["k1"] == "D" and not r["kompetensbrist"]
    assert [s["mal"] for s in r["steg"]][:2] == ["vakanser", "kompetens"]
    # utan någon med kompetensen: passet bemannas ändå, bristen redovisas
    d["pass"][0]["kandidater"] = [c for c in d["pass"][0]["kandidater"] if c["person"] != "D"]
    r = reparera(d)
    assert r["forslag"]["k1"] == "B" and not r["vakanser"]
    assert kompetensbrist(d, r["forslag"]) == [{"krav": "del", "saknas": 1, "pass": ["k1", "k1b"]}]


def test_nattpass_over_midnatt():
    """Nattpass 21:45–06:45. N1 slutar 06:45 tisdag och kan inte ta dagpasset 07:00 samma morgon,
    men kan ta nästa natt (15 h vila)."""
    bryt_natt = 405
    pl = [pass_("n1", 1, *N, "N1", ["N1"], last=True),
          pass_("m2", 2, *M, "A", ["A", "N1"]),
          pass_("n2", 2, *N, "N2", ["N2", "N1"])]
    d = data([person("A", franvaro=[(2 * DAG, 3 * DAG)]), person("N1", bryt=bryt_natt),
              person("N2", bryt=bryt_natt, franvaro=[(2 * DAG + 1305, 3 * DAG + 405)])], pl)
    r = reparera(d)
    assert r["forslag"]["m2"] is None
    assert r["forslag"]["n2"] == "N1"
    assert not kontrollera(d, r["forslag"])


def test_periodgrans_kontextpass_raknas():
    """Ett låst kontextpass söndag kväll före perioden hindrar måndagsmorgonen (9 h vila)."""
    pl = [pass_("kontext", 6, *K, "B", ["B"], last=True), pass_("m7", 7, *M, "A", ["A", "B"])]
    d = data([person("A", franvaro=[(7 * DAG, 8 * DAG)]), person("B")], pl)
    r = reparera(d)
    assert r["forslag"]["kontext"] == "B" and r["forslag"]["m7"] is None


def test_last_pass_och_last_person():
    pl = [pass_("m1", 1, *M, "A", ["A", "B"], last=True), pass_("m2", 2, *M, "A", ["A", "B"])]
    d = data([person("A"), person("B")], pl)
    r = reparera(d)
    assert r["forslag"]["m1"] == "A" and not r["andringar"]
    assert kontrollera(d, {"m1": "B", "m2": "A"}) == ["m1: låst pass ändrat"]
    d["personal"][0]["franvaro"] = [[DAG, 2 * DAG]]
    assert reparera(d)["status"] == "BLOCKERAD"


def test_samtidiga_storningar():
    """Två sjuka samma dag, ett ökat behov och en vikarie med begränsad tid: inga hårda brott,
    vakanserna minimeras och förklaras."""
    pl = [pass_("m1a", 1, *M, "A", ["A", "C", "V"]), pass_("m1b", 1, *M, "B", ["B", "C", "V"]),
          pass_("k1", 1, *K, "C", ["C", "V"]), pass_("ny", 1, *K, None, ["C", "V"])]
    d = data([person("A", franvaro=[(DAG, 2 * DAG)]), person("B", franvaro=[(DAG, 2 * DAG)]), person("C"),
              person("V", max_min=480)], pl)
    res = alternativ(d, profiler=("stabilitet", "ekonomi", "kontinuitet", "balanserad"))
    for r in res.values():
        assert r["status"] == "OPTIMAL" and not kontrollera(d, r["forslag"])
        assert len(r["vakanser"]) == 2  # C och V kan bara ta ett pass var
        assert set(r["blockerande"]) == set(r["vakanser"])


def test_overtaligt_pass_ar_inte_vakans():
    pl = [pass_("m1", 1, *M, "A", ["A"], valfri=True)]
    d = data([person("A", franvaro=[(DAG, 2 * DAG)])], pl)
    r = reparera(d)
    assert r["vakanser"] == [] and r["overtaliga_vakanta"] == ["m1"]


def test_avvagning_ger_kurva_och_bevis():
    """Frånvarons pass kan bara täckas genom kedjebyten. Fler ändringar ger färre vakanser."""
    pl = [pass_("m1", 1, *M, "A", ["A", "B"]), pass_("k1", 1, *K, "B", ["B", "C"]),
          pass_("m2", 2, *M, "A", ["A", "B"]), pass_("k2", 2, *K, "B", ["B", "C"])]
    d = data([person("A", franvaro=[(DAG, 3 * DAG)]), person("B"), person("C")], pl)
    a = avvagning(d, 2.0)
    pts = [(p["vakanser"], p["andringar"]) for p in a["punkter"]]
    assert pts[0] == (2, 2) and pts[-1][0] == 0 and a["lagsta_vakanser"] == 0
    assert all(x[0] > y[0] and x[1] < y[1] for x, y in zip(pts, pts[1:]))
    assert all(p["bevisad"] and not p["fel"] for p in a["punkter"])


def test_genomforbar_utan_bevis_markeras():
    """Med en mycket kort tidsgräns får resultatet inte kallas optimalt om ett steg saknar bevis."""
    pl = [pass_(f"m{i}{j}", i, *M, f"P{j}", [f"P{k}" for k in range(6)]) for i in range(1, 7) for j in range(3)]
    d = data([person(f"P{k}", franvaro=[(2 * DAG, 3 * DAG)] if k < 2 else ()) for k in range(6)], pl)
    r = reparera(d, tid_per_steg=0.001)
    if r["status"] == "OPTIMAL":
        assert all(s.get("bevisad") for s in r["steg"])
    else:
        assert r["status"] in ("FEASIBLE", "UNKNOWN") and r.get("optimalitet") in ("genomforbar", None)


def test_vikter_valideras():
    d = data([person("A")], [pass_("m1", 1, *M, "A", ["A"])])
    with pytest.raises(ValueError):
        reparera(d, "balanserad", vikter={"andringar": -1})
    assert forklara_vakanser(d, {"m1": "A"}) == {}
