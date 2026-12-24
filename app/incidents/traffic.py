from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import perf_counter

import httpx

from app.core.config import settings
from app.incidents.models import TrafficRequest, TrafficResponse


def generate_traffic(request: TrafficRequest) -> TrafficResponse:
    endpoints = {
        "orders": "/orders",
        "products": "/products",
        "cpu": "/internal/workload/cpu",
        "health": "/health",
    }
    status_codes: Counter[str] = Counter()
    api_instances: Counter[str] = Counter()
    result_lock = Lock()

    def endpoint_for(index: int) -> str:
        if request.traffic_type == "mixed":
            return "/products" if index % 2 == 0 else "/orders"
        return endpoints[request.traffic_type]

    def send(index: int) -> bool:
        try:
            with httpx.Client(
                base_url=settings.load_balancer_url.rstrip("/"),
                timeout=settings.traffic_request_timeout_seconds,
            ) as client:
                response = client.get(endpoint_for(index))
            with result_lock:
                status_codes[str(response.status_code)] += 1
                instance_id = response.headers.get("X-Instance-ID", "unknown")
                api_instances[instance_id] += 1
            return response.is_success
        except httpx.HTTPError:
            with result_lock:
                status_codes["request_error"] += 1
            return False

    started_at = perf_counter()
    with ThreadPoolExecutor(max_workers=request.concurrency) as executor:
        results = list(executor.map(send, range(request.request_count)))
    completed = sum(results)
    return TrafficResponse(
        traffic_type=request.traffic_type,
        requested=request.request_count,
        completed=completed,
        failed=request.request_count - completed,
        status_codes=dict(status_codes),
        api_instances=dict(api_instances),
        duration_ms=round((perf_counter() - started_at) * 1000, 3),
    )
