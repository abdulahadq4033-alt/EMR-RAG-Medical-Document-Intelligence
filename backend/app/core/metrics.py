"""Lightweight, low-cardinality in-process metrics registry (no external infra required)."""

from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock
from typing import Iterable

LATENCY_BUCKETS_MS: tuple[float, ...] = (
    5.0,
    10.0,
    25.0,
    50.0,
    100.0,
    250.0,
    500.0,
    1000.0,
    2500.0,
    5000.0,
    10000.0,
)


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _format_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{_escape_prom_label(v)}"' for k, v in sorted(labels.items())]
    return "{" + ",".join(parts) + "}"


@dataclass
class _LatencySummary:
    count: int = 0
    total_ms: float = 0.0
    max_ms: float = 0.0
    bucket_counts: list[int] = field(
        default_factory=lambda: [0] * (len(LATENCY_BUCKETS_MS) + 1)
    )

    def observe(self, duration_ms: float) -> None:
        bounded = max(0.0, float(duration_ms))
        self.count += 1
        self.total_ms += bounded
        if bounded > self.max_ms:
            self.max_ms = bounded
        for idx, bound in enumerate(LATENCY_BUCKETS_MS):
            if bounded <= bound:
                self.bucket_counts[idx] += 1
        # +Inf bucket always increments
        self.bucket_counts[-1] += 1


class MetricsRegistry:
    """Thread-safe low-cardinality metrics collector without PHI or high-cardinality IDs."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._http_requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._http_errors: dict[tuple[str, str, str], int] = defaultdict(int)
        self._http_latency: dict[tuple[str, str], _LatencySummary] = defaultdict(
            _LatencySummary
        )
        self._processing_events: dict[tuple[str, str, str], int] = defaultdict(int)
        self._processing_latency: dict[str, _LatencySummary] = defaultdict(
            _LatencySummary
        )
        self._rag_retrieval_counts: dict[str, int] = defaultdict(int)
        self._rag_retrieval_latency = _LatencySummary()
        self._rag_generation_counts: dict[tuple[str, str, str], int] = defaultdict(int)
        self._rag_generation_latency: dict[str, _LatencySummary] = defaultdict(
            _LatencySummary
        )
        self._gateway_counts: dict[tuple[str, str], int] = defaultdict(int)
        self._dependency_status: dict[str, int] = {}

    def reset(self) -> None:
        with self._lock:
            self._http_requests.clear()
            self._http_errors.clear()
            self._http_latency.clear()
            self._processing_events.clear()
            self._processing_latency.clear()
            self._rag_retrieval_counts.clear()
            self._rag_retrieval_latency = _LatencySummary()
            self._rag_generation_counts.clear()
            self._rag_generation_latency.clear()
            self._gateway_counts.clear()
            self._dependency_status.clear()

    def record_http_request(
        self, *, method: str, route: str, status_code: int, duration_ms: float
    ) -> None:
        status_class = f"{int(status_code) // 100}xx"
        norm_method = method.upper()
        with self._lock:
            self._http_requests[(norm_method, route, status_class)] += 1
            self._http_latency[(norm_method, route)].observe(duration_ms)
            if status_code >= 400:
                self._http_errors[(norm_method, route, status_class)] += 1

    def record_processing_stage(
        self,
        *,
        stage: str,
        outcome: str,
        error_code: str | None = None,
        duration_ms: float | None = None,
    ) -> None:
        code = error_code or "none"
        with self._lock:
            self._processing_events[(stage, outcome, code)] += 1
            if duration_ms is not None:
                self._processing_latency[stage].observe(duration_ms)

    def record_rag_retrieval(self, *, outcome: str, duration_ms: float) -> None:
        with self._lock:
            self._rag_retrieval_counts[outcome] += 1
            self._rag_retrieval_latency.observe(duration_ms)

    def record_rag_generation(
        self,
        *,
        provider: str,
        status: str,
        evidence_status: str,
        duration_ms: float,
    ) -> None:
        with self._lock:
            self._rag_generation_counts[(provider, status, evidence_status)] += 1
            self._rag_generation_latency[provider].observe(duration_ms)

    def record_gateway_call(self, *, provider: str, outcome: str) -> None:
        with self._lock:
            self._gateway_counts[(provider, outcome)] += 1

    def set_dependency_states(self, states: dict[str, bool]) -> None:
        with self._lock:
            for name, up in states.items():
                self._dependency_status[name] = 1 if up else 0

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            total_requests = sum(self._http_requests.values())
            total_errors = sum(self._http_errors.values())
            error_rate = (
                round(total_errors / total_requests, 4) if total_requests > 0 else 0.0
            )
            return {
                "http": {
                    "requests_total": total_requests,
                    "errors_total": total_errors,
                    "error_rate": error_rate,
                    "by_route": [
                        {
                            "method": method,
                            "route": route,
                            "status_class": status_class,
                            "count": count,
                        }
                        for (method, route, status_class), count in sorted(
                            self._http_requests.items()
                        )
                    ],
                    "latency_ms": [
                        {
                            "method": method,
                            "route": route,
                            "count": summary.count,
                            "avg_ms": round(summary.total_ms / summary.count, 2)
                            if summary.count
                            else 0.0,
                            "max_ms": round(summary.max_ms, 2),
                        }
                        for (method, route), summary in sorted(
                            self._http_latency.items()
                        )
                    ],
                },
                "processing": {
                    "events": [
                        {
                            "stage": stage,
                            "outcome": outcome,
                            "error_code": error_code,
                            "count": count,
                        }
                        for (stage, outcome, error_code), count in sorted(
                            self._processing_events.items()
                        )
                    ],
                    "latency_ms": {
                        stage: {
                            "count": summary.count,
                            "avg_ms": round(summary.total_ms / summary.count, 2)
                            if summary.count
                            else 0.0,
                            "max_ms": round(summary.max_ms, 2),
                        }
                        for stage, summary in sorted(self._processing_latency.items())
                    },
                },
                "rag": {
                    "retrieval_counts": dict(sorted(self._rag_retrieval_counts.items())),
                    "retrieval_latency_ms": {
                        "count": self._rag_retrieval_latency.count,
                        "avg_ms": round(
                            self._rag_retrieval_latency.total_ms
                            / self._rag_retrieval_latency.count,
                            2,
                        )
                        if self._rag_retrieval_latency.count
                        else 0.0,
                        "max_ms": round(self._rag_retrieval_latency.max_ms, 2),
                    },
                    "generation_counts": [
                        {
                            "provider": provider,
                            "status": status,
                            "evidence_status": evidence_status,
                            "count": count,
                        }
                        for (
                            provider,
                            status,
                            evidence_status,
                        ), count in sorted(self._rag_generation_counts.items())
                    ],
                    "gateway_calls": [
                        {"provider": provider, "outcome": outcome, "count": count}
                        for (provider, outcome), count in sorted(
                            self._gateway_counts.items()
                        )
                    ],
                },
                "dependencies": dict(sorted(self._dependency_status.items())),
            }

    @staticmethod
    def _emit_histogram(
        lines: list[str],
        metric_name: str,
        items: Iterable[tuple[dict[str, str], _LatencySummary]],
    ) -> None:
        for labels, summary in items:
            for idx, bound in enumerate(LATENCY_BUCKETS_MS):
                b_labels = {**labels, "le": str(bound)}
                lines.append(
                    f"{metric_name}_bucket{_format_labels(b_labels)} {summary.bucket_counts[idx]}"
                )
            inf_labels = {**labels, "le": "+Inf"}
            lines.append(
                f"{metric_name}_bucket{_format_labels(inf_labels)} {summary.bucket_counts[-1]}"
            )
            lbl_str = _format_labels(labels)
            lines.append(f"{metric_name}_sum{lbl_str} {round(summary.total_ms, 4)}")
            lines.append(f"{metric_name}_count{lbl_str} {summary.count}")

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            lines.append("# HELP emr_http_requests_total Total HTTP requests handled.")
            lines.append("# TYPE emr_http_requests_total counter")
            for (method, route, status_class), count in sorted(
                self._http_requests.items()
            ):
                lbl = _format_labels(
                    {"method": method, "route": route, "status_class": status_class}
                )
                lines.append(f"emr_http_requests_total{lbl} {count}")

            lines.append("# HELP emr_http_errors_total Total HTTP 4xx/5xx responses.")
            lines.append("# TYPE emr_http_errors_total counter")
            for (method, route, status_class), count in sorted(
                self._http_errors.items()
            ):
                lbl = _format_labels(
                    {"method": method, "route": route, "status_class": status_class}
                )
                lines.append(f"emr_http_errors_total{lbl} {count}")

            lines.append(
                "# HELP emr_http_request_duration_ms HTTP request duration in milliseconds."
            )
            lines.append("# TYPE emr_http_request_duration_ms histogram")
            self._emit_histogram(
                lines,
                "emr_http_request_duration_ms",
                [
                    ({"method": m, "route": r}, s)
                    for (m, r), s in sorted(self._http_latency.items())
                ],
            )

            lines.append(
                "# HELP emr_document_processing_total Document pipeline stage outcomes."
            )
            lines.append("# TYPE emr_document_processing_total counter")
            for (stage, outcome, error_code), count in sorted(
                self._processing_events.items()
            ):
                lbl = _format_labels(
                    {"stage": stage, "outcome": outcome, "error_code": error_code}
                )
                lines.append(f"emr_document_processing_total{lbl} {count}")

            lines.append(
                "# HELP emr_document_processing_duration_ms Document pipeline stage duration in ms."
            )
            lines.append("# TYPE emr_document_processing_duration_ms histogram")
            self._emit_histogram(
                lines,
                "emr_document_processing_duration_ms",
                [
                    ({"stage": stage}, summary)
                    for stage, summary in sorted(self._processing_latency.items())
                ],
            )

            lines.append("# HELP emr_rag_retrieval_total Patient-scoped RAG retrieval runs.")
            lines.append("# TYPE emr_rag_retrieval_total counter")
            for outcome, count in sorted(self._rag_retrieval_counts.items()):
                lines.append(
                    f'emr_rag_retrieval_total{{outcome="{_escape_prom_label(outcome)}"}} {count}'
                )

            lines.append(
                "# HELP emr_rag_retrieval_duration_ms RAG retrieval duration in milliseconds."
            )
            lines.append("# TYPE emr_rag_retrieval_duration_ms histogram")
            if self._rag_retrieval_latency.count > 0:
                self._emit_histogram(
                    lines,
                    "emr_rag_retrieval_duration_ms",
                    [({}, self._rag_retrieval_latency)],
                )

            lines.append(
                "# HELP emr_rag_generation_total Grounded RAG generation outcomes."
            )
            lines.append("# TYPE emr_rag_generation_total counter")
            for (provider, status, evidence_status), count in sorted(
                self._rag_generation_counts.items()
            ):
                lbl = _format_labels(
                    {
                        "provider": provider,
                        "status": status,
                        "evidence_status": evidence_status,
                    }
                )
                lines.append(f"emr_rag_generation_total{lbl} {count}")

            lines.append(
                "# HELP emr_model_gateway_calls_total Model gateway call outcomes."
            )
            lines.append("# TYPE emr_model_gateway_calls_total counter")
            for (provider, outcome), count in sorted(self._gateway_counts.items()):
                lbl = _format_labels({"provider": provider, "outcome": outcome})
                lines.append(f"emr_model_gateway_calls_total{lbl} {count}")

            lines.append(
                "# HELP emr_dependency_up Dependency availability gauge (1=up, 0=down)."
            )
            lines.append("# TYPE emr_dependency_up gauge")
            for dep, val in sorted(self._dependency_status.items()):
                lines.append(
                    f'emr_dependency_up{{dependency="{_escape_prom_label(dep)}"}} {val}'
                )

        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
