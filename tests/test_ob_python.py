"""schemamotor/ob.py (Smart Repair) ska räkna samma OB som schemawebb/statisk/ob.js."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from schemamotor import ob

ROT = Path(__file__).resolve().parent.parent
nod = pytest.mark.skipif(not shutil.which("node"), reason="Node saknas")


def _fall():
    rnd = random.Random(7)
    tider = [("07:00", "15:30", 30), ("13:30", "22:00", 30), ("21:45", "06:45", 0), ("06:00", "18:00", 45), ("16:00", "08:00", 0)]
    datum = ["2025-12-23", "2025-12-24", "2025-12-31", "2026-04-02", "2026-04-03", "2026-06-19", "2026-06-05",
             "2026-10-30", "2026-12-05", "2027-03-30", "2027-05-12", "2028-01-05"]
    ut = [(d, *t) for d in datum for t in tider]
    for _ in range(80):
        d = f"20{rnd.randint(25, 28)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
        ut.append((d, *rnd.choice(tider)))
    return ut


@nod
def test_samma_som_ob_js():
    fall = _fall()
    js = f"""
const OB = require({json.dumps(str(ROT / 'schemawebb/statisk/ob.js'))});
const fall = {json.dumps(fall)};
const ut = fall.map(([d, s, e, r]) => {{ const seg = OB.pass(OB.frånText(d), {{start: s, slut: e, rast: r}}, 3);
  let kr = 0, min = 0; for (const x of seg) {{ min += x.min; if (x.niva) kr += x.min / 60 * x.niva[x.kat]; }} return [Math.round(kr * 100) / 100, min]; }});
console.log(JSON.stringify(ut));
"""
    res = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    for (d, s, e, r), (kr, minuter) in zip(fall, res):
        p = ob.pass_kr(d, s, e, r, 3)
        assert p["min"] == minuter, (d, s, e)
        assert abs(p["kr"] - kr) < 0.02, (d, s, e, p["kr"], kr)


def test_julafton_ar_a_och_vardagsmorgon_utan_ob():
    assert ob.pass_kr("2026-12-24", "07:00", "15:30", 30)["kr"] > 1000
    assert ob.pass_kr("2026-12-02", "07:00", "15:30", 30)["kr"] == 0
    p = ob.pass_kr("2028-02-02", "21:45", "06:45", 0, 3)
    assert p["prognos"] and p["kr"] > 0
    assert ob.pass_kr("2028-02-02", "21:45", "06:45", 0, 0)["saknar_niva"]
