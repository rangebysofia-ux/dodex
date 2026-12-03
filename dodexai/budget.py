"""Budgetspärr för AI-anrop med konfigurerade, verifierade tokenpriser.

Ingen leverantör debiteras av denna kod. Förhandskontroll är en uppskattning,
inte en garanti eftersom verklig tokenanvändning kan överstiga reservationen.
Ingen prompt, persondata eller API-nyckel lagras.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from threading import RLock


class BudgetExceeded(ValueError):
    """Ett anrop skulle överskrida budgeten eller saknar giltigt pris."""


@dataclass(frozen=True)
class CostRate:
    model: str
    input_usd_per_million: Decimal
    output_usd_per_million: Decimal

    def __post_init__(self):
        if not self.model or self.input_usd_per_million < 0 or self.output_usd_per_million < 0:
            raise ValueError("Ange en giltig modell och icke-negativa tokenpriser")

    def estimate(self, input_tokens: int, output_tokens: int) -> Decimal:
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("Tokenantal får inte vara negativt")
        million = Decimal(1_000_000)
        return ((Decimal(input_tokens) * self.input_usd_per_million)
                + (Decimal(output_tokens) * self.output_usd_per_million)) / million


class BudgetLedger:
    def __init__(
        self,
        limit_usd: Decimal,
        prices: dict[str, CostRate],
        agent_limits: dict[str, Decimal] | None = None,
    ):
        if limit_usd < 0 or any(v < 0 for v in (agent_limits or {}).values()):
            raise ValueError("Budgetgränser får inte vara negativa")
        self.limit_usd = limit_usd
        self.prices = dict(prices)
        self.agent_limits = dict(agent_limits or {})
        self._spent = Decimal(0)
        self._agents: dict[str, Decimal] = {}
        self._reserved: dict[str, tuple[str, str, Decimal]] = {}
        self._done: set[str] = set()
        self._lock = RLock()

    @property
    def spent_usd(self) -> Decimal:
        with self._lock:
            return self._spent

    @property
    def reserved_usd(self) -> Decimal:
        with self._lock:
            return sum((v[2] for v in self._reserved.values()), Decimal(0))

    def reserve(
        self, call_id: str, agent: str, model: str,
        input_tokens_estimate: int, max_output_tokens: int,
    ) -> Decimal:
        if not call_id or not agent:
            raise ValueError("Anrop och agent måste identifieras med id-koder")
        with self._lock:
            if call_id in self._done or call_id in self._reserved:
                raise ValueError("Anrops-id har redan använts")
            rate = self.prices.get(model)
            if rate is None or rate.model != model:
                raise BudgetExceeded("Modellen saknar verifierat tokenpris")
            estimate = rate.estimate(input_tokens_estimate, max_output_tokens)
            reserved_total = self.reserved_usd
            if self._spent + reserved_total + estimate > self.limit_usd:
                raise BudgetExceeded("AI-budgetens totalgräns skulle överskridas")
            agent_reserved = sum(
                (r[2] for r in self._reserved.values() if r[0] == agent),
                Decimal(0),
            )
            if (agent in self.agent_limits
                    and self._agents.get(agent, Decimal(0)) + agent_reserved + estimate
                    > self.agent_limits[agent]):
                raise BudgetExceeded("AI-agentens budgetgräns skulle överskridas")
            self._reserved[call_id] = (agent, model, estimate)
            return estimate

    def settle(
        self, call_id: str, input_tokens: int, output_tokens: int,
    ) -> tuple[Decimal, bool]:
        """Bokför verklig användning; bool anger om någon gräns har passerats."""
        with self._lock:
            if call_id not in self._reserved:
                raise ValueError("Saknad reservation för anropet")
            agent, model, _ = self._reserved.pop(call_id)
            cost = self.prices[model].estimate(input_tokens, output_tokens)
            self._spent += cost
            self._agents[agent] = self._agents.get(agent, Decimal(0)) + cost
            self._done.add(call_id)
            overspent = (self._spent > self.limit_usd
                         or (agent in self.agent_limits
                             and self._agents[agent] > self.agent_limits[agent]))
            return cost, overspent

    def cancel(self, call_id: str) -> None:
        with self._lock:
            if call_id not in self._reserved:
                raise ValueError("Reservationen saknas")
            self._reserved.pop(call_id)
            self._done.add(call_id)
