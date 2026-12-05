# Instruktioner för kodagenter

Det här projektet bygger ett system för cykliska grundscheman i dygnet runt-verksamhet inom äldreomsorg och funktionsstöd i svenska kommuner (Kommunal, HÖK/AB). Läs den här filen och `docs/regelhierarki.md` innan du ändrar något.

## Systemets delar

- `schemamotor/build.py` – lägger schemat med OR-Tools CP-SAT i två faser (mönster, sedan passlängder) och lexikografisk optimering.
- `schemamotor/validate.py` – fristående granskning av ett färdigt schema. **Får aldrig importera något från build.py.** Ett test kontrollerar det. Den ska kunna fånga fel i motorn.
- `schemamotor/explain.py` – hittar en minimal uppsättning regler som krockar.
- `schemamotor/compare.py` – kör och jämför scenarier.
- `schemamotor/modell.py` – kontroll av indata med Pydantic och felmeddelanden på svenska. Avtal och lag kan inte försvagas här.
- `schemamotor/balans.py` – bemanningsbalans före schemaläggningen. Ska förutsäga lösarens vakanta pass för testfallen.
- `schemamotor/bemanningsbalans.py` och `schemawebb/statisk/bemanningsbalans.js` – bemanningsbalans som i verksamhetens Excel-mall (budget, behov, personal, övrig arbetstid) och import av mallen. Namn blir id-koder. Se `docs/bemanningsbalans.md`.
- `schemamotor/onskemal.py` – varningar för önskemål som inte påverkar något eller krockar.
- `schemamotor/export.py` – Excel och PDF.
- `schemamotor/justera.py` – räknar om ett schema som användaren har justerat för hand (rast, arbetstid, vakanser). Om reglerna följs avgör validate.py.
- `schemamotor/analys.py` – underlag, bemanningsförslag inom budget och konsekvenser av lagda scheman. Se `docs/analys.md`.
- `schemamotor/smart_repair.py` och `schemamotor/omplanering.py` – Smart Repair: datumlagd omplanering av ett aktiverat grundschema (CP-SAT, lexikografiskt: vakanser, kompetens, profil). Hårda regler är villkor och viktas aldrig. Adaptern bygger delproblemet med kontextvecka före och efter och granskar resultatet med validate.py. Lokala regler (lediga helger, dagar i följd) är villkor men kallas aldrig avtal. `schemamotor/ob.py` översätter ob.js för kostnaden. `schemawebb/statisk/smartrepair.js` är gränssnittet och delas med lättversionen, där `light/omplanering.js` räknar heuristiskt (alltid märkt genomförbar) och `light/smartrepair_latt.js` kopplar in den. Ändras en regel i omplanering.py ska den ändras i omplanering.js också. Grundschemat ändras aldrig; godkända omplaneringar sparas separat som faktisk planering. Två lägen (`lage`): periodomplanering (standard i gränssnittet, ingen mertid eller övertid, saldo ±11 h till nästa period, semester och utbildning räknas som arbetstid, beslut 42) och korttidsfrånvaro. Se `docs/smart-repair.md`.
- `schemawebb/` – webbtjänst (FastAPI, SQLite) och gränssnitt i `statisk/` (vanlig JavaScript, inget byggsteg). Konton med roller (chef hanterar konton); alla inloggade får godkänna och aktivera scheman (`SCHEMA_GODKANNARE=chef` begränsar), och ett godkänt schema är låst (`docs/godkant-schema.md`).
- `light/` – lättversion som körs helt i webbläsaren: `motor.js` (heuristisk schemaläggning, samma hårda regler), `granskning.js` (fristående översättning av validate.py, får inte dela kod med motor.js), `sida.html` (gränssnitt), `analys.js` (översättning av analys.py för Simulering, jämförs med `tests/test_analys_light.py`). `python light/bygg.py` bygger `light/schema-light.html`. Ändras en regel i Python ska den ändras här också.
- `schemawebb/statisk/ob.js` – OB enligt AB 25 § 21, kalenderstyrt med daterade beloppsnivåer. Delas av webben och lättversionen. Se `docs/ob.md`. Kontrollerade belopp läggs bara till efter kontroll mot primärkälla. Efter sista kontrollerade nivån räknas en prognos (standard 3 % per år, användarens beslut), alltid märkt som prognos och aldrig kallad avtal.
- `schemawebb/statisk/guide.js` – startsidan (Vad vill du göra?) och guiden för en ny enhet, och redigeringen av starttider för dagpassen (`docs/starttider.md`). Delas av webben och lättversionen. Räknar bara förslag; reglerna ligger i motorn och granskningen.
- `schemawebb/statisk/inklistring.js` – tolkar personal och behov som klistras in från Excel eller text, för startguiden. Namn blir id-koder och sparas aldrig. Delas av webben och lättversionen. Se `docs/inklistring.md`.
- `schemawebb/statisk/team.js` – team i en arbetsgrupp: eget behov per team, hemteam per person, gemensam personal. Enhetens behov = summan av teamens. Motorn: mjukt mål `hemteam` och `fordela_team`; granskningen: regel TEAM. Delas av webben och lättversionen. Se `docs/team.md`.
- `schemawebb/statisk/kompetens.js` – kompetensbaserade behov och planering: organisationens kompetenslista, fliken Kompetens (medarbetarnas kompetenser, krav per pass), kompetensbalans, täckningskort och utbildningsförslag. Motorn: mjukt mål `kompetens` direkt efter vakanserna, inga extra pass; granskningen: regel KOMPETENS. Delas av webben och lättversionen. Se `docs/kompetens.md`.
- `schemawebb/statisk/regelverk.js` – regelverk per enhet (dag/kväll/helg, 40-timmarsvecka, funktionsstöd med Bilaga J): sätter heltid, lokala regler och synliga avvikelser, aldrig avtal eller lag. Delas av webben och lättversionen. Se `docs/regelverk.md`.
- `schemawebb/statisk/organisation.js` – organisationsstruktur: enheterna ordnas under verksamheter (Äldreomsorg › SÄBO, ORDBO, LSS, Förskola …), fritt antal nivåer. Bara ordning, påverkar inte schemaläggningen. Delas av webben och lättversionen. Se `docs/organisation.md`.
- `schemawebb/statisk/enhetsfil.js` – enhetsfil: en enhet med inställningar och scheman som sparas i webben eller lättversionen och öppnas i den andra. Indata förs över orörd; scheman granskas om när filen öppnas. Se `docs/enhetsfil.md`.
- `schemawebb/statisk/grafer.js` – nyckeltal och grafer (översikt, värmekarta, simulering) och balansmallen (behov, arbetsmiljö, budget, kvalitet; `docs/balansmall.md`), delas av webben och lättversionen. Fristående, inga regler.
- `schemawebb/statisk/assistent.js` – schemaassistentens verktyg, delas av webben (`chatt.js`, `/api/assistent`) och lättversionen. Assistenten får bara föreslå ändringar; de tillämpas först när användaren godkänner. Den får aldrig ändra regler eller skriva kod som körs i lösaren. Se `docs/assistent.md`.
- `copilot/grundschema-analys/`, `copilot/dodex-bemanningsanalys/`, `copilot/dodex-schemamall/` (skapar schemafiler i DODEX struktur med `scripts/skapa_schemamall.py`; testas i `tests/test_copilot_schemamall.py`) och `copilot/dodex-helhet/` – agenter och färdigheter (SKILL.md) för Microsoft 365 Copilot. `copilot/agent-instruktioner.txt` styr samspelet när grundschemaanalys och bemanningsanalys används i samma agent (`copilot/samspel.md`). Innehåll: analys av grundscheman, och ett helhetsstöd (nulägesanalys, bemanningsbalans och budget, scenarier, kompetens, beslutsunderlag). Instruktioner och kunskapsfiler (Markdown och Word); filerna 1–4 ska vara lika i båda. Bygger på `docs/regelhierarki.md`; uppdatera kunskapsfilerna när en regel eller ett beslut ändras. Se README i mappen.
- `docs/` – regler, modell och dataformat. Uppdatera dokumentationen i samma ändring som koden.
- `tests/fall/` – testfall med fältet `forvantat`. `tests/test_motor.py` kör dem.

## Regler som aldrig får försvagas

Ändra aldrig standardvärdena utan att användaren uttryckligen ber om det. Användaren kan låsa upp regel 1 och 5b för en enhet i gränssnittet (fältet `avvikelser` i indata); koden får aldrig göra det på egen hand, och en avvikelse ska alltid synas för användaren:

1. Dygnsvila 11 h och veckovila 36 h (avtal) samt rast efter 5 h arbete (lag) är hårda.
2. Behovet är högsta *mjuka* nivå. Gör det aldrig hårt: en vakans är bättre än ett avtalsbrott.
3. Antal pass väger tyngre än passlängd. 4,75 pass per vecka för dag och kväll.
4. Morgonpass har fast start, kvällspass fast slut, längden anpassas i fönstret 12–18. Användaren har beslutat att en enhet får ange fler starttider för dagpass (`morgon_starter`, beslut 24 i regelhierarki.md); standard är fast start. På samma sätt får en enhet ange fler sluttider för kvällspass (`starttider.kvall`, beslut 41); standard är fast slut.
5. Ingen fredagskväll före ledig helg.
5b. Varannan helg är hård och låst för enheten. Undantag får bara göras per person.
6. Lokala regler (varannan helg, block 2–5 dagar, 4,75 pass) får aldrig kallas avtalsregler i text eller gränssnitt.

## Kom igång

```bash
pip install -e ".[dev]"
pytest -q
SCHEMA_LOKAL_DEMO=1 uvicorn schemawebb.app:app --host 127.0.0.1 --port 8000      # webbtjänsten, utan lösenord lokalt
python light/bygg.py                         # bygger lättversionen
```

Kontrollera lättmotorn mot Python-granskningen (kräver Node):

```bash
node -e "const M=require('./light/motor.js');const fs=require('fs');fs.writeFileSync('/tmp/s.json',JSON.stringify(M.los(require('./tests/fall/six_week_basic.json'),{sekunder:5})))"
python -m schemamotor.validate tests/fall/six_week_basic.json /tmp/s.json
```

## Arbetssätt

- Kör `pytest -q` före och efter varje ändring. Alla tester ska passera. Testerna tar cirka tio minuter.
- Lägg till ett testfall i `tests/fall/` för varje ny regel: ett som ska gå att lösa och ett som ska vara olösbart, med förväntad konflikt.
- Ny regel = tre ställen: modellen (build), granskningen (validate, skriven oberoende) och förklaringen (en regelgrupp med text och nivå i explain).
- Lägg inte till beroenden utan att motivera dem i commit-meddelandet.
- Personuppgifter: använd id-koder i testdata och loggar, aldrig namn.
- Text som användare ser skrivs på svenska med å, ä och ö.
- Gör en uppgift i taget från `ROADMAP.md` och bocka av den.
- Testa före publicering (användarens beslut 2026-11-10): ändringar pushas först till grenen `test`. Användaren provar lättversionen på https://raw.githack.com/rangebysofia-ux/dodex/test/light/schema-light.html. Först när användaren säger *publicera* slås `test` ihop med `main` och artefakten på claude.ai uppdateras.

## Kända begränsningar

Se `docs/optimering.md`. Öppna frågor som användaren inte har beslutat finns i `docs/regelhierarki.md`; gissa inte, lämna dem konfigurerbara.
