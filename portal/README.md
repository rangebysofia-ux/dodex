# Dodex-portalen

Startsidan på dodex.se som samlar alla Dodex-verktyg. Allt om hur den fungerar och hur den publiceras finns i [`docs/portal.md`](../docs/portal.md).

| Fil | Vad den gör |
|---|---|
| `verktyg.json` | Listan över verktygen. **Det enda du normalt ändrar.** |
| `mallar/start.html` | Startsidan |
| `mallar/verktyg.html` | Ramen runt varje verktyg (Dodex-listen och *Byt verktyg*) |
| `gemensamt/dodex.css` | Färger, typsnitt och utseende |
| `gemensamt/logga.svg` | Dodex-loggan |
| `bygg.py` | Hämtar verktygen och bygger sidorna. Körs automatiskt av GitHub. |

Lägga till ett verktyg: be Claude Code *"Lägg till verktyget X från repot Y i Dodex-portalen"*, eller lägg själv till ett stycke i `verktyg.json` enligt exemplen där.
