# Färdplan

Ge kodagenten en uppgift i taget. Varje uppgift är klar när acceptanskriterierna är uppfyllda och `pytest -q` passerar.

## Fas 1 – Stabil kärna

- [x] **1. Gör motorn till ett Python-paket.** Flytta `motor/` till paketet `schemamotor` med moduler i stället för `sys.path`-tricket. Behåll kommandona som `python -m schemamotor.build …`.
  *Klart när:* alla tester passerar och kommandona i README fungerar med de nya namnen. `validate` importerar fortfarande ingenting från `build`.
- [x] **2. Datamodell med validering.** Beskriv indata och schema med Pydantic enligt `docs/indata-schema.md`. Felaktig indata ger begripliga felmeddelanden på svenska.
  *Klart när:* ett test visar tre typiska fel (okänd dag, saknad grad, periodlängd som inte ger heltal) med tydliga meddelanden.
- [x] **3. Bemanningsbalans.** Modul som före genereringen räknar pass, timmar, helger, nätter, morgon- och kvällskapacitet och fredagskvällar mot behovet, och föreslår åtgärder.
  *Klart när:* balansen förutsäger de vakanser som genereringen ger för `tests/fall/` och för en grupp där fredagsregeln ger vakans.
- [x] **4. Eget dygnsbryt i regelprofilen.** Förslag från passen för dag och kväll, eget för nattpersonal, fast värde när verksamheten har bestämt sig.

## Fas 2 – Tjänst och gränssnitt

- [x] **5. API.** FastAPI med endpoints för att skapa schemajobb (lösningen tar tid, så kör den i bakgrunden), hämta status och resultat, granska, förklara och jämföra scenarier.
  *Klart när:* ett integrationstest skapar ett jobb, väntar på resultatet och granskar det.
- [x] **6. Webbgränssnitt för indata.** Personal, behov per dygnsdel och tidpunkt, regler med nivå och hård/mjuk.
- [x] **7. Visning av schema.** Vecka för vecka, vakanser markerade, KPI:er, granskningens brott och varningar, förklaring när schemat är olösbart.
- [x] **8. Export.** Excel och PDF.

## Fas 3 – Önskemål och AI

- [x] **9. Strukturerade önskemål.** Formulär: dagar, veckor (alla, jämna, udda, arbetshelger), passtyp, tider, krav eller önskemål med vikt. Kontroll som varnar för regler som inte påverkar något (tar bort noll passalternativ).
  *Kvar:* veckovalet "arbetshelger" (önskemål som bara gäller de helger personen arbetar) kräver en ändring i motorn och finns inte än.
- [x] **10. AI-tolkning av fritext.** *Byggt som schemaassistent (docs/assistent.md): frågor om schemat och förslag på ändringar som godkänns. Testfallen för "sina helger" och "varannan fredag" återstår.*
  Ursprunglig beskrivning: En språkmodell fyller i formuläret från fritext. Tolkningen visas i klartext och måste godkännas innan den används. AI:n får aldrig skriva kod som körs i lösaren.
  *Klart när:* testfall med "sina helger", "vill" mot "måste" och "varannan fredag" ger rätt formulär eller en följdfråga.

## Fas 4 – Prioriteringsstöd och lärande

- [x] **11. Åtgärdsförslag.** *Byggt som konsekvensanalys utifrån budget (docs/analys.md). Ändringar av behov och helgfrekvens per person kan läggas till som fler förslag.*
  Ursprunglig beskrivning: När det blir vakanser: kör automatiskt en uppsättning tänkbara ändringar (helgfrekvens, sysselsättningsgrad, behov, passmallar) och rangordna dem efter effekt.
- [ ] **12. Växelkurs.** Visa vad varje mjuk regel kostar i vakanstimmar.
- [ ] **13. Lärande av val.** Spara vilka utkast användaren väljer och vilka tolkningar som rättas, och använd det för att föreslå vikter och tolkningar.

## Fas 5 – Aktiviteter

- [x] **14. Aktiviteter under arbetstid.** APT, utbildning, möte, studier, dokumentation, handledning med dag, tid, antal deltagare och minsta bemanning på golvet (antal, andel eller gånger per person). Deltagarna arbetar hela aktivitetstiden och fördelas rättvist; tiden påverkar passlängd, vila, OB och bemanning. Motor, granskning, förklaring, lättversion, gränssnitt, export och assistent (docs/indata-schema.md, beslut 15 i docs/regelhierarki.md).
- [x] **15. Bemanningsbalans som i Excel-mallen.** Budget, bemanningsbehov, personal och övrig arbetstid med resultat per vecka och period, import av mallen (namn blir id-koder) och blad i Excel-exporten (docs/bemanningsbalans.md).

## Fas 6 – En DODEX (webb och telefon ihop)

- [x] **16. Samma filformat.** En enhet med alla inställningar och färdiga scheman sparas som fil i webben eller telefonen och öppnas i den andra. Indata förs över orörd; scheman granskas om av den som öppnar filen (docs/enhetsfil.md).
- [x] **16b. Klistra in personal och behov.** Från Excel eller text till startguiden, med förhandsvisning; namn blir id-koder och sparas aldrig (docs/inklistring.md).
- [ ] **17. Gemensamt gränssnitt.** En sida i taget flyttas till delade filer som både webben och lättversionen använder, med schemavyn först. Inga inställningar får försvinna på vägen.
- [ ] **18. Två motorer i samma program.** Fullständiga motorn när servern finns, lättmotorn annars, märkt som snabbförslag.

## Fas 7 – Balans (beslut 26–28 i regelhierarki.md)

- [x] **19. Balansmall.** *Byggd: översikten och Jämför, i webben och telefonen (docs/balansmall.md). Ett fjärde, balanserat alternativ återstår.* Ett balanskort för varje schemaalternativ med de fyra perspektiven: behov (vakanser, täckning), arbetsmiljö (vila, block, kvällar i rad, helger, nattvila), budget (timmar mot budget, OB, resurstid) och kvalitet (jämn bemanning, aktiviteter, rättvisa). Det ska framgå vilket schema som gör vad. Eventuellt ett fjärde alternativ, *balanserat*.
- [ ] **20. Resurspass jämnt fördelade.** Uppföljning per veckodag och mellan dag och kväll, med varning när resurstiden samlas på samma dagar eller på en dygnsdel. Mjukt mål i motorn om det behövs utöver jämn bemanning (beslut 13).
- [ ] **21. Ledigheter i resurstiden.** Visa per dag var det finns resurs, så att ledigheter (semester, kompledighet, utbildning) kan planeras där utan vikarie, och följ upp planerat mot utfall.

## Fas 7b – Arbetsgrupper

- [x] **27. Team med eget behov och gemensam personal.** Hemteam, lån mellan team, teamfilter och teamkort, inklistring av team (docs/team.md).
- [x] **28. Organisationsstruktur.** Enheter under Äldreomsorg (SÄBO, Hemtjänst), LSS, Förskola och egna grupper (docs/organisation.md).

## Fas 8 – Från grundschema till drift

Grundschemat (det som läggs, jämförs och justeras) och den löpande planeringen hålls isär. När ett schema är godkänt och aktiverat blir det underlaget för planeringen, där frånvaro och vikarier hanteras per datum.

- [x] **22. Godkänt och aktiverat schema.** *Byggt med konton och roller (chef, schemaläggare) i webbtjänsten (docs/godkant-schema.md).* Ett valt schema godkänns och aktiveras från ett datum. Det får en egen färg och låses: ändringar görs sedan som avvikelser i planeringen, inte i grundschemat. Ett nytt grundschema kan tas fram och aktiveras senare utan att det gamla försvinner.
- [ ] **23. Planeringsdelen.** Det aktiverade schemat rullas ut på riktiga datum (kalender). Där registreras frånvaro per pass (sjuk, semester, vård av barn, utbildning, annan ledighet), och då blir passet vakant. Resurspass och resurstid visas, så att frånvaro kan täckas inom gruppen först (kopplas till punkt 21).
- [ ] **24. Boka vikarier.** Vakanta pass i planeringen kan bokas med vikarie ur en vikarielista (id-koder, tillgänglighet), och reglerna för vila gäller också vikarien. Bokade, obokade och övertid syns per dag.
- [ ] **25. Faktiska löner och kostnader.** Lön per person (månadslön eller timlön) i stället för en schablon, plus OB, övertid och vikariekostnad. Kostnaden räknas för grundschemat och för planeringen.
- [ ] **26. Uppföljning.** Planerat mot utfall per vecka och månad: frånvaro, vikariebehov, övertid, resurstid som användes och kostnad mot budget. Underlag för balansmallen och för Power BI-export.

Att tänka på: lön och frånvaro (särskilt sjukfrånvaro) är känsliga personuppgifter. De hör hemma i webbtjänsten med inloggning, inte i lättversionen, och kräver att kommunen godkänner var data lagras (personuppgiftsbiträdesavtal). Lönesystemet (till exempel Heroma, Personec eller Visma) är fortfarande grunden för lönen; DODEX planerar och följer upp och kan exportera, men ersätter inte lönesystemet.

## Senare

Samplanering mellan enheter (kompetenskrav finns sedan 2026-11-09, `docs/kompetens.md`). *Omplanering med minimal avvikelse från grundschemat finns som Smart Repair (`docs/smart-repair.md`, under granskning i PR #10): frånvaro, vakanser och ändrat behov per datum, fyra profiler och en avvägningskurva, godkännande som faktisk planering, sommartid, rastplacering, lediga helger och dagregler, år och beräkningsperiod, pass i andra enheter, OB och timkostnad per person, och i lättversionen. Standardläget är periodomplanering inför varje period av det rullande grundschemat (beslut 42): ingen mertid eller övertid, saldo högst ±11 h till nästa period, semester och utbildning som arbetstid. Den täcker delar av punkt 23 och 24; vikariebokning, samplanering och uppföljning återstår.* *Kostnader i kronor finns som en uppskattning med `timkostnad_kr` och OB enligt AB 25 § 21 (docs/ob.md); timkostnad per person finns för Smart Repair; lokala OB-nivåer återstår. Handjustering av scheman finns (Redigera schemat), men utan att lösaren föreslår hur ett regelbrott ska lösas.*

- [x] Tvåstegsjämförelse av grundschema med granskade kvällsbyten ([pilot](docs/tvasteg.md)).
