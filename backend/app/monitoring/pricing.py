"""Явная конфигурация цен моделей и расчёт оценочной стоимости."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from ..ai.base import ModelUsage

CostSource = Literal["configured", "unavailable"]
CostUnavailableReason = Literal[
    "usage_unavailable",
    "usage_incomplete",
    "price_unavailable",
]


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: float
    output_per_million: float
    currency: str


@dataclass(frozen=True)
class CostEstimate:
    estimated_cost: float | None
    currency: str | None
    pricing_source: CostSource
    reason: CostUnavailableReason | None = None


def parse_model_pricing(raw: str) -> dict[str, ModelPrice]:
    try:
        parsed: Any = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("MODEL_PRICING_JSON должен быть корректным JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError("MODEL_PRICING_JSON должен быть JSON-объектом")
    result: dict[str, ModelPrice] = {}
    for key, value in parsed.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("MODEL_PRICING_JSON: ключ модели должен быть непустой строкой")
        if not isinstance(value, dict):
            raise ValueError("MODEL_PRICING_JSON: цена модели должна быть объектом")
        amounts: list[float] = []
        for field in ("input_per_million", "output_per_million"):
            amount = value.get(field)
            if (
                isinstance(amount, bool)
                or not isinstance(amount, (int, float))
                or not math.isfinite(float(amount))
                or float(amount) < 0
            ):
                raise ValueError(
                    f"MODEL_PRICING_JSON: {key}.{field} должно быть неотрицательным числом"
                )
            amounts.append(float(amount))
        currency = value.get("currency")
        if not isinstance(currency, str) or not currency.strip():
            raise ValueError(
                f"MODEL_PRICING_JSON: {key}.currency должна быть непустой строкой"
            )
        result[key.strip()] = ModelPrice(
            input_per_million=amounts[0],
            output_per_million=amounts[1],
            currency=currency.strip(),
        )
    return result


class ModelPricing:
    def __init__(self, prices: dict[str, ModelPrice] | None = None) -> None:
        self._prices = prices or {}

    @classmethod
    def from_json(cls, raw: str) -> "ModelPricing":
        return cls(parse_model_pricing(raw))

    def price_for(self, provider: str, model: str) -> ModelPrice | None:
        # Стоимость привязана к конкретной паре провайдер/модель.
        return self._prices.get(f"{provider}/{model}")

    def estimate(
        self,
        *,
        provider: str,
        model: str,
        usage: ModelUsage | None,
    ) -> CostEstimate:
        if usage is None or (usage.input_tokens is None and usage.output_tokens is None):
            return CostEstimate(
                estimated_cost=None,
                currency=None,
                pricing_source="unavailable",
                reason="usage_unavailable",
            )
        if usage.input_tokens is None or usage.output_tokens is None:
            return CostEstimate(
                estimated_cost=None,
                currency=None,
                pricing_source="unavailable",
                reason="usage_incomplete",
            )
        price = self.price_for(provider, model)
        if price is None:
            return CostEstimate(
                estimated_cost=None,
                currency=None,
                pricing_source="unavailable",
                reason="price_unavailable",
            )
        cost = (
            Decimal(usage.input_tokens) * Decimal(str(price.input_per_million))
            + Decimal(usage.output_tokens) * Decimal(str(price.output_per_million))
        ) / Decimal(1_000_000)
        return CostEstimate(
            estimated_cost=float(cost),
            currency=price.currency,
            pricing_source="configured",
            reason=None,
        )
