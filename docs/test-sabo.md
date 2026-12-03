# Verksamhetsnära SÄBO-test (helt syntetiskt)

Detta är **ett konstruerat exempel**, inte uppgifter från Partille kommun
eller faktiska scheman. Det efterliknar verksamhetens frågor och begrepp.

## Testmiljö

- 24 fiktiva lägenheter/platser, avdelning A och B med 12 i varje.
- Cykliskt sexveckorsschema, dag/kväll 37 timmar i grundprofil.
- Tio personer på dag/kväll med olika sysselsättningsgrader (6 heltider,
  2 på 80 %, 2 på 75 %) och två nattpersoner.
- Enhetens behov basfall: vardag 3 dag, 3 kväll, 1 natt; helg 2 dag,
  2 kväll, 1 natt. På avdelningsnivå fördelas behoven A/B.
- Helgbrist: samma personal men helg 3 dag/3 kväll och fredag 4 kväll.
  Varannan helg och viloregler ska inte automatiskt sänkas för att lösa brist.
- Id-koder A1...A6, B1...B2, C1...C2, N1...N2.
  Ingen information om riktiga anställda eller brukare.

## Frågor som ska besvaras vid test

1. **Föreslå:** Var uppstår brist eller överkapacitet för dag, kväll, natt?
2. **Granska:** Bryter något av de framräknade schemana mot dygnsvila
   (11 h), veckovila (36 h), rast eller beslutade helgregler?
3. **Jämför:** Hur påverkas hemavdelning/utlåning, kvällsfördelning,
   helgpass, kontinuitet och förväntade vakanser?
4. **Målkonflikt:** Vilka alternativ ger högre helgtäckning utan att
   antalet arbetade timmar eller hårda regler ändras? Redovisa uttryckligt
   behov av frivilliga extrahelger, fler personer eller behovsförändring.
5. **Ekonomi:** Använd bara verifierad timkostnad eller tydligt märk
   scenariokostnader som hypotetiska. Särskilj OB, PO och grundlön.

## Steg för manuell körning

    python -m schemamotor.balans examples/sabo-24-bas-6v.json --json
    python -m schemamotor.balans examples/sabo-24-helgbrist-6v.json --json

    python -m schemamotor.build examples/sabo-24-bas-6v.json --ut /tmp/sabo-bas.json
    python -m schemamotor.validate examples/sabo-24-bas-6v.json /tmp/sabo-bas.json --json

Upprepa med helgbristfilen. Resultaten måste testas; anta inte i förväg
att lösaren hittar optimal bemanning eller exakt antal vakanser.
Separat validering avgör om varje färdigt schema följer reglerna.

## Avgränsningar

- Inte ett bemanningsbeslut för något faktiskt boende.
- Inte ett fullständigt test av OB, anställningsavtal eller pensionskostnad.
- Ej enhetsövergripande resursdelning i Heroma.
- Underlaget kan senare bytas ut mot anonymiserade verkliga data efter
  nödvändig intern bedömning och samtycke/behörig hantering.
