# Dodex Smart Repair

Matematisk omplanering av ett **godkänt och aktiverat grundschema** på riktiga datum, när någon är frånvarande, ett pass blir vakant eller behovet ändras. Smart Repair föreslår alternativ; ingenting ändras förrän en behörig person godkänner, och grundschemat ändras aldrig.

## I webben

Menyn **Smart Repair** (`#/e/{enhet}/smart-repair`, `schemawebb/statisk/smartrepair.js`).

1. **Välj period** (högst 42 dagar). Grundschemat som gäller visas.
2. **Registrera störningar direkt i schemat.** Schemat visar faktiska arbetstider per medarbetare och dag, vakanta platser och kapacitet mot behov per dag, kväll och natt (helg markerad).
   - Tryck på ett **pass**: frånvaro för passet, frånvaro hela dagen (sjuk, vård av barn, semester, utbildning, tjänstledig, annan), gör passet vakant, lås passet.
   - Tryck på en **medarbetare**: frånvaro under flera dagar, vakant tjänst hela perioden, lås medarbetaren (behåller sina pass, får inga nya).
   - Tryck på en **dag**: ändrat behov (+/− per dygnsdel, valfritt med kompetenskrav), lås alla pass den dagen.
   - **Vikarier att tillgå**: id-kod och dygnsdelar. Inga namn.
   - **Gränser och beräkning**: mertid/övertid per vecka, timkostnad, tid per optimeringssteg och vikterna för den balanserade profilen.
   Förhandsvisningen räknas av servern (`POST …/smart-repair/forhandsvisa`) och sparar inget.
3. **Optimera.** Beräkningen körs i en egen kö i bakgrunden (`POST /api/enheter/{id}/smart-repair`).
4. **Alternativ.** Fyra profiler: *stabilitet*, *ekonomi*, *kontinuitet* och *balanserad*, var och en med vakanser, ändrade pass, merkostnad och andel ordinarie personal och en märkning **Bevisat optimal** eller **Genomförbar**. Schemat kan växlas mellan **Före** och **Efter**; ändrade pass har guldkant och visar vem de kom från, pass som gått till någon annan visas överstrukna.
5. **Avvägning.** En kurva med minsta antal vakanser för varje antal ändrade pass. Varje punkt kan väljas, granskas och godkännas som ett eget alternativ.
6. **Konsekvenser** enligt balansmallens fyra perspektiv: behov (vakanser före/efter, täckningsgrad, saknad kompetens), arbetsmiljö (ändrade pass, berörda, mertid, kortaste vila, extra helgpass), ekonomi (mertid/övertid, vikarietimmar, merkostnad) och kvalitet (andel ordinarie personal, vikariepass).
7. **Kvarvarande vakanser** med de regler som hindrar varje kandidat (dygnsvila, veckovila, arbetstid, överlapp, frånvaro, behörighet), och om det är bevisat att fler inte går att täcka.
8. **Beslut.** Godkänn (samma behörighet som för att godkänna scheman, `SCHEMA_GODKANNARE`) eller förkasta, med kommentar. **Excel**: sammanfattning, före, efter med ändringar markerade, ändringar, vakanser med hinder och kapacitet. **Underlag till Holly**: se nedan.

## Grundschema och faktisk planering hålls isär

- Grundschemat (`korningar`, `aktiveringar`) läses men skrivs aldrig.
- En omplanering sparas i tabellen `omplaneringar` med störningar, inställningar, alla alternativ och beslutet.
- En **godkänd** omplanering är faktisk planering. Nästa omplanering som överlappar använder den som utgångsläge: dess tilldelningar, frånvaro och vikarier gäller fortfarande (`godkanda` i `omplanering.bygg`).
- Har en annan omplanering godkänts efter att en beräkning gjordes avvisas godkännandet (409) och beräkningen måste göras om.

## Behörighet, enhetsavgränsning och revisionslogg

- Alla vägar kräver inloggning. Godkännande kräver samma rätt som att godkänna scheman.
- **Enhetsavgränsning:** en chef kan begränsa ett konto till vissa enheter (`PUT /api/anvandare/{namn}/enheter`, tom lista = alla). Kontot når då bara de enheternas omplaneringar, export, Holly-underlag och logg (403 annars). Chefer når alla. Begränsningen gäller Smart Repair; övriga sidor är oförändrade.
- **Revisionslogg** (`revisionslogg`, bara tillägg): skapad, beräknad, godkänd, förkastad, export och ändrad behörighet, med vem, roll, tid, enhet och detaljer. `GET /api/enheter/{id}/revisionslogg`, knappen Revisionslogg i gränssnittet.

## Modell (schemamotor/smart_repair.py)

Fast datumlagd bemanningsplats per pass (MPP). Absoluta heltalsminuter från horisontens måndag 00:00.

**Hårda villkor, viktas aldrig:** tillgänglighet och frånvaro, verifierad kandidatlista (dygnsdel, kompetens på nya pass, låst medarbetare), låsta pass, minst 11 h mellan två pass, sammanhängande vila i varje dygnsvilofönster (11 h från personens dygnsbryt) och veckovilofönster (36 h, kalendervecka), högsta arbetstid per kalendervecka och för horisonten.

**Mjuka mål, lexikografiskt:** 1) vakanser (behovet är högsta mjuka nivå; en vakans är bättre än ett avtalsbrott), 2) kompetenskrav (minst så många med kompetensen per dag och dygnsdel, som i grundmotorn), 3) profilens mål:

| Profil | Mål i ordning |
|---|---|
| stabilitet | viktade ändringar, kostnad, kontinuitet |
| ekonomi | kostnad, ändringar, kontinuitet |
| kontinuitet | kontinuitetspoäng, ändringar, kostnad |
| balanserad | viktad summa av normerade ändringar, kostnad och kontinuitet (vikter 0–5), sedan ändringar, kostnad |

**Bevisad optimalitet och genomförbarhet:** varje steg körs med tidsgräns. Status `OPTIMAL` (märkt *Bevisat optimal*) bara om alla steg är bevisat optimala. Stoppar ett steg på tidsgräns sparas den bästa lösningen som `FEASIBLE` (*Genomförbar*), med lösarens undre gräns per steg, och lägre prioriterade steg körs inte. Ett obevisat värde låses aldrig in.

**Avvägning** (`avvagning`): epsilon-metoden. Först minsta möjliga ändringar (frånvarandes pass ändras alltid), sedan för varje budget minsta antal vakanser och därefter minsta ändring, tills lägsta möjliga vakanser nås. Punkterna är icke-dominerade när båda stegen är bevisade.

**Kostnad (öre):** vikariepass kostar timkostnad × vikariefaktor (1,15). Egen personal kostar bara arbetad tid utöver planerad tid i horisonten: deltid mertidsfaktor 1,0, heltid övertidsfaktor 1,8. Timkostnad från enheten (`timkostnad_kr`), annars schablon 300 kr. Ingen OB. En uppskattning, inte lön.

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

## Holly

`GET /api/smart-repair/{id}/holly` ger ett strukturerat underlag (version 1): period, läget före, varje alternativ med status, optimalitet, konsekvenser, ändrade pass och kvarvarande vakanser med hinder, valt alternativ och beslut. Bara id-koder och tider. Underlaget är till för att en förklarande assistent ska kunna beskriva alternativen för en chef; det innehåller inga instruktioner och kan inte ändra något. Ingen språkmodell anropas härifrån ännu; i gränssnittet hämtas underlaget som JSON. Kopplingen till Holly görs när användaren har beslutat hur.

## Tester

- `tests/test_smart_repair.py`: ursprungliga regressionsfall (frånvaro, kedjebyte, låst pass, kväll–morgon, kapacitet, forskningsarkivet).
- `tests/test_smart_repair_regler.py`: dygnsvila, veckovila, arbetstidsmått per vecka och period, mertid och kostnad, kompetenskrav, nattpass över midnatt, periodgräns med kontextpass, låsta pass, samtidiga störningar, resursplatser, avvägningskurva, bevisad mot genomförbar.
- `tests/test_smart_repair_webb.py`: adaptern på ett lagt och granskat grundschema (hela veckor, låst kontext, frånvaro per pass, samtidiga störningar med låst medarbetare, låst dag, kompetens och vikarie, fristående regelkontroll), hela API-flödet med godkännande, Excel, Holly-underlag, faktisk planering som utgångsläge och föråldrad beräkning, svenska felmeddelanden, behörighet och enhetsavgränsning.

## Kvarvarande begränsningar

- **Rast** placeras inte om: passen behåller grundschemats rast. Nya platser får 30 min rast över 5 h. Rastregeln kontrolleras av `validate.py`.
- **Kompetensmix:** kompetenskraven per dag och dygnsdel följs som mjukt mål, men nya platser från ett ökat behov där det redan fanns överkapacitet skapas inte, och då gäller inte heller ett angivet kompetenskrav på ändringen.
- **Sommartid och tidszoner** hanteras inte; tider är lokala.
- **Arbetstid över längre referensperioder** (genomsnittlig veckoarbetstid, 200 h övertid per år, kompensationsvila) räknas inte; bara vecka och horisont.
- **Lokala regler** (varannan helg, block, kvällar i rad, fredagskväll) är inte villkor i omplaneringen. Extra helgpass syns som konsekvens.
- **Kostnad** är en uppskattning utan OB och utan individuella löner. Byte mellan egna pass räknas inte som kostnad.
- **Frånvaro för hela dagar** gäller kalenderdygn 00–24, även ett nattpass som går in i dygnet. Använd frånvaro per pass för att vara exakt.
- **Flera enheter:** pass i andra enheter syns inte. Samplanering och personal som delas mellan enheter återstår.
- **Lättversionen** har ingen Smart Repair: den kräver lösaren på servern och känsliga frånvarouppgifter hör hemma i webbtjänsten med inloggning.
- **Behörighetsadministration** för enhetsavgränsning finns som API; ett gränssnitt på sidan Konton återstår.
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
2. Rastplacering, lokala regler och längre referensperioder i omplaneringen; samplanering mellan enheter.
3. Kommunala benchmarkfamiljer med separat utvecklings- och testseed (sjuk/VAB, kompetensbortfall, behovsökning, samtidiga störningar); jämför heuristik, CP-SAT och hybrid vid samma tidsbudget.
4. Koppla Holly till underlaget när användaren har beslutat hur, och vikariebokning (färdplanen punkt 24).
