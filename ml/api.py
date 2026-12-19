"""
GridPulse AI — Lightweight Prediction API Server (zero extra dependencies).

Loads the frozen TPCODL model bundle ONCE at startup and serves validated,
structured runtime JSON endpoints for the React dashboard.

Endpoints:
  GET  /health
  GET  /api/v1/status
  GET  /api/v1/feeders
  GET  /api/v1/forecast
  GET  /api/v1/forecast/{feeder_id}
  GET  /api/v1/alerts
  GET  /api/v1/model/metrics
  POST /api/v1/forecast/refresh

Security & safety notes:
  - Never exposes filesystem paths, raw Parquet rows, or environment secrets.
  - Prevents overlapping refresh runs with a mutex lock.
  - Defaults to HISTORICAL REPLAY mode until an authorized live meter feed is connected.

Usage:
  .venv/Scripts/python.exe ml/api.py --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import joblib
import pandas as pd

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from predict import load_readings, run_prediction


class GridPulseState:
    def __init__(
        self,
        bundle_path: Path,
        snapshot_path: Path,
        dataset_root: Path | None,
        default_mode: str = "replay",
        forecast_now: str = "2026-09-01T00:00",
        max_stale_hours: float = 2.0,
    ) -> None:
        self.lock = threading.Lock()
        self.bundle = joblib.load(bundle_path)
        self.snapshot_path = snapshot_path
        self.dataset_root = dataset_root
        self.default_mode = default_mode
        self.forecast_now = forecast_now
        self.max_stale_hours = max_stale_hours
        self.started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        self.last_refresh_at: str | None = None
        self.last_refresh_error: str | None = None
        self.snapshot: dict[str, Any] = self._load_snapshot()
        self.latest_forecast: dict[str, Any] | None = None

    def _load_snapshot(self) -> dict[str, Any]:
        if self.snapshot_path.is_file():
            return json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        return {"meta": {"modelVersion": self.bundle["modelVersion"], "dataMode": self.default_mode}, "overall": {}, "feeders": []}

    def status_payload(self) -> dict[str, Any]:
        meta = self.snapshot.get("meta", {})
        lf_meta = (self.latest_forecast or {}).get("meta", {})
        return {
            "status": "ok",
            "modelVersion": self.bundle["modelVersion"],
            "dataMode": lf_meta.get("dataMode", meta.get("dataMode", self.default_mode)),
            "isStale": bool(lf_meta.get("isStale", False)),
            "staleWarning": lf_meta.get("staleWarning"),
            "dataAsOf": lf_meta.get("dataAsOf", meta.get("dataAsOf", meta.get("dataEnd"))),
            "forecastOrigin": lf_meta.get("forecastStart", meta.get("now")),
            "generatedAt": lf_meta.get("generatedAt", meta.get("generatedAt")),
            "timezone": self.bundle["timezone"],
            "units": self.bundle["units"],
            "horizonSteps": int(self.bundle["horizonSteps"]),
            "cohortSize": len(self.bundle["cohort"]),
            "serverStartedAt": self.started_at,
            "lastRefreshAt": self.last_refresh_at,
            "lastRefreshError": self.last_refresh_error,
            "evaluationLabel": meta.get("evaluationLabel", "August 2026 validation / backtest"),
            "officialTestStatus": meta.get("officialTestStatus", "withheld_targets_oct_2026"),
        }

    def forecast_payload(self) -> dict[str, Any]:
        """Returns the full dashboard-compatible payload merged with latest runtime forecast."""
        base = json.loads(json.dumps(self.snapshot))
        lf = self.latest_forecast
        if lf:
            base.setdefault("meta", {})
            base["meta"]["dataMode"] = lf["meta"]["dataMode"]
            base["meta"]["generatedAt"] = lf["meta"]["generatedAt"]
            base["meta"]["dataAsOf"] = lf["meta"]["dataAsOf"]
            base["meta"]["isStale"] = lf["meta"]["isStale"]
            base["meta"]["staleWarning"] = lf["meta"]["staleWarning"]
            by_id = {f["id"]: f for f in lf.get("feeders", [])}
            for fd in base.get("feeders", []):
                updated = by_id.get(fd["id"])
                if not updated:
                    continue
                fd["forecast"]["start"] = updated["forecast"]["start"]
                fd["forecast"]["meanMw"] = updated["forecast"]["meanMw"]
                fd["forecast"]["lowerMw"] = updated["forecast"]["lowerMw"]
                fd["forecast"]["upperMw"] = updated["forecast"]["upperMw"]
                fd["health"] = updated["health"]
        return base

    def alerts_payload(self) -> dict[str, Any]:
        if self.latest_forecast:
            return {
                "meta": self.status_payload(),
                "alerts": self.latest_forecast.get("alerts", []),
            }
        # Derive lightweight summary if no live refresh has been triggered yet.
        alerts: list[dict[str, Any]] = []
        for fd in self.snapshot.get("feeders", []):
            fc = fd.get("forecast", {})
            mean = fc.get("meanMw", [])
            upper = fc.get("upperMw", [])
            cap = float(fd.get("capacityMw", 1.0))
            limit = cap * 0.85
            if any(v >= cap for v in mean):
                level = "critical"
            elif any(v >= limit for v in mean):
                level = "warning"
            elif any(v >= limit for v in upper):
                level = "watch"
            else:
                continue
            alerts.append({
                "feederId": fd["id"],
                "feederName": fd["name"],
                "district": fd["district"],
                "level": level,
                "type": "forecast_overload_risk",
                "peakMw": round(max(mean), 3) if mean else 0.0,
                "capacityMw": cap,
                "thresholdPct": 85.0,
            })
        return {"meta": self.status_payload(), "alerts": alerts}

    def refresh(self) -> dict[str, Any]:
        if not self.lock.acquire(blocking=False):
            return {"status": "busy", "error": "A forecast refresh is already running."}
        try:
            t0 = time.perf_counter()
            if self.dataset_root is None or not self.dataset_root.exists():
                raise RuntimeError("No incoming meter source or dataset root configured.")
            now_ts = pd.Timestamp(self.forecast_now)
            history_start = now_ts - pd.Timedelta(days=40)
            meters = [c["meterCode"] for c in self.bundle["cohort"]]
            readings = load_readings(self.dataset_root, None, meters, history_start, now_ts)
            result = run_prediction(
                bundle=self.bundle,
                readings=readings,
                now_ts=now_ts,
                data_mode=self.default_mode,
                max_stale_hours=self.max_stale_hours,
                history_days=40,
            )
            self.latest_forecast = result
            self.last_refresh_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            self.last_refresh_error = None
            return {
                "status": "ok",
                "durationMs": round((time.perf_counter() - t0) * 1000.0, 1),
                "meta": result["meta"],
                "alertsCount": len(result["alerts"]),
            }
        except Exception as exc:
            self.last_refresh_error = str(exc)
            return {"status": "error", "error": str(exc)}
        finally:
            self.lock.release()


def make_handler(state: GridPulseState, allow_origin: str):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", allow_origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_OPTIONS(self) -> None:
            self._send_json(200, {"ok": True})

        def do_GET(self) -> None:
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/":
                self._send_json(200, {
                    "service": "GridPulse AI Prediction API",
                    "modelVersion": state.bundle["modelVersion"],
                    "dataMode": state.status_payload()["dataMode"],
                    "endpoints": {
                        "health": "GET /health",
                        "status": "GET /api/v1/status",
                        "feeders": "GET /api/v1/feeders",
                        "forecast": "GET /api/v1/forecast",
                        "feederForecast": "GET /api/v1/forecast/{feeder_id}",
                        "alerts": "GET /api/v1/alerts",
                        "modelMetrics": "GET /api/v1/model/metrics",
                        "refresh": "POST /api/v1/forecast/refresh",
                    },
                })
                return
            if path == "/health":
                self._send_json(200, {
                    "status": "ok",
                    "modelVersion": state.bundle["modelVersion"],
                    "dataMode": state.status_payload()["dataMode"],
                })
                return
            if path == "/api/v1/status":
                self._send_json(200, state.status_payload())
                return
            if path == "/api/v1/feeders":
                feeders = [
                    {
                        "id": f["id"],
                        "name": f["name"],
                        "district": f["district"],
                        "division": f.get("division"),
                        "substation": f.get("substation"),
                        "type": f["type"],
                        "capacityMw": f["capacityMw"],
                    }
                    for f in state.snapshot.get("feeders", [])
                ]
                self._send_json(200, {"meta": state.status_payload(), "feeders": feeders})
                return
            if path == "/api/v1/forecast":
                self._send_json(200, state.forecast_payload())
                return
            if path.startswith("/api/v1/forecast/"):
                fid = path.split("/")[-1]
                payload = state.forecast_payload()
                match = next((f for f in payload.get("feeders", []) if f["id"] == fid), None)
                if match is None:
                    self._send_json(404, {"error": f"Unknown feeder id: {fid}"})
                    return
                self._send_json(200, {"meta": payload.get("meta", {}), "feeder": match})
                return
            if path == "/api/v1/alerts":
                self._send_json(200, state.alerts_payload())
                return
            if path == "/api/v1/model/metrics":
                self._send_json(200, {
                    "meta": state.snapshot.get("meta", {}),
                    "overall": state.snapshot.get("overall", {}),
                })
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/api/v1/forecast/refresh":
                result = state.refresh()
                code = 200 if result.get("status") == "ok" else 409 if result.get("status") == "busy" else 503
                self._send_json(code, result)
                return
            self._send_json(404, {"error": "Not found"})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="GridPulse AI Prediction API server")
    parser.add_argument("--host", default=os.environ.get("GRIDPULSE_API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("GRIDPULSE_API_PORT", "8000")))
    parser.add_argument("--bundle", default=os.environ.get("GRIDPULSE_MODEL_BUNDLE", "ml/artifacts/gridpulse-tpcodl-final-v1.joblib"))
    parser.add_argument("--snapshot", default="src/data/gridpulse.json")
    parser.add_argument("--root", default="ml/.work/dataset/statement_1")
    parser.add_argument("--data-mode", choices=["replay", "live", "simulated"], default=os.environ.get("GRIDPULSE_DATA_MODE", "replay"))
    parser.add_argument("--now", default="2026-09-01T00:00")
    parser.add_argument("--allow-origin", default="*")
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Model bundle not found: {bundle_path}. Run ml/pipeline.py first.")
    root_path = Path(args.root) if args.root else None

    state = GridPulseState(
        bundle_path=bundle_path,
        snapshot_path=Path(args.snapshot),
        dataset_root=root_path,
        default_mode=args.data_mode,
        forecast_now=args.now,
    )
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state, args.allow_origin))
    print(
        f"GridPulse API listening on http://{args.host}:{args.port} | "
        f"model={state.bundle['modelVersion']} | mode={args.data_mode}"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down GridPulse API.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
