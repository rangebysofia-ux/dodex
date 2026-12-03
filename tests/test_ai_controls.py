from decimal import Decimal

import pytest

from dodexai import (
    BudgetExceeded, BudgetLedger, CostRate,
    ModelRequest, ModelResponse, ProviderRegistry,
)


def rate():
    # FIKTIVA testpriser, inte verifierade API-priser.
    return CostRate("test-modell", Decimal("1.0"), Decimal("4.0"))


def test_pris_och_budget_per_agent():
    ledger = BudgetLedger(
        Decimal("0.02"), {"test-modell": rate()},
        {"regelgranskare": Decimal("0.01")},
    )
    cost = ledger.reserve("A1", "regelgranskare", "test-modell", 1000, 1000)
    assert cost == Decimal("0.005")
    with pytest.raises(BudgetExceeded, match="agentens"):
        ledger.reserve("A2", "regelgranskare", "test-modell", 2000, 2000)
    settled, overspent = ledger.settle("A1", 1000, 900)
    assert settled == Decimal("0.0046")
    assert not overspent
    assert ledger.spent_usd == Decimal("0.0046")
    assert ledger.reserved_usd == 0


def test_budget_och_pris_kan_inte_gissas():
    ledger = BudgetLedger(Decimal("0.003"), {"test-modell": rate()})
    with pytest.raises(BudgetExceeded, match="saknar verifierat"):
        ledger.reserve("A1", "agent-1", "annan-modell", 1000, 500)
    with pytest.raises(BudgetExceeded, match="totalgräns"):
        ledger.reserve("A2", "agent-1", "test-modell", 1000, 1000)
    with pytest.raises(ValueError):
        rate().estimate(-1, 0)


def test_dubbletter_avvisas_och_overskridning_syns():
    ledger = BudgetLedger(Decimal("0.005"), {"test-modell": rate()})
    ledger.reserve("A1", "agent-1", "test-modell", 1000, 1000)
    with pytest.raises(ValueError):
        ledger.reserve("A1", "agent-1", "test-modell", 1, 1)
    cost, over = ledger.settle("A1", 1000, 2000)
    assert cost == Decimal("0.009")
    assert over
    with pytest.raises(BudgetExceeded):
        ledger.reserve("A2", "agent-1", "test-modell", 1, 1)


def test_modellbyte_kraver_explicit_val():
    class Dummy:
        def generate(self, model, request):
            return ModelResponse("dummy", model, request.prompt, 12, 4)

    registry = ProviderRegistry()
    registry.register("dummy", Dummy())
    res = registry.generate("dummy", "test-modell", ModelRequest("test", {}))
    assert res.model == "test-modell"
    with pytest.raises(ValueError, match="Okänd AI-leverantör"):
        registry.generate("okänd", "test-modell", ModelRequest("test", {}))
    with pytest.raises(ValueError, match="registrerat"):
        registry.register("dummy", Dummy())


def test_budgetarbetet_loggar_inte_prompter():
    ledger = BudgetLedger(Decimal("1"), {"test-modell": rate()})
    ledger.reserve("kodad-1", "anonym-agent", "test-modell", 100, 100)
    assert not hasattr(ledger, "messages")
    assert not hasattr(ledger, "prompts")
