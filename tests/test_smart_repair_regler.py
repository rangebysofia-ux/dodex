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


# ---------------------------------------------------------------- lokala regler, pass i andra enheter

def test_pass_i_annan_enhet_ger_vila_och_arbetstid():
    """B har ett nattpass i en annan enhet natten före. Morgonpasset här bryter dygnsvilan och blir vakans."""
    d = data([person("A", franvaro=[(3 * DAG, 4 * DAG)]),
              person("B", fasta_pass=[{"id": "x1", "start": 2 * DAG + 1305, "slut": 3 * DAG + 405, "arbetsminuter": 540}])],
             [pass_("m3", 3, *M, "A", ["A", "B"])])
    r = reparera(d)
    assert r["forslag"]["m3"] is None
    assert any(x["kod"] in ("DYGNSVILA", "OVERLAPP") for h in r["blockerande"]["m3"] if h["person"] == "B" for x in h["regler"])
    assert kontrollera(d, {"m3": "B"})
    # utan passet i den andra enheten går det
    d["personal"][1].pop("fasta_pass")
    assert reparera(d)["forslag"]["m3"] == "B"


def test_befintligt_brott_bland_fasta_pass_gor_inte_modellen_olosbar():
    """Två fasta pass med för kort vila mellan sig (redan brott i grundplaneringen) stoppar inte omplaneringen."""
    d = data([person("A", franvaro=[(5 * DAG, 6 * DAG)]),
              person("B", fasta_pass=[{"id": "x1", "start": 1 * DAG + 810, "slut": 1 * DAG + 1320, "arbetsminuter": 480},
                                      {"id": "x2", "start": 2 * DAG + 420, "slut": 2 * DAG + 900, "arbetsminuter": 480}])],
             [pass_("m5", 5, *M, "A", ["A", "B"])])
    r = reparera(d)
    assert r["status"] == "OPTIMAL" and r["forslag"]["m5"] == "B" and not kontrollera(d, r["forslag"])


def test_ledig_helg_ar_hard_grupp():
    """Varannan helg: C är ledig helgen och får inte passet (grupp med max 0). Hellre vakans."""
    d = data([person("A", franvaro=[(5 * DAG, 6 * DAG)]), person("C")],
             [pass_("lor", 5, *M, "A", ["A", "C"])],
             grupper=[{"id": "helg:C:0", "person": "C", "pass": ["lor"], "max": 0, "regel": "HELG",
                       "text": "ledig helg enligt grundschemat (varannan helg, lokal regel)"}])
    r = reparera(d)
    assert r["forslag"]["lor"] is None
    assert any(x["kod"] == "HELG" for h in r["blockerande"]["lor"] if h["person"] == "C" for x in h["regler"])
    assert kontrollera(d, {"lor": "C"}) == ["C: ledig helg enligt grundschemat (varannan helg, lokal regel)"]
    d["grupper"][0]["max"] = 1  # undantag per person: ett extra helgpass
    assert reparera(d)["forslag"]["lor"] == "C"


def test_hogst_fem_arbetsdagar_i_foljd():
    """B arbetar mån–fre (låst). Lördag vore sjätte dagen i följd: vakans."""
    pl = [pass_(f"d{i}", i, *M, "B", ["B"], last=True) for i in range(5)]
    pl.append(pass_("lor", 5, *M, "A", ["A", "B"]))
    regler = [{"regel": "BLOCK_MAX", "max_i_rad": 5}]
    d = data([person("A", franvaro=[(5 * DAG, 6 * DAG)]),
              person("B", dagregler=regler, granser=[], max_min=9000)], pl)
    d["personal"][1]["vilofonster"] = [w for w in d["personal"][1]["vilofonster"] if w["minuter"] == 660] + \
        [{"start": 7 * DAG, "slut": 14 * DAG, "minuter": 2160}, {"start": 0, "slut": 7 * DAG + 1, "minuter": 660}]
    r = reparera(d)
    assert r["forslag"]["lor"] is None
    assert any(x["kod"] == "BLOCK_MAX" for h in r["blockerande"]["lor"] if h["person"] == "B" for x in h["regler"])


def test_inga_nya_enstaka_arbetsdagar():
    """BLOCK_MIN: ett extra pass får inte bli en ensam arbetsdag, men gärna förlänga ett block."""
    pl = [pass_("m3", 3, *M, "A", ["A", "B", "C"]), pass_("b2", 2, *K, "C", ["C"], last=True)]
    d = data([person("A", franvaro=[(3 * DAG, 4 * DAG)]),
              person("B", dagregler=[{"regel": "BLOCK_MIN"}]), person("C", dagregler=[{"regel": "BLOCK_MIN"}])],
             pl, **{})
    # C arbetar kväll dag 2 och kan inte ta morgon dag 3 (vila); B vore ensam dag
    r = reparera(d)
    assert r["forslag"]["m3"] is None
    assert any(x["kod"] == "BLOCK_MIN" for h in r["blockerande"]["m3"] if h["person"] == "B" for x in h["regler"])
    d["personal"][1]["dagregler"] = []
    assert reparera(d)["forslag"]["m3"] == "B"
