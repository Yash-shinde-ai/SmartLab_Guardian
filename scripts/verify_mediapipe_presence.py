"""SmartLab Guardian - Developer Test Harness: MediaPipe Presence Diagnostics.

Phase 3.2: Safe developer verification tool for evaluating live camera diagnostics.

SAFETY & PRIVACY CONSTRAINTS:
1. Shutdown controllers, shutdown execution, and decision engines are NOT imported or accessible.
2. Aborts immediately if SMARTLAB_SHUTDOWN_ENABLED or SMARTLAB_SHUTDOWN_EXECUTION_ENABLED is true.
3. Frames are processed strictly locally in-memory and immediately discarded.
4. No frames, images, or video are saved to disk, logged, or uploaded over the network.
5. Zero facial recognition, zero embeddings, zero student identification.
6. The webcam runs ONLY when this script is explicitly launched by a developer.
7. Graceful camera device release is guaranteed via finally block.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import sys
import time

# Ensure project root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import requests

from agent.app.core.config import AgentConfig
from agent.app.monitoring.mediapipe_presence import (
    MediaPipePresenceDiagnosticsProvider,
    PresenceDiagnosticsStatus,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Safe developer verification harness for MediaPipe presence diagnostics."
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=int(os.getenv("SMARTLAB_WEBCAM_INDEX", "0")),
        help="Webcam device index (default: 0)",
    )
    parser.add_argument(
        "--device-id",
        type=str,
        default=os.getenv("SMARTLAB_DEVICE_ID", "PC-01"),
        help="Target workstation device ID for backend reporting (default: PC-01)",
    )
    parser.add_argument(
        "--backend",
        type=str,
        default=os.getenv("SMARTLAB_BACKEND_URL", "http://localhost:8000").rstrip("/"),
        help="Backend API URL (default: http://localhost:8000)",
    )
    parser.add_argument(
        "--send-api",
        action="store_true",
        help="Transmit metadata-only telemetry to the backend diagnostics endpoint",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Evaluation interval in seconds (default: 1.0)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    print("=" * 80)
    print(" SmartLab Guardian - Phase 3.2 MediaPipe Presence Diagnostics Test Harness")
    print("=" * 80)

    # 1. Safety Gates Verification
    config = AgentConfig.from_environment()
    print("\n[1] SAFETY STATUS & ENVIRONMENT AUDIT:")
    print(f"    SMARTLAB_SHUTDOWN_ENABLED           : {config.shutdown_enabled}")
    print(f"    SMARTLAB_SHUTDOWN_EXECUTION_ENABLED : {config.shutdown_execution_enabled}")
    print(f"    Shutdown Controller / Execution     : NOT IMPORTED / STRICTLY ISOLATED")
    print(f"    Camera Device Index                 : {args.camera}")
    print(f"    Device ID                           : {args.device_id}")
    print(f"    Send to Backend API                 : {args.send_api} ({args.backend})")
    print(f"    Evaluation Interval                 : {args.interval}s")
    print("    Privacy Guarantee                   : Zero disk storage, zero video streaming, no biometrics")

    if config.shutdown_enabled or config.shutdown_execution_enabled:
        print("\n[!] CRITICAL SAFETY ERROR: Shutdown is enabled in the current environment!")
        print("    Aborting manual test harness immediately for safety.")
        return 1

    # 2. Initialize Diagnostics Provider
    print("\n[2] INITIALIZING MEDIAPIPE DIAGNOSTICS PROVIDER:")
    provider = MediaPipePresenceDiagnosticsProvider(
        camera_index=args.camera,
        enabled=True,
        min_absence_consecutive=3,
    )

    print("    Provider initialized in diagnostics-only mode.")
    print("    Starting live evaluation loop. Press Ctrl+C at any time to safely exit.\n")

    # 3. Live Evaluation Loop
    print("-" * 80)
    print(
        f"{'TIME (UTC)':<10} | {'STATUS':<18} | {'CNT':<3} | {'SCORE':<6} | {'LATENCY':<8} | {'STREAK':<6} | {'ERROR':<20}"
    )
    print("-" * 80)

    iteration = 0
    try:
        while True:
            iteration += 1
            result = provider.evaluate_diagnostics()

            ts_str = result.timestamp.strftime("%H:%M:%S")
            status_str = result.status.value
            count_str = str(result.detection_count)
            score_str = f"{result.confidence_score:0.2f}" if result.confidence_score is not None else "  -  "
            latency_str = f"{result.inference_latency_ms:0.1f}ms" if result.inference_latency_ms is not None else "   -   "
            streak_str = f"{provider.consecutive_zero_detections}/{provider.min_absence_consecutive}"
            err_str = result.error_code or "NONE (OK)"

            print(
                f"{ts_str:<10} | {status_str:<18} | {count_str:<3} | {score_str:<6} | {latency_str:<8} | {streak_str:<6} | {err_str:<20}"
            )

            # Optional Backend Transmission (Metadata Only)
            if args.send_api:
                payload = result.to_dict()
                payload["device_id"] = args.device_id
                try:
                    resp = requests.post(
                        f"{args.backend}/api/v1/diagnostics/presence",
                        json=payload,
                        timeout=2.0,
                    )
                    if resp.status_code != 202:
                        print(f"         [API Notice] Backend returned HTTP {resp.status_code}: {resp.text}")
                except Exception as api_err:
                    print(f"         [API Error] Could not reach backend: {api_err}")

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\n\n[!] User interrupted test (Ctrl+C). Releasing camera hardware safely...")
    except Exception as exc:
        print(f"\n\n[!] Unexpected error during evaluation: {exc}")
    finally:
        print("\n[3] CLEANUP:")
        provider.close()
        print("    Webcam device released and frame memory cleared.")
        print("=" * 80)
        print(" Test complete. Safe exit.\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
