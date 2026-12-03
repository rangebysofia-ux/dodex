# DODEX – gemensam kvalitetsgranskning

Används som checklista för AI-kodgranskning i Claude Code och Codex samt som
underlag till deterministiska tester. Läs alltid `AGENTS.md` och
`docs/regelhierarki.md` först. Filen får inte åsidosätta de dokumenten.

## Stoppa inför publicering (kritiska avvikelser)

1. **Regelbrott:** kontrollera att lag och avtal inte försvagas. Särskilt
   dygnsvila 11 timmar, veckovila 36 timmar, rast efter högst 5 timmar
   samt uttryckliga godkännanden för tillåtna undantag.
2. **Oberoende kontroll:** `schemamotor/validate.py` får aldrig importera
   `schemamotor/build.py` eller dela samma logik för regelgranskning.
3. **Vakanser före avtalsbrott:** behov är högsta mjuka prioritet, inte ett
   skäl att bryta hårda regler. Underkapacitet ska bli synliga vakanser.
4. **Rätt nivå för regler:** skilj lag, kollektivavtal, kontrakt, lokal regel
   och önskemål. Framhäv beslut som kräver samverkan eller lokal förankring.
   Påstå aldrig att lokala principer är nationella avtalsregler.
5. **Granskning efter ändring:** när regler ändras krävs relevanta tester i
   Python, fristående granskning och, i tillämpliga fall, lättversionen i JS.
   Lägg även till test över periodgräns/cyklisk gräns.
6. **Behörighet och integritet:** nya API:er måste kontrollera enhetsbehörighet,
   undvika känsliga personuppgifter i loggar och få aktiva godkännanden
   innan schema, avtal, Heroma eller databaser ändras.
7. **Kostnader:** OB, personalkostnad, API-priser och modellval ska ange
   källa/version, skilja verifierat belopp från uppskattning och inte
   presentera osäker prissättning som exakt kostnad.
8. **Leverantörsoberoende:** schemamotor, regelgranskning och datamodell
   får inte bli beroende av OpenAI, Anthropic, MCP eller agentprompter.
9. **Säkerhet:** inga API-nycklar, inloggningsuppgifter, produktionsdata
   eller utdata från personuppgiftsbehandlingen får föras in i tester.

## Kontrollera även

- Rättvis fördelning av kvällar, helger och extraturer mot verksamhetsbeslut.
- Hemavdelning/utlåning och kompetenskrav; verksamhetens målkonflikter.
- Budget och resursbalans; skillnad på under- och överkapacitet.
- Prestanda: sexveckorscykel, regression i OR-Tools och lättmotorn.
- Versionshantering av modellval. Undvik implicit leverantörsbyte i drift.
- Felfall, överhängande API-budget, saknad prisuppgift och timeout.
- Testade och dokumenterade återställningsvägar.

## Presentera granskningen som beslutspunkter

Redovisa varje fynd med `kritisk`, `viktig` eller `förslag`,
berörd fil, konkret fel, konsekvens för bemanningen samt testbevis.
Avsluta med `Godkänn inte`, `Kan testas vidare` eller
`Kan föreslås för publicering`. AI-granskning är inte ett formellt
juridiskt utlåtande och ersätter inte testsvit, säkerhetsgranskning,
samverkan eller uttryckligt publiceringsbeslut.

## Branchdisciplin

Alla ändringar går först till `test`. `main` och drift får inte
ändras utan användarens uttryckliga beslut. Observera att Claude Codes
funktioner som läser granskningsinstruktioner från standardgrenen inte
nödvändigtvis läser denna fil förrän den publicerats till `main`.
