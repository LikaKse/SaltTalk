"""Prometheus-метрики SaltTalk с ограниченной кардинальностью меток."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

MODEL_DURATION_BUCKETS = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
)
HTTP_DURATION_BUCKETS = (
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
)


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()

        self.model_requests_total = Counter(
            "salttalk_model_requests_total",
            "Model provider calls by provider, model and status.",
            ["provider", "model", "is_mock", "status", "test_event"],
            registry=self.registry,
        )
        self.model_request_duration_seconds = Histogram(
            "salttalk_model_request_duration_seconds",
            "Model provider call duration in seconds.",
            ["provider", "model", "is_mock", "status", "test_event"],
            buckets=MODEL_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.model_tokens_total = Counter(
            "salttalk_model_tokens_total",
            "Provider-reported model tokens.",
            ["direction", "provider", "model", "is_mock", "source", "test_event"],
            registry=self.registry,
        )
        self.model_usage_unavailable_total = Counter(
            "salttalk_model_usage_unavailable_total",
            "Model calls without complete provider usage.",
            ["provider", "model", "is_mock", "reason", "test_event"],
            registry=self.registry,
        )
        self.model_estimated_cost_total = Counter(
            "salttalk_model_estimated_cost_total",
            "Estimated model cost computed only from configured prices.",
            ["provider", "model", "is_mock", "currency", "price_source", "test_event"],
            registry=self.registry,
        )
        self.model_cost_unavailable_total = Counter(
            "salttalk_model_cost_unavailable_total",
            "Model calls where usage or price was unavailable.",
            ["provider", "model", "is_mock", "reason", "test_event"],
            registry=self.registry,
        )
        self.agent_requests_total = Counter(
            "salttalk_agent_requests_total",
            "Agent/AI requests by operation and outcome.",
            ["operation", "provider", "model", "is_mock", "status", "test_event"],
            registry=self.registry,
        )
        self.agent_request_duration_seconds = Histogram(
            "salttalk_agent_request_duration_seconds",
            "Total agent/AI request processing duration in seconds.",
            ["operation", "provider", "model", "is_mock", "status", "test_event"],
            buckets=MODEL_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "salttalk_http_request_duration_seconds",
            "HTTP request duration in seconds.",
            ["method", "route", "status"],
            buckets=HTTP_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.tool_calls_total = Counter(
            "salttalk_tool_calls_total",
            "Tool calls by bounded tool name and status.",
            ["tool", "status", "test_event"],
            registry=self.registry,
        )
        self.tool_errors_total = Counter(
            "salttalk_tool_errors_total",
            "Tool errors by bounded tool name and error code.",
            ["tool", "error_code", "test_event"],
            registry=self.registry,
        )
        self.tool_duration_seconds = Histogram(
            "salttalk_tool_duration_seconds",
            "Tool execution duration in seconds.",
            ["tool", "status", "test_event"],
            buckets=MODEL_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.errors_total = Counter(
            "salttalk_errors_total",
            "Errors by stage, safe error type and operation.",
            ["stage", "error_type", "operation", "test_event"],
            registry=self.registry,
        )
        self.model_retry_attempts_total = Counter(
            "salttalk_model_retry_attempts_total",
            "Retry attempts for model provider calls.",
            ["provider", "model", "is_mock", "stage", "test_event"],
            registry=self.registry,
        )
        self.model_retry_outcomes_total = Counter(
            "salttalk_model_retry_outcomes_total",
            "Outcome of requests that performed a model retry.",
            ["provider", "model", "is_mock", "outcome", "test_event"],
            registry=self.registry,
        )
        self.synthetic_events_total = Counter(
            "salttalk_synthetic_events_total",
            "Explicitly marked controlled test events.",
            ["kind"],
            registry=self.registry,
        )
        # Day 34: кэш, лимиты, надёжность провайдера и очередь AI-вызовов.
        self.cache_hits_total = Counter(
            "salttalk_cache_hits_total",
            "AI response cache hits by cache kind.",
            ["cache"],
            registry=self.registry,
        )
        self.cache_misses_total = Counter(
            "salttalk_cache_misses_total",
            "AI response cache misses by cache kind.",
            ["cache"],
            registry=self.registry,
        )
        self.cache_hit_ratio = Gauge(
            "salttalk_cache_hit_ratio",
            "Share of cache hits among cache lookups.",
            registry=self.registry,
        )
        self.rate_limit_rejections_total = Counter(
            "salttalk_rate_limit_rejections_total",
            "Requests rejected by user request rate limit.",
            registry=self.registry,
        )
        self.budget_limit_rejections_total = Counter(
            "salttalk_budget_limit_rejections_total",
            "Requests rejected by daily service budget.",
            registry=self.registry,
        )
        self.provider_timeout_total = Counter(
            "salttalk_provider_timeout_total",
            "AI provider calls that timed out.",
            ["provider", "model", "is_mock"],
            registry=self.registry,
        )
        self.provider_errors_total = Counter(
            "salttalk_provider_errors_total",
            "AI provider call errors by safe error type.",
            ["provider", "model", "is_mock", "error_type"],
            registry=self.registry,
        )
        self.ai_active_calls = Gauge(
            "salttalk_ai_active_calls",
            "Currently active AI requests holding a concurrency slot.",
            registry=self.registry,
        )
        self.ai_queue_depth = Gauge(
            "salttalk_ai_queue_depth",
            "AI requests currently waiting in the bounded queue.",
            registry=self.registry,
        )
        self.ai_queue_rejections_total = Counter(
            "salttalk_ai_queue_rejections_total",
            "AI requests rejected by bounded queue.",
            ["reason"],
            registry=self.registry,
        )
        self._cache_hit_count = 0
        self._cache_miss_count = 0
        self.cache_hit_ratio.set(0.0)

    def record_cache_hit(self, cache: str) -> None:
        self.cache_hits_total.labels(cache=cache).inc()
        self._cache_hit_count += 1
        total = self._cache_hit_count + self._cache_miss_count
        if total > 0:
            self.cache_hit_ratio.set(self._cache_hit_count / total)

    def record_cache_miss(self, cache: str) -> None:
        self.cache_misses_total.labels(cache=cache).inc()
        self._cache_miss_count += 1
        total = self._cache_hit_count + self._cache_miss_count
        if total > 0:
            self.cache_hit_ratio.set(self._cache_hit_count / total)

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
