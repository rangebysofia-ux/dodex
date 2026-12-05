# Dodex Smart Repair

Matematisk omplanering av ett **godkänt och aktiverat grundschema** på riktiga datum, när någon är frånvarande, ett pass blir vakant eller behovet ändras. Smart Repair föreslår alternativ; ingenting ändras förrän en behörig person godkänner, och grundschemat ändras aldrig.

## I webben

Menyn **Smart Repair** (`#/e/{enhet}/smart-repair`, `schemawebb/statisk/smartrepair.js`).

1. **Välj aktiverat grundschema, period** (högst 42 dagar) **och läge**: *Periodomplanering* (standard) eller *Korttidsfrånvaro*, se nedan. Schemavalet ställer in aktiveringens första vecka. Datumen styr vilket grundschema som gäller varje dag och ett schema­byte inom perioden visas. Kapacitetstabellen visar bemannade pass och behov tillsammans med skillnaden.
2. **Registrera störningar direkt i schemat.** Schemat visar faktiska arbetstider per medarbetare och dag, vakanta platser och kapacitet mot behov per dag, kväll och natt (helg markerad).
   - Tryck på ett **pass**: frånvaro för passet, frånvaro hela dagen (sjuk, vård av barn, semester, utbildning, tjänstledig, annan), gör passet vakant, lås passet.
   - Tryck på en **medarbetare**: frånvaro under flera dagar, vakant tjänst hela perioden, lås medarbetaren (behåller sina pass, får inga nya).
   - Tryck på en **dag**: ändrat behov (+/− per dygnsdel, valfritt med kompetenskrav), lås alla pass den dagen.
   - **Vikarier att tillgå**: id-kod och dygnsdelar. Inga namn.
   - **Saldo** (periodomplanering): ingående saldo per medarbetare, föreslaget från förra periodens godkända omplanering och möjligt att ändra, och saldoramen (standard ±11 h).
   - **Gränser och beräkning**: mertid/övertid per vecka (korttidsfrånvaro), mertid/övertid per kalenderår, genomsnittlig veckoarbetstid och beräkningsperiodens längd, timkostnad, OB i kostnaden (på/av), enstaka extrapass (avvikelse från en lokal regel), tid per optimeringssteg och vikterna för den balanserade profilen.
   Förhandsvisningen räknas av servern (`POST …/smart-repair/forhandsvisa`) och sparar inget.
3. **Optimera.** Beräkningen körs i en egen kö i bakgrunden (`POST /api/enheter/{id}/smart-repair`).
4. **Alternativ.** Fyra profiler: *stabilitet*, *ekonomi*, *kontinuitet* och *balanserad*, var och en med vakanser, ändrade pass, merkostnad och andel ordinarie personal och en märkning **Bevisat optimal** eller **Genomförbar**. Schemat kan växlas mellan **Före** och **Efter**; ändrade pass har guldkant och visar vem de kom från, pass som gått till någon annan visas överstrukna.
5. **Avvägning.** En kurva med minsta antal vakanser för varje antal ändrade pass. Varje punkt kan väljas, granskas och godkännas som ett eget alternativ.
6. **Konsekvenser** enligt balansmallens fyra perspektiv: behov (vakanser före/efter, täckningsgrad, saknad kompetens), arbetsmiljö (ändrade pass, berörda, mertid, kortaste vila, extra helgpass, minsta kvar av årets mertid eller beräkningsperiodens snitt), ekonomi (mertid/övertid, vikarietimmar, OB, merkostnad) och kvalitet (andel ordinarie personal, vikariepass). Under konsekvenserna listas de lokala regler som följts och eventuella avvikelser.
7. **Kvarvarande vakanser** med de regler som hindrar varje kandidat (dygnsvila, veckovila, arbetstid, överlapp, frånvaro, behörighet), och om det är bevisat att fler inte går att täcka.
8. **Beslut.** Godkänn (samma behörighet som för att godkänna scheman, `SCHEMA_GODKANNARE`) eller förkasta, med kommentar. **Excel**: sammanfattning, före, efter med ändringar markerade, ändringar, vakanser med hinder och kapacitet. **Underlag till Holly**: se nedan.

## Två lägen: periodomplanering och korttidsfrånvaro

**Periodomplanering** (`lage: "period"`, standard i gränssnittet, beslut 42 i `docs/regelhierarki.md`). Grundschemat rullar, till exempel 6 veckor. Inför varje period lyfts grunden upp och justeras för kända händelser: semester, utbildning och annan ledighet. Omplaneringen är inte övertidsberedskap:

- Ingen mertid eller övertid. Arbetstiden räknas över hela perioden, och skillnaden mot grunden blir **saldo till nästa period**: `saldo ut = saldo in + (arbetad tid − grundtid)`, där grundtiden är periodens tid i grundschemat minus frånvaro som inte är arbetstid.
- Saldot får vara högst ±`saldo_minuter` (standard 660, alltså ±11 h). Det är ett hårt villkor per person (golv och tak för periodens arbetstid), aldrig en vikt. Gränsen är användarens uppgift om AB och inte kontrollerad mot avtalstexten; den ändras i inställningarna.
- **Utbildning** är arbetstid. **Semester** räknas som arbetstid med passets nettotid i grundschemat (semesterkvoten). Båda tas bort ur schemat men räknas i saldot som arbetat. Sjukdom, vård av barn, tjänstledighet och annan frånvaro sänker grundtiden; de passen behöver inte arbetas in.
- Veckogränsen är 48 h (`max_minuter_vecka`). Kalenderårets mertid räknas inte.
- Ingående saldo (`saldo`, minuter per person) föreslås från den senaste godkända periodomplaneringen som slutar före perioden (`saldo_forslag`). Ett angivet saldo går före förslaget.
- Kostnaden räknar inte mertid eller övertid, bara vikarier (med OB). Konsekvenserna visar saldo in, förändring och saldo ut per berörd medarbetare och största saldo efter perioden; Excel får fliken *Saldo*.
- Arbetstidsgolvet (`arbetstidsgolv` i `smart_repair`: start, slut, `min_minuter`) är nytt i modellen och kontrolleras även i `kontrollera` (ARBETSTID, minst).

**Korttidsfrånvaro** (`lage: "akut"`, standard i API:t för bakåtkompatibilitet). Sjukdom och annan oplanerad frånvaro nära inpå: pass täcks med mertid och övertid inom gränserna nedan, och år och beräkningsperiod räknas.

## Grundschema och faktisk planering hålls isär

- Grundschemat (`korningar`, `aktiveringar`) läses men skrivs aldrig.
- En omplanering sparas i tabellen `omplaneringar` med störningar, inställningar, alla alternativ och beslutet.
- En **godkänd** omplanering är faktisk planering. Nästa omplanering som överlappar använder den som utgångsläge: dess tilldelningar, frånvaro och vikarier gäller fortfarande (`godkanda` i `omplanering.bygg`).
- Godkännande jämför underlaget med den version som beräknades. Vid ändrade aktiveringar, arbetstidsunderlag, enhetsinställningar eller godkända omplaneringar som påverkar modellen returneras 409. Beslut och revisionspost sparas i samma transaktion. Äldre, oavgjorda förslag måste räknas om en gång för att få en underlagsversion.

## Behörighet, enhetsavgränsning och revisionslogg

- Alla vägar kräver inloggning. Godkännande kräver samma rätt som att godkänna scheman.
- **Enhetsavgränsning:** en chef kan begränsa ett konto till vissa enheter (`PUT /api/anvandare/{namn}/enheter`, tom lista = alla). Kontot når då bara de enheternas omplaneringar, export, Holly-underlag och logg (403 annars). Chefer når alla. Enhetslistan, enhetssidorna, körningar och sparade analyser använder samma avgränsning. På sidan **Konton** visar kolumnen Enheter begränsningen, och en chef ändrar den med *Ändra*.
- **Revisionslogg** (`revisionslogg`, bara tillägg): skapad, beräknad, godkänd, förkastad, export och ändrad behörighet, med vem, roll, tid, enhet och detaljer. `GET /api/enheter/{id}/revisionslogg`, knappen Revisionslogg i gränssnittet.

## Modell (schemamotor/smart_repair.py)

Fast datumlagd bemanningsplats per pass (MPP). Absoluta heltalsminuter från horisontens måndag 00:00.

**Hårda villkor, viktas aldrig:** tillgänglighet och frånvaro, verifierad kandidatlista (dygnsdel, kompetens på nya pass, låst medarbetare), låsta pass, fasta pass i andra enheter (`fasta_pass`), minst 11 h mellan två pass, sammanhängande vila i varje dygnsvilofönster (11 h från personens dygnsbryt) och veckovilofönster (36 h, kalendervecka), högsta arbetstid per kalendervecka, för horisonten, per kalenderår och per beräkningsperiod.

**Lokala regler som villkor** (de är lokala regler, inte avtal, och kallas aldrig avtal): passgrupper (`grupper`) med högsta antal pass, för lediga helger enligt grundschemat (varannan helg, regel 5b; max 0, eller 1 vid `extra_helgpass`) och ingen fredagskväll före ledig helg (regel 5); dagregler per person (`dagregler`): högst `block_max` arbetsdagar i följd (`BLOCK_MAX`), nätter i rad för nattpersonal (`NATT_I_RAD`), kvällar i rad bara när regeln är hård i enheten (`KVALL_I_RAD`), och inga nya enstaka arbetsdagar (`BLOCK_MIN`, block minst 2 dagar). Användaren kan tillåta enstaka extrapass för en omplanering (`tillat_enstaka_pass`); det visas alltid som avvikelse.

**Konstanter:** brott som redan finns enbart mellan låsta och fasta pass (till exempel i grundschemat eller i en annan enhet) gör inte modellen olöslig; gränsen blir då det som redan är planerat, och omplaneringen får aldrig göra brottet större.

**Mjuka mål, lexikografiskt:** 1) vakanser (behovet är högsta mjuka nivå; en vakans är bättre än ett avtalsbrott), 2) kompetenskrav (minst så många med kompetensen per dag och dygnsdel, som i grundmotorn), 3) profilens mål:

| Profil | Mål i ordning |
|---|---|
| stabilitet | viktade ändringar, kostnad, kontinuitet |
| ekonomi | kostnad, ändringar, kontinuitet |
| kontinuitet | kontinuitetspoäng, ändringar, kostnad |
| balanserad | viktad summa av normerade ändringar, kostnad och kontinuitet (vikter 0–5), sedan ändringar, kostnad |

**Bevisad optimalitet och genomförbarhet:** varje steg körs med tidsgräns. Status `OPTIMAL` (märkt *Bevisat optimal*) bara om alla steg är bevisat optimala. Lösaren får som startförslag först alla tillåtna pass i grundschemat och bara om det inte är möjligt enbart de låsta (`snabbforslag`); ett startförslag är aldrig ett villkor. Stoppar ett steg på tidsgräns sparas den bästa lösningen som `FEASIBLE` (*Genomförbar*), med lösarens undre gräns per steg, och lägre prioriterade steg körs inte. Ett obevisat värde låses aldrig in.

**Avvägning** (`avvagning`): epsilon-metoden. Först minsta möjliga ändringar (frånvarandes pass ändras alltid), sedan för varje budget minsta antal vakanser och därefter minsta ändring, tills lägsta möjliga vakanser nås. Punkterna är icke-dominerade när båda stegen är bevisade.

**Kostnad (öre):** vikariepass kostar timkostnad × vikariefaktor (1,15). Egen personal kostar bara arbetad tid utöver planerad tid i horisonten: deltid mertidsfaktor 1,0, heltid övertidsfaktor 1,8. Timkostnad per medarbetare och vikarie (`timkostnad_kr` i personalen), annars enhetens, annars schablon 300 kr. **OB** enligt AB 25 § 21 (`schemamotor/ob.py`, samma belopp och regler som `ob.js`) läggs till för pass som går till någon annan än ordinarie; efter sista kontrollerade beloppsnivån räknas prognos, märkt som prognos. En uppskattning, inte lön.

**Kontinuitet:** 0 för ordinarie person, 1 för kollega som arbetar samma dygnsdel dagen före eller efter, 2 annars, +1 för annat team, 5 för vikarie.

**Vakansförklaring** (`forklara_vakanser`): för varje kvarvarande vakans prövas varje kandidat direkt i lösningen och de hårda regler som bryts redovisas. Är vakanssteget bevisat optimalt finns ingen kedja av byten som täcker fler pass.

Resultatet granskas två gånger: `smart_repair.kontrollera` (oberoende av modellen, inom delproblemet) och den fristående regelkontrollen `validate.py` på den datumlagda planen (dygnsvila, veckovila, rast). Nya brott jämfört med läget före gör alternativet ogiltigt för godkännande.

## Adapter (schemamotor/omplanering.py)

- Rullar ut aktiverade grundscheman (`planering.generera_daterade_pass`) för perioden plus **en kontextvecka före och efter**, i hela kalenderveckor. Kontextpassen är låsta, så vila och arbetstid räknas över periodgränserna. Frånvaro i kontexten tar bort passet.
- Dygnsbryt per person tas från `validate.kontrollera` av grundschemat (nattpersonal: där nattpassen slutar). Veckobryt från regelprofilen. Veckovilan är aldrig kortare än 36 h.
- Behovet per dag och dygnsdel kommer från enhetens behov plus ändringar. Saknas personal skapas vakanta platser med den vanligaste passtiden för veckodagen. Överskott märks som resurs (`valfri`): blir de tomma räknas det inte som vakans.
- Arbetstidsgränser: per kalendervecka högst planerad tid + `max_extra_minuter_vecka` (standard 9 h), aldrig över 48 h; för horisonten planerad tid + `max_extra_minuter_period` (18 h). Vikarier högst 40 h per vecka och `max_pass` pass.
- Kandidater: dygnsdelarna personen arbetar (dagpersonal tar inte natt), kompetens på pass som kräver det, inte låsta medarbetare. Uteslutna får en orsak som visas i vakansförklaringen.
- Jourpass (Bilaga J) är låsta och flyttas inte.
- **Sommartid:** tider räknas i verkliga minuter i Europe/Stockholm (`zoneinfo`). Ett nattpass över omställningen är en timme längre (oktober) eller kortare (mars), både i vila och i arbetstid; dygnsfönster följer lokal tid. Passets `sommartid` visas i gränssnittet.
- **Rast:** efter omplaneringen placeras rasten i varje pass (`placera_raster`) så att inget arbetspass är längre än 5 h i följd (lag), med så få samtidiga raster per dag och dygnsdel som möjligt, nära mitten. `granska_raster` kontrollerar placeringen oberoende. Rasten visas i schemat och i Excel.
- **Längre referensperioder:** kalenderår med högst `max_extra_minuter_ar` (standard 200 h, ATL 8 och 8 a §§) och beräkningsperiod på `berakningsperiod_manader` (standard 4, kalenderjusterade) med högst `max_snitt_minuter_vecka` i snitt (48 h, ATL 10 b §). Tidigare extra tid kommer från godkända omplaneringar (`faktisk_extra`, senaste godkända gäller per datum). Kollektivavtal kan ge andra värden. Ändra dem då i inställningarna. Kända pass i andra enheter räknas också in i beräkningsperiodens genomsnitt.
- **Pass i andra enheter:** medarbetare kopplas mellan enheter med samma anställnings-id (`anstallning`, en id-kod). Deras grundschema och godkända omplaneringar i andra enheter blir fasta pass (`externa`) som räknas i vila och arbetstid och syns som *annan enhet* i schemat, utan den andra enhetens namn. Överlappar ett externt pass ett eget pass i grundschemat kan det egna passet inte bemannas av personen och blir en vakans att täcka (hindret visas som *Överlapp*).

## Lättversionen

Lättversionen har samma gränssnitt (`smartrepair.js`), med `light/omplanering.js` som räknar i webbläsaren och `light/smartrepair_latt.js` som kopplar ihop dem och sparar omplaneringarna bredvid enheterna. Knappen **Smart Repair** finns i enheten och i schemavyn. Godkända och aktiverade scheman används som grundschema.

- Underlaget byggs på samma sätt som i `omplanering.py`: samma pass, tider, sommartid, lediga helger, dagregler och referensperioder (jämförs i `tests/test_smart_repair_light.py`).
- Sökningen är heuristisk: direkt insättning, bytkedjor i tre led (även att släppa ett överbemannat pass) och omstarter inom tidsgränsen, sedan förbättring efter profilens mål. Samma hårda och lokala regler är villkor och viktas aldrig.
- Båda lägena finns, med samma saldoregler; ingående saldo föreslås från de godkända omplaneringarna i enheten.
- Förslagen märks alltid **Genomförbar**, aldrig bevisat optimala, och ingen avvägningskurva räknas. Webbtjänstens lösare kan bevisa optimalitet.
- Varje förslag granskas av `granskning.js` (dygnsvila, veckovila, rast) och rastkontrollen. Testerna granskar dessutom förslagen med `smart_repair.kontrollera` i Python.
- Excel finns; Holly-underlag och revisionslogg finns bara i webbtjänsten. I lättversionen är du ensam användare och godkänner själv.

## Holly

`GET /api/smart-repair/{id}/holly` ger ett strukturerat underlag (version 1): period, läget före, varje alternativ med status, optimalitet, konsekvenser, ändrade pass och kvarvarande vakanser med hinder, valt alternativ och beslut. Bara id-koder och tider. Underlaget är till för att en förklarande assistent ska kunna beskriva alternativen för en chef; det innehåller inga instruktioner och kan inte ändra något. Ingen språkmodell anropas härifrån ännu; i gränssnittet hämtas underlaget som JSON. Kopplingen till Holly görs när användaren har beslutat hur.

## Tester

- `tests/test_smart_repair.py`: ursprungliga regressionsfall (frånvaro, kedjebyte, låst pass, kväll–morgon, kapacitet, forskningsarkivet).
- `tests/test_smart_repair_regler.py`: dygnsvila, veckovila, arbetstidsmått per vecka och period, mertid och kostnad, kompetenskrav, nattpass över midnatt, periodgräns med kontextpass, låsta pass, samtidiga störningar, resursplatser, avvägningskurva, bevisad mot genomförbar.
- `tests/test_smart_repair_utbyggnad.py`: sommartid (höst och vår), rastplacering, lediga helger och fredagskväll, dagregler och avvikelse, årsgräns från tidigare omplaneringar, pass i andra enheter, OB och individuell timkostnad.
- `tests/test_ob_python.py`: `ob.py` mot `ob.js`.
- `tests/test_smart_repair_period.py`: periodomplanering: saldoramen hård åt båda håll, semester och utbildning som arbetstid, sjukdom sänker grundtiden, ingen mertid, saldoförslag och eget saldo.
- `tests/test_smart_repair_light.py`: lättversionens underlag och förslag mot Python, även periodläget.
- `tests/test_smart_repair_webb.py`: adaptern på ett lagt och granskat grundschema (hela veckor, låst kontext, frånvaro per pass, samtidiga störningar med låst medarbetare, låst dag, kompetens och vikarie, fristående regelkontroll), hela API-flödet med godkännande, Excel, Holly-underlag, faktisk planering som utgångsläge och föråldrad beräkning, svenska felmeddelanden, behörighet och enhetsavgränsning.

## Kvarvarande begränsningar

- **Kompetensmix:** en uttryckligen kompetenskrävande bemanningsplats kräver behörig personal även vid överkapacitet. Bemanningsplatsen kan stå vakant trots att det finns tillräckligt många i tjänst. Grundschemats övergripande kompetensmix är ett separat mjukt täckningsmål.
- **Frånvaro för hela dagar** gäller kalenderdygn 00–24, även ett nattpass som går in i dygnet. Använd frånvaro per pass för att vara exakt.
- **Saldo** förs bara mellan godkända periodomplaneringar i Dodex, inte från tidrapportering. Semesterkvoten räknas med passets tid i grundschemat, inte med en schablon per dag.
- **Referensperioder:** extra tid före horisonten räknas bara från godkända omplaneringar i Dodex, inte från tidrapportering. Extern tidrapportering, mertid som uppstått utanför Dodex och kompensationsledighet ingår inte. Arbetstid per kalendervecka och referensperiod hänförs till passets startdatum.
- **Kostnaden** är en uppskattning: OB räknas med rasten mitt i passet som i `ob.js`, och tillägg utöver OB (till exempel obekväm övertid) ingår inte.
- **Flera enheter:** pass i andra enheter är fasta. Samplanering, där en omplanering flyttar pass i flera enheter samtidigt, återstår.
- **Lättversionen** bevisar inte optimalitet och har ingen avvägningskurva.
- **Ingen automatisk export** till lönesystem eller bokning av vikarier. Excel är underlag.

## Lokalt forskningsarkiv och licens

Basma Alharbi, MPP-ITC2019 v2.0.0, Applied Sciences (2026).
Artikel: https://www.mdpi.com/2076-3417/16/23/11877
Dataset: https://doi.org/10.5281/zenodo.24522318
Källa: https://github.com/basmakdd/MPP-ITC2019
Data, tabeller och körloggar omfattas enligt källans LICENSE av CC BY 4.0:
https://creativecommons.org/licenses/by/4.0/legalcode

Arkiverat lokalt i `tests/fall/mpp_reference/` (utanför motorns testfall, som är `tests/fall/*.json`):
- `index.csv`: hela fallindexet, 6 912 rader exklusive rubrik.
- `lambda_table.csv`: samtliga 36 instansers viktdata.
- `base_instances.csv`: kontrollsummor för basfiler.
- `research_samples.json`: fem ursprungliga patchar, oförändrade operationsdata med tillagd proveniens, inklusive A1 S1/S3, A9 S1, B1 S1, B2 S1. A1 S2 för samma instans och seed var inte tillgänglig vid hämtningen.

CSV-filerna kopierades utan avsiktliga innehållsändringar. Dessa data är forskningsreferenser, inte körbara kommunala fall. ITC:s XML-basdata, witness-diffar och fullständiga körloggar ingår inte. Källans LICENSE beviljar uttryckligen datalicens, inte licens för källkod. Därför har ingen extern programkod kopierats; Smart Repair är en egen implementation av allmänna metoder (MPP, insättning/förskjutning, CP-SAT, epsilon-metoden) och kan köras även om källprojektet försvinner. Inga anrop till forskarens GitHub eller Zenodo görs.

## Nästa steg före drift

1. Granskning av användaren och provning på grenen `test` (AGENTS.md). Ingen driftsättning utan granskning.
2. Verifiera lokala regelprofiler mot verksamhetens underlag och utvärdera samplanering mellan enheter.
3. Kommunala benchmarkfamiljer med separat utvecklings- och testseed (sjuk/VAB, kompetensbortfall, behovsökning, samtidiga störningar); jämför heuristik, CP-SAT och hybrid vid samma tidsbudget.
4. Koppla Holly till underlaget när användaren har beslutat hur, och vikariebokning (färdplanen punkt 24).
