"""Bygger light/schema-light.html av sida.html, motor.js, granskning.js, analys.js, de delade
assistent.js, grafer.js, ob.js, guide.js och smartrepair.js (med Smart Repair-stilen) från webben,
omplanering.js och smartrepair_latt.js (Smart Repair i webbläsaren) och tre testfall.

Kör: python light/bygg.py
"""
import json
from pathlib import Path

HAR = Path(__file__).resolve().parent
FALL = HAR.parent / "tests" / "fall"
NAMN = {"six_week_basic": "Grundfall, sex veckor", "weekend_rotation": "Helgrotation med undantag",
        "friday_rule_vacancy": "Fredagsregeln ger vakanser", "aktivitet_mote_jamna_veckor": "Möte en gång per period"}


def skydda(text):
    return text.replace("</script", "<\\/script")


# Det som lättversionen saknar av webbens stil, för Smart Repair-gränssnittet (smartrepair.js).
SR_GRUND = """
:root { --svag: #8f9b97; --kritisk-bg: var(--dalig-bg); --morgon-bg: var(--morgon); --kvall-bg: var(--kvall); --natt-bg: var(--natt);
  --over-bg: #e2eef6; --skog-2: #24524a; }
.rubrikrad { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; justify-content: space-between; }
.rubrikrad > div { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.banner:has(> svg), .banner:has(> .spinner) { display: flex; gap: 10px; align-items: flex-start; }
.banner > svg { width: 20px; height: 20px; flex: none; margin-top: 2px; }
button svg, .knapp svg { width: 16px; height: 16px; vertical-align: -3px; }
a.knapp { display: inline-flex; gap: 6px; align-items: center; text-decoration: none; font-size: 14px; border: 1px solid var(--linje);
  background: var(--yta); color: var(--text); border-radius: 7px; padding: 7px 12px; }
button.guld { background: var(--guld); color: #2b2210; border-color: var(--guld); font-weight: 700; }
button.guld svg, button.primar svg { margin-right: 4px; }
.spinner { display: inline-block; width: 13px; height: 13px; border: 2px solid currentColor; border-top-color: transparent; border-radius: 50%;
  animation: snurr .8s linear infinite; vertical-align: -1px; margin-right: 6px; flex: none; }
@keyframes snurr { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinner { animation: none; } }
.redpanel { position: fixed; z-index: 30; right: 24px; bottom: 24px; width: min(440px, calc(100vw - 32px)); background: var(--yta); border-radius: 18px;
  box-shadow: 0 18px 50px rgba(25,63,56,.22); padding: 18px; border: 1px solid var(--linje); max-height: calc(100vh - 48px); overflow: auto; }
.redpanel .falt { grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); }
@media (max-width: 640px) { .redpanel { right: 16px; bottom: 16px; } }
"""


def sr_stil():
    """Smart Repair-blocket ur webbens stil.css, så att båda versionerna ser likadana ut."""
    css = (HAR.parent / "schemawebb" / "statisk" / "stil.css").read_text(encoding="utf-8")
    a = css.index("/* ---------- Smart Repair (smartrepair.js)")
    b = css.index("/* enhetsavgränsning per konto", a)
    return SR_GRUND + css[a:b]


def main():
    exempel = []
    for stam, namn in NAMN.items():
        d = json.loads((FALL / f"{stam}.json").read_text(encoding="utf-8"))
        beskr = d.pop("beskrivning", "")
        for k in ("forvantat", "losare", "tidpunkter", "delperioder"):
            d.pop(k, None)
        exempel.append({"namn": namn, "beskrivning": beskr, "indata": d})
    motor = (HAR / "motor.js").read_text(encoding="utf-8")
    sida = (HAR / "sida.html").read_text(encoding="utf-8")
    sida = (sida.replace("__MOTOR__", skydda(motor))
                .replace("__TVASTEG__", skydda((HAR.parent / "schemawebb/statisk/tvasteg.js").read_text(encoding="utf-8")))
                .replace("__GRANSKNING__", skydda((HAR / "granskning.js").read_text(encoding="utf-8")))
                .replace("__MOTOR_HUVUDTRAD__", skydda(motor) + "\nconst MOTOR_HUVUD = MOTOR;")
                .replace("__ASSISTENT__", skydda((HAR.parent / "schemawebb" / "statisk" / "assistent.js").read_text(encoding="utf-8")))
                .replace("__OB__", skydda((HAR.parent / "schemawebb" / "statisk" / "ob.js").read_text(encoding="utf-8")))
                .replace("__INKLISTRING__", skydda((HAR.parent / "schemawebb" / "statisk" / "inklistring.js").read_text(encoding="utf-8")))
                .replace("__GUIDE__", skydda((HAR.parent / "schemawebb" / "statisk" / "guide.js").read_text(encoding="utf-8")))
                .replace("__REGELVERK__", skydda((HAR.parent / "schemawebb" / "statisk" / "regelverk.js").read_text(encoding="utf-8")))
                .replace("__KOMPETENS__", skydda((HAR.parent / "schemawebb" / "statisk" / "kompetens.js").read_text(encoding="utf-8")))
                .replace("__TEAM__", skydda((HAR.parent / "schemawebb" / "statisk" / "team.js").read_text(encoding="utf-8")))
                .replace("__ORGANISATION__", skydda((HAR.parent / "schemawebb" / "statisk" / "organisation.js").read_text(encoding="utf-8")))
                .replace("__ENHETSFIL__", skydda((HAR.parent / "schemawebb" / "statisk" / "enhetsfil.js").read_text(encoding="utf-8")))
                .replace("__BEMANNINGSBALANS__", skydda((HAR.parent / "schemawebb" / "statisk" / "bemanningsbalans.js").read_text(encoding="utf-8")))
                .replace("__GRAFER__", skydda((HAR.parent / "schemawebb" / "statisk" / "grafer.js").read_text(encoding="utf-8")))
                .replace("__OMPLANERING__", skydda((HAR / "omplanering.js").read_text(encoding="utf-8")))
                .replace("__SMARTREPAIR_LATT__", skydda((HAR / "smartrepair_latt.js").read_text(encoding="utf-8")))
                .replace("__SMARTREPAIR_CSS__", sr_stil())
                .replace("__SMARTREPAIR__", skydda((HAR.parent / "schemawebb" / "statisk" / "smartrepair.js").read_text(encoding="utf-8")))
                .replace("__ANALYS__", skydda((HAR / "analys.js").read_text(encoding="utf-8")))
                .replace("__GRUND__", (HAR.parent / "schemawebb" / "grund_forskola.json").read_text(encoding="utf-8").replace("</", "<\\/"))
                .replace("__GRUND_ALDRE__", (HAR.parent / "schemawebb" / "grund_aldreomsorg.json").read_text(encoding="utf-8").replace("</", "<\\/"))
                .replace("__EXEMPEL__", json.dumps(exempel, ensure_ascii=False).replace("</", "<\\/")))
    ut = HAR / "schema-light.html"
    ut.write_text(sida, encoding="utf-8")
    print(f"{ut} ({len(sida) // 1024} kB)")


if __name__ == "__main__":
    main()
