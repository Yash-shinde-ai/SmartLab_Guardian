from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from iot.simulator.scenarios import (  # noqa: E402
    ALL_SCENARIOS,
    SCENARIO_DISCONNECTION,
    SCENARIO_RECONNECTION,
    SCENARIOS,
    heartbeat_payload,
    registration_payload,
)


def utc_now() -> datetime:
    if os.getenv("SMARTLAB_IOT_SIMULATOR_FIXED_TIME"):
        return datetime.fromtimestamp(
            float(os.getenv("SMARTLAB_IOT_SIMULATOR_FIXED_TIME", "0")),
            timezone.utc,
        )
    return datetime.now(timezone.utc)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Standalone SmartLab Guardian ESP32/HLK-LD2410C HTTP simulator.",
    )
    parser.add_argument(
        "--scenario",
        choices=ALL_SCENARIOS,
        default="presence",
        help="Named simulation scenario.",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="FastAPI base URL (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--disconnect-gap",
        type=float,
        default=20.0,
        help="Network disconnection gap in seconds for the disconnection scenario.",
    )
    return parser.parse_args()


def structured_summary(
    *,
    scenario: str,
    endpoint: str,
    status_code: int | None,
    response_body: Any,
    detail: str | None = None,
) -> None:
    summary = {
        "scenario": scenario,
        "endpoint": endpoint,
        "status_code": status_code,
        "response_body": response_body,
    }
    if detail:
        summary["detail"] = detail
    print(json.dumps(summary, sort_keys=True))


def post_json(
    client: httpx.Client,
    *,
    scenario: str,
    base_url: str,
    path: str,
    payload: dict[str, Any],
) -> httpx.Response | None:
    endpoint = f"{base_url.rstrip('/')}{path}"
    try:
        response = client.post(endpoint, json=payload)
        try:
            body = response.json()
        except json.JSONDecodeError:
            body = response.text
        structured_summary(
            scenario=scenario,
            endpoint=endpoint,
            status_code=response.status_code,
            response_body=body,
        )
        return response
    except httpx.HTTPError as exc:
        structured_summary(
            scenario=scenario,
            endpoint=endpoint,
            status_code=None,
            response_body=None,
            detail=f"network error: {exc.__class__.__name__}",
        )
        return None


def register_sensor(
    client: httpx.Client,
    *,
    scenario: str,
    base_url: str,
    now: datetime,
) -> None:
    post_json(
        client,
        scenario=scenario,
        base_url=base_url,
        path="/api/v1/iot/sensors/register",
        payload=registration_payload(now),
    )


def run_scenario(
    *,
    scenario: str,
    base_url: str,
    disconnect_gap: float,
    timeout: float = 3.0,
) -> int:
    now = utc_now()
    scenario_definition = SCENARIOS[scenario]
    generated = scenario_definition.payload_factory(now)

    if scenario == SCENARIO_DISCONNECTION:
        # No shutdown or sensor state is executed: this prints that sending paused.
        structured_summary(
            scenario=scenario,
            endpoint="none",
            status_code=None,
            response_body=None,
            detail=(
                "network disconnected; sending paused for "
                f"{max(0.0, disconnect_gap):.1f} seconds"
            ),
        )
        time.sleep(min(max(0.0, disconnect_gap), 60.0))
        structured_summary(
            scenario=scenario,
            endpoint="none",
            status_code=None,
            response_body=None,
            detail="network disconnected scenario complete; no payload was sent",
        )
        return 0

    with httpx.Client(timeout=timeout) as client:
        register_sensor(client, scenario=scenario, base_url=base_url, now=now)

        if isinstance(generated, list):
            for index, payload in enumerate(generated):
                post_json(
                    client,
                    scenario=scenario,
                    base_url=base_url,
                    path="/api/v1/iot/presence-readings",
                    payload=payload,
                )
                if scenario == SCENARIO_RECONNECTION:
                    print(
                        json.dumps(
                            {
                                "scenario": scenario,
                                "detail": (
                                    "buffered event delivered with replayed=true"
                                    if index == 1
                                    else "original buffered event"
                                ),
                            },
                            sort_keys=True,
                        )
                    )
        elif generated is not None:
            post_json(
                client,
                scenario=scenario,
                base_url=base_url,
                path="/api/v1/iot/presence-readings",
                payload=generated,
            )

        if scenario == SCENARIO_RECONNECTION:
            post_json(
                client,
                scenario=scenario,
                base_url=base_url,
                path="/api/v1/iot/sensors/LD2410C-SIM-001/heartbeat",
                payload=heartbeat_payload(now, replayed=True),
            )

    return 0


def main() -> int:
    args = parse_args()
    return run_scenario(
        scenario=args.scenario,
        base_url=args.base_url,
        disconnect_gap=args.disconnect_gap,
    )


if __name__ == "__main__":
    raise SystemExit(main())
