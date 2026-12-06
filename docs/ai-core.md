# Dodex AI Core – första etappen

Experimentell serveradapter för OpenAI, utan nya paket. Anthropic är fortsatt standard.
Aktivera endast i en testmiljö med syntetiska data:
- DODEX_AI_PROVIDER=openai
- OPENAI_API_KEY (servermiljö, aldrig i Git)
- DODEX_OPENAI_MODEL (en modell som stöder Chat Completions och verktyg)
- DODEX_AI_MAX_OUTPUT_TOKENS (standard 4096)

Ingen automatisk växling mellan leverantörer. Samma befintliga verktygsprotokoll och mänskliga godkännande används. Regelmotor och oberoende granskning ändras inte. OpenAI-anrop har 60 sekunders nätverkstimeout, storleksgräns för underlag och utdata-tokenbegränsning. Detta är inte ett monetärt kostnadstak. Svaret innehåller tokenanvändning och svarstid, men ingen beständig logg eller dashboard ännu. store=false är inte ett löfte om noll datalagring.

Nästa etapp: gemensam kostnadsbokföring med atomiska budgetreservationer, behörighetskontroller och aggregerad driftvy; därefter läsande MCP-verktyg för validering och scenariojämförelse. Ingen MCP-server ingår ännu. Inga verkliga personaluppgifter före dataskyddsbedömning och godkänd leverantör. Lättversionen ändras inte.

Test: pytest -q tests/test_ai_core.py; därefter hela pytest -q och manuell test av verktygsdialog i webbgränssnittet. Kontrollera modellstöd och aktuella priser innan aktivering.
