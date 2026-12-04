# Dodex Förskola Lab

Fristående webbläsardemo: öppna `index.html` lokalt. Inga externa bibliotek, serveranrop, inloggningar eller riktiga personuppgifter. Befintliga Dodex-filer ändras inte.

## Testscenario

7 avdelningar, 27 fiktiva pedagoger (21 heltid, 6 deltid), 4 veckor, mån–fre 06–18. Heltidsmått 40 h/vecka. Fiktiv närvaroprognos i halvtimmesintervall och inställbar testkvot barn/pedagog. Kvoten är inte en nationell norm. Halvtimmesupplösning, rast 30 min vid pass med mer än 5 timmars nettoarbetstid. Fast hemmaavdelning.

Rullande fredagar: vecka 1 kopierar måndag, vecka 2 tisdag, vecka 3 onsdag, vecka 4 torsdag. De fyra vardagsprofilerna är identiska mellan veckorna när rotation är aktiv. Rotationen kan stängas av.

## Algoritm

Avdelningsvis sökning bland möjliga passprofiler, med deterministisk koordinatoptimering och omstarter. Underskott prioriteras före dubbla öppnings-/stängningsuppdrag, rättvis fördelning viktad efter tjänstgöringsgrad samt överskott. Sökningen är heuristisk, inte ett bevis för optimalitet eller olösbarhet.

Separat validering räknar verklig bemanning efter rast i varje halvtimme, individuella arbetstimmar, passgränser, raster, dubbelpass, hemmaavdelning, rotation, 11 h mellan pass och sammanhängande 36 h inom respektive måndag–söndag. Dygnsvilan kontrolleras även över periodskarven. Detta är modellerade kontrollvärden, inte fullständig ATL/AB- eller kompetensvalidering.

## Första motorprov

- 27 medarbetare, 20 vardagar, 3 360 bemanningsintervall (7 × 20 × 24).
- 3 960 nettoarbetstimmar.
- 0 modellerade hårda avvikelser i standardfallet.
- Kortaste vila mellan pass 12 h, kortaste längsta sammanhängande veckovila inom en kalendervecka 54 h.
- Sex fördelningsvarningar med spridning över fem öppnings- eller stängningstillfällen inom avdelning.
- Ett avsiktligt förkortat pass detekterades av tim- och bemanningskontroller.

Kör motorprov med Node: `node forskola-lab/test.cjs`. Det första standard- och mutationstestet kördes i JS-miljö vid utvecklingen. Browserlayout och filnedladdning är inte end-to-end-testade.

## Begränsningar och nästa steg

Endast det fasta fyraveckorsdemot och öppettiden 06–18 stöds. Personal och närvarodata redigeras i koden, inte via UI i denna version. Ingen individuell ledighet, planeringstid, APT, kompetenstäckning eller korsbemanning. Inga kalenderdatum, helgdagar, dygnsbryt, kollektivavtalsspecifika undantag eller arbetstidsberäkningar utanför demot. Ingen import till produktion. Fördelningen är ett mjukt mål, inte garanterat rättvis. Nästa steg är redigerbar behovsprofil och personaldata, kompetenskrav, regelbibliotek och CP-SAT-integration med separat testsvit.
