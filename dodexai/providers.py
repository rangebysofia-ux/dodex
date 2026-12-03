"""AI-modelladapter med explicit leverantörsval. Inga nätverksanrop här."""
from dataclasses import dataclass
from typing import Protocol, Any


@dataclass(frozen=True)
class ModelRequest:
    prompt: str
    context: dict[str, Any]
    max_output_tokens: int = 1024


@dataclass(frozen=True)
class ModelResponse:
    provider: str
    model: str
    content: str
    input_tokens: int
    output_tokens: int


class ModelProvider(Protocol):
    def generate(self, model: str, request: ModelRequest) -> ModelResponse:
        """Implementeras av godkänd adapter. Får inte skriva till schemamotorn."""
        ...


class ProviderRegistry:
    def __init__(self):
        self._providers: dict[str, ModelProvider] = {}

    def register(self, name: str, adapter: ModelProvider) -> None:
        if not name or name in self._providers:
            raise ValueError("Leverantörsnamn saknas eller är redan registrerat")
        self._providers[name] = adapter

    def get(self, name: str) -> ModelProvider:
        if name not in self._providers:
            raise ValueError("Okänd AI-leverantör: " + name)
        return self._providers[name]

    def generate(self, provider: str, model: str, request: ModelRequest) -> ModelResponse:
        if not provider or not model:
            raise ValueError("Explicit leverantör och modell krävs")
        if request.max_output_tokens < 1:
            raise ValueError("max_output_tokens måste vara positivt")
        result = self.get(provider).generate(model, request)
        if result.provider != provider or result.model != model:
            raise ValueError("Adapter svarade från fel modell eller leverantör")
        return result
