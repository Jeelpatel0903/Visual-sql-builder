"""Low-cardinality Prometheus metrics for Schema Explorer internals."""
try:
    from prometheus_client import Counter, Gauge, Histogram

    CACHE = Counter("schema_explorer_catalogue_cache_total", "Catalogue cache outcomes", ["outcome"])
    REFRESH = Histogram("schema_explorer_refresh_duration_seconds", "Metadata refresh duration", ["outcome"])
    PROFILE = Histogram("schema_explorer_profile_duration_seconds", "Profiling/validation duration", ["outcome"])
    SEARCH_RESULTS = Histogram("schema_explorer_search_result_count", "Search result counts")
    GRAPH_NODES = Histogram("schema_explorer_graph_nodes", "Graph response node counts")
    GRAPH_EDGES = Histogram("schema_explorer_graph_edges", "Graph response edge counts")
    SNAPSHOT_OBJECTS = Gauge("schema_explorer_snapshot_objects", "Objects in latest published snapshot", ["scope"])
    SNAPSHOT_COLUMNS = Gauge("schema_explorer_snapshot_columns", "Columns in latest published snapshot", ["scope"])
except ImportError:  # pragma: no cover
    CACHE = REFRESH = PROFILE = SEARCH_RESULTS = GRAPH_NODES = GRAPH_EDGES = None
    SNAPSHOT_OBJECTS = SNAPSHOT_COLUMNS = None


def count(metric, *args, value: float = 1) -> None:
    if metric is not None:
        target = metric.labels(*args) if args else metric
        target.inc(value)


def observe(metric, value: float, *args) -> None:
    if metric is not None:
        target = metric.labels(*args) if args else metric
        target.observe(value)


def gauge(metric, value: float, *args) -> None:
    if metric is not None:
        target = metric.labels(*args) if args else metric
        target.set(value)
