"""OpenTelemetry with an explicit, payload-free attribute set."""

from base64 import b64encode
from contextlib import contextmanager
from time import perf_counter

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.trace_store import record_span, span_start

LATENCY_BUCKETS_MS = (5, 10, 25, 50, 100, 250, 500, 1000, 2000, 5000, 10000, 20000, 60000, 120000, 300000)


class Telemetry:
    def __init__(self, settings):
        resource = Resource.create({"service.name": "lexguard"})
        self.traces = TracerProvider(resource=resource, shutdown_on_exit=False)
        readers = []
        if settings.otlp_endpoint:
            endpoint = settings.otlp_endpoint.rstrip("/")
            self.traces.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint + "/v1/traces", timeout=5)
            ))
            readers.append(PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=endpoint + "/v1/metrics", timeout=5),
                export_interval_millis=15000,
            ))
        if settings.langfuse_host:
            public = settings.langfuse_public_key.get_secret_value()
            secret = settings.langfuse_secret_key.get_secret_value()
            authorization = b64encode(f"{public}:{secret}".encode()).decode()
            self.traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(
                endpoint=settings.langfuse_host.rstrip("/") + "/api/public/otel/v1/traces",
                headers={"Authorization": f"Basic {authorization}"},
                timeout=5,
            )))
        self.metrics = MeterProvider(
            resource=resource, metric_readers=readers, shutdown_on_exit=False
        )
        self.tracer = self.traces.get_tracer("lexguard")
        meter = self.metrics.get_meter("lexguard")
        self.request_latency = meter.create_histogram(
            "lexguard.http.duration", unit="ms", explicit_bucket_boundaries_advisory=LATENCY_BUCKETS_MS,
        )
        self.attempt_latency = meter.create_histogram(
            "lexguard.model.attempt.duration", unit="ms", explicit_bucket_boundaries_advisory=LATENCY_BUCKETS_MS,
        )
        self.first_token = meter.create_histogram(
            "lexguard.model.ttft", unit="ms", explicit_bucket_boundaries_advisory=LATENCY_BUCKETS_MS,
        )
        self.cost = meter.create_counter("lexguard.model.cost", unit="USD")
        self.cache = meter.create_counter("lexguard.model.cache.requests")
        self.routing = meter.create_counter("lexguard.model.routing.outcomes")

    @contextmanager
    def span(self, name, **attributes):
        parent, started_ns, started = span_start()
        with self.tracer.start_as_current_span(
            name, attributes=attributes, record_exception=False, set_status_on_exception=False,
        ) as span:
            try:
                yield span
            finally:
                record_span(name, span, parent, started_ns, (perf_counter() - started) * 1000)

    @contextmanager
    def request(self, request):
        started = perf_counter()
        with self.span("http.request") as span:
            fields = {"http.route": "unmatched", "http.response.status_code": 500}
            yield fields
            fields["http.route"] = getattr(request.scope.get("route"), "path", None) or "unmatched"
            span.set_attributes(fields)
            self.request_latency.record((perf_counter() - started) * 1000, fields)

    def close(self):
        self.metrics.shutdown(timeout_millis=6000)
        self.traces.shutdown()


@contextmanager
def request_span(request, name):
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry:
        with telemetry.span(name) as span:
            yield span
    else:
        yield None
