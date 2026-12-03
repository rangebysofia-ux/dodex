# DODEX Quality Gate: testförfarande och AI-kontroller

Status: testgren; ingen ändring av schema- eller regelmotor, ingen automatisk driftagent.

## Delar

1. **REVIEW.md** – gemensamma granskningskriterier för Codex och Claude Code.
2. **scripts/quality_gate.py** – deterministiska kontroller vid kodändring.
3. **dodexai/providers.py** – protokoll för utbytbara modelladaptrar.
   Kräver explicit provider+modell och vägrar tyst växling; inga API-anrop.
4. **dodexai/budget.py** – intern, trådsäker budgetsäkring med reservation
   och bokföring per agent. Fiktiva testpriser; verkliga priser måste
   verifieras och konfigureras innan några produktionsanrop.
5. **examples/sabo-24-*.json** – helt syntetiskt SÄBO-test (docs/test-sabo.md).

Denna version innehåller **inte** verkliga OpenAI- eller Anthropic-anrop,
ingen aktiv kostnadsspärr i `/api/assistent` och ingen automatisk agentstyrning.
Det är en testbar grund för kommande integration, inte en färdig produktionslösning.

## Kör tester

    python -m pytest -q tests/test_ai_controls.py tests/test_quality_gate.py tests/test_sabo_scenarios.py
    python scripts/quality_gate.py --base HEAD^
    python -m pytest -q

GitHub Actions kör efter varje push till `test`. CI kontrollerar att
relevanta kodändringar åtföljs av dokumentation och tester och att
`validate.py` inte importerar schemamotorns `build.py`.
Fullständig säkerhet, lagtolkning och GDPR-krav kan inte bevisas av en enda grind.

## Så ska flera AI-agenter senare samverka

- **Förslagsagent:** läser fiktivt/anonymiserat schema och föreslår alternativ.
- **Regelagent:** får läsa resultatet från fristående `validate.py`; får
  aldrig själv godkänna regeländring.
- **Konsekvensagent:** jämför behov, vakanser, kontinuitet, kostnader och
  helgfördelning; redovisar antaganden och målkonflikter.
- **Samordnare:** stoppar vid okänt pris, kostnadstak, regelbrott eller
  otillräcklig behörighet; varje faktisk ändring kräver användargodkännande.

Modellleverantörer kan anslutas genom separata adaptrar. För att byta modell
måste testutfall och prissättning verifieras för den nya kombinationen; inga
automatiska fallback-anrop som oavsiktligt skickar data till annan leverantör.

## Begränsningar och kontrollpunkter

- Inga autentiseringsuppgifter eller produktionsuppgifter i källkod/loggar.
- Enhetsbehörigheter behöver granskas separat innan verkliga AI-anrop kopplas på.
- Tokenbudget utgår från en i förväg uppskattad input; efterhandskostnad kan
  överstiga reservationen. Sannolik kostnadsgräns är därför inte en garanti.
- Driftkostnader utöver tokenpris (verktyg, lagring, modellfunktioner)
  ingår inte i denna första prototyp.
- `REVIEW.md` ligger på `test`. Om ett visst Claude Code-kommando hämtar
  granskningsfilen från standardgrenen `main`, används den inte där förrän
  publicering uttryckligen godkänns.

AI-kontrollmodulen `dodexai` ska finnas i `pyproject.toml` vid paketinstallation.
