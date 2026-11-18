from flask import Flask, Response, jsonify

from separation_service import handler


def register_basic_endpoints(app: Flask) -> None:
    service_name = "separation-service"

    @app.route("/health")
    def health() -> Response:
        return jsonify({"status": "ok", "service": service_name})

    @app.route("/metrics")
    def metrics() -> tuple[str, int]:
        # Prometheus-style metrics
        service_up = 1 if handler is not None else 0
        return (
            f"""# HELP {service_name}_up Service up status
# TYPE {service_name}_up gauge
{service_name}_up {service_up}
""",
            200,
        )

    @app.route("/status")
    def status() -> Response:
        if handler is not None:
            return jsonify({"status": "ok", "service": service_name})
        return jsonify({"status": "separation_service not running", "service": service_name})

    @app.route("/ready")
    def ready() -> Response:
        return jsonify({"ready": True, "service": service_name})
