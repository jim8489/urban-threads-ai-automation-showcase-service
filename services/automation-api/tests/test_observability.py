from app.modules.observability import RequestMetrics, _safe_route, normalize_request_id


def test_request_id_validation_replaces_unsafe_values() -> None:
    assert normalize_request_id("trace-12345678") == "trace-12345678"
    generated = normalize_request_id("token=private")
    assert len(generated) == 32
    assert "private" not in generated
    assert normalize_request_id(None) != normalize_request_id(None)


def test_request_metrics_are_bounded_and_report_latency_percentiles() -> None:
    metrics = RequestMetrics(sample_limit=3)
    for duration in (10, 20, 30, 40):
        metrics.record(status_code=200, duration_ms=duration)
    metrics.record(status_code=503, duration_ms=100)
    snapshot = metrics.snapshot()
    assert snapshot["requests_total"] == 5
    assert snapshot["server_errors_total"] == 1
    assert snapshot["sample_window_size"] == 3
    assert snapshot["latency_ms"]["p50"] == 40
    assert snapshot["latency_ms"]["p95"] == 100


def test_unmatched_route_does_not_log_raw_path_segments() -> None:
    scope = {"type": "http", "path": "/private/customer@example.test/order/UT-12345678"}
    assert _safe_route(scope) == "<unmatched>"
