# Dodex Smart Repair (experimentell MPP-modul)

## Körning
Python 3.10+ och projektets befintliga OR-Tools. Inga anrop till forskarens
GitHub eller Zenodo, ingen ny extern tjänst. Kör från projektroten:
```sh
pip install -e ".[dev]"
pytest -q tests/test_smart_repair.py
```
Anropa `schemamotor.smart_repair.alternativ(data)` för tre profiler.
Resultat är förslag, aldrig skrivning till planering eller grundschema.

## Modell och avgränsning
- Fast datumlagd bemanningsplats per pass. Absoluta heltalsminuter, exempelvis
  UTC-minuter; lokal tid och sommartid konverteras av anroparen.
- Hårda regler inom modellen: tillgänglighet, frånvarointervall, godkänd
  kandidatlista, max arbetsminuter över horisonten, låsta pass, minst 11 h
  mellan pass, sammanhängande vila inom angivna dygns- och veckovilofönster.
- Anroparen MÅSTE tillhandahålla all faktisk tjänstgöring, även angränsande
  dagar och andra enheter, verifierade kandidatlistor, rätt vilofönster och
  maxgränser. Motorvalideringen kan inte bevisa att dessa indata är kompletta.
  Den ersätter inte befintlig avtalskontroll. Ännu ingen kontroll av rastens
  placering, jour, summerad arbetstid över alla referensperioder, kompensationsvila,
  lokala helgregler, fullständig kompetensmix eller arbetstidsförändringens
  avtalsmässiga villkor. Ännu ingen produktionsintegration.
- Snabb egen insättningsheuristik med möjlighet till en undanträngning används
  som startvärden. CP-SAT optimerar därefter antal vakanta platser, följt av
  viktade förändringar, kostnad eller kontinuitet beroende på profil.
  Vid tidsgräns markeras resultat som FEASIBLE utan optimalitetsbevis.
- Kostnad (öre) och kontinuitetspåverkan (icke-negativt heltal) per kandidat
  måste anges av anroparen. De är inte automatiskt beräknad lön eller OB.
- En separat kontroll granskar varje resultat mot det definierade delproblemet.
  Stabilitet mäts som viktade skillnader från referensperson per pass, inklusive
  vakanser; annan vikt per pass kan ges av verksamheten. Ingen automatisk bokning.

## Lokalt arkiv och licens
Basma Alharbi, MPP-ITC2019 v2.0.0, Applied Sciences (2026).
Artikel: https://www.mdpi.com/2076-3417/16/23/11877
Dataset: https://doi.org/10.5281/zenodo.24522318
Källa: https://github.com/basmakdd/MPP-ITC2019
Data, tabeller och körloggar omfattas enligt källans LICENSE av CC BY 4.0:
https://creativecommons.org/licenses/by/4.0/legalcode

Arkiverat lokalt:
- tests/fall/mpp_reference/index.csv: hela fallindexet, 6 912 rader exklusive rubrik.
- tests/fall/mpp_reference/lambda_table.csv: samtliga 36 instansers viktdata.
- tests/fall/mpp_reference/base_instances.csv: kontrollsummor för basfiler.
- tests/fall/mpp_research_samples.json: fem ursprungliga patchar, oförändrade
  operationsdata med tillagd proveniens, inklusive A1 S1/S3, A9 S1, B1 S1, B2 S1.
  A1 S2 för samma instans och seed var inte tillgänglig vid hämtningen.

CSV-filerna kopierades utan avsiktliga innehållsändringar. Dessa data är
forskningsreferenser, inte körbara kommunala fall. De 6 912 raderna avser
versionsindexet, inte 6 912 lokalt lagrade patchfiler. ITC:s XML-basdata,
witness-diffar och fullständiga körloggar ingår inte. Grundfilerna kräver
separat registrering/åtkomst hos ITC-2019.
Källans LICENSE beviljar uttryckligen datalicens, inte licens för källkod.
Därför har ingen extern programkod kopierats; Smart Repair är en egen
implementation av allmänna metoder (MPP, insättning/förskjutning, CP-SAT).
Den kan köras även om källprojektet försvinner.

## Nästa steg före drift
1. Adapter till datumlagd planering (roadmap 23/24): fullständig arbetstids-,
   frånvaro- och behörighetskontext; separat förhandsgranskning och godkännande.
2. Gemensam regelmotor för faktisk arbetstid, rast, jour, lokala regler och
   kompetensmix; regressioner vid periodgräns, natt, sommartid och flera enheter.
3. Bygg kommunala benchmarkfamiljer med separat utvecklings-/testseed:
   sjuk/VAB, kompetensbortfall, behovsökning, avbokning, dubbelbokning,
   samtidiga störningar. Jämför greedy, egen heuristik, CP-SAT och hybrid vid
   samma budget; mät vakanser, ändrade pass/personer, vila, kostnad och tid.
4. Holly förklarar tre profiler, skillnader, kvarvarande vakanser och
   godkännandebehov. Logga versions-id, underlag och beslut, ingen automatisk
   ändring av aktiverat grundschema eller export till lönesystem.
