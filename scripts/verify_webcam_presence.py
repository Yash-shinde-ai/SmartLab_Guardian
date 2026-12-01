"""Standalone Developer Test Harness for Laptop Webcam Presence Detection.

This script tests the physical laptop webcam using the production
LaptopWebcamPresenceProvider without enabling or executing any shutdown capabilities.

SAFETY GUARANTEES:
1. No shutdown controllers, shutdown providers, or OS shutdown commands are imported or executed.
2. No webcam frames are written to disk, buffered in memory, transmitted over network, or displayed in GUI windows.
3. Operates entirely in a read-only monitoring loop until interrupted with Ctrl+C.
4. Guaranteed graceful camera release in a finally block.
"""

import os
import sys
import time
from datetime import datetime
from pathlib import Path

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.app.core.config import AgentConfig
from agent.app.monitoring.presence import PresenceState, SensorHealthStatus
from agent.app.monitoring.webcam_presence import LaptopWebcamPresenceProvider


def main() -> int:
    print("=" * 72)
    print(" SmartLab Guardian - Safe Laptop Webcam Presence Test Harness")
    print("=" * 72)

    # 1. Safety Verification
    config = AgentConfig.from_environment()
    print("\n[1] SAFETY STATUS:")
    print(f"    SMARTLAB_SHUTDOWN_ENABLED           : {config.shutdown_enabled}")
    print(f"    SMARTLAB_SHUTDOWN_EXECUTION_ENABLED : {config.shutdown_execution_enabled}")
    print(f"    Webcam Presence Enabled in Config   : {config.webcam_presence_enabled}")
    print(f"    Configured Webcam Index             : {config.webcam_index}")
    print("    Shutdown Controller / Execution     : NOT IMPORTED / NOT ACCESSIBLE")
    print("    Frame Storage / Logging / GUI       : STRICTLY ZERO (Ephemerally processed)")

    if config.shutdown_enabled or config.shutdown_execution_enabled:
        print("\n[!] SAFETY ERROR: Shutdown is enabled in the current environment!")
        print("    Aborting manual test harness immediately for safety.")
        return 1

    # Allow camera index override via command line: python verify_webcam_presence.py [index]
    camera_index = config.webcam_index
    if len(sys.argv) > 1:
        try:
            camera_index = int(sys.argv[1])
            print(f"    Command-line Camera Index Override  : {camera_index}")
        except ValueError:
            print(f"[!] Invalid camera index '{sys.argv[1]}', using {camera_index}")

    print("\n[2] INITIALIZING WEBCAM PROVIDER:")
    provider = LaptopWebcamPresenceProvider(
        camera_index=camera_index,
        min_absence_consecutive=3,
        min_brightness=15.0,
        max_brightness=245.0,
        presence_area_threshold=0.05,
        uncertainty_margin=0.02,
    )

    try:
        provider.start()
        if not provider.is_camera_available():
            print(f"\n[!] Camera device at index {camera_index} could not be opened.")
            print("    Potential causes:")
            print("    - Windows Camera privacy settings: 'Allow desktop apps to access your camera' is OFF.")
            print("    - Another application (Teams, Zoom, Camera app, browser) currently locks the camera.")
            print("    - Hardware webcam is disconnected, disabled in Device Manager, or requires index 1.")
            print("    Try running with index 1: python scripts/verify_webcam_presence.py 1")
            return 1

        print(f"    Webcam successfully opened at index {camera_index}.")
        print("    Background subtraction model warming up (Frame 1 seeds background).")
        print("\n[3] LIVE PRESENCE MONITORING (Press Ctrl+C to stop at any time):")
        print("-" * 72)
        print(f"{'TIME (UTC)':<12} | {'STATE':<10} | {'HEALTH STATUS':<24} | {'CONF':<6} | {'ABSENCE'}")
        print("-" * 72)

        sample_interval = 1.0  # Polling interval in seconds
        iteration = 0

        while True:
            iteration += 1
            reading = provider.read_presence()
            time_str = datetime.now().strftime("%H:%M:%S")
            conf_str = f"{reading.confidence:0.2f}" if reading.confidence is not None else " N/A "
            absence_streak = provider.consecutive_absence

            state_display = reading.state.value
            health_display = reading.health_status.value

            print(
                f"{time_str:<12} | {state_display:<10} | {health_display:<24} | {conf_str:<6} | {absence_streak}/3 consecutive"
            )
            time.sleep(sample_interval)

    except KeyboardInterrupt:
        print("\n\n[!] User interrupted test (Ctrl+C). Initiating safe cleanup...")
    except Exception as exc:
        print(f"\n\n[!] Unexpected error during monitoring: {exc}")
    finally:
        print("[4] CLEANUP:")
        provider.stop()
        print("    Webcam device released and memory freed.")
        print("=" * 72)
        print(" Test complete. Safe exit.")
        print("=" * 72)

    return 0


if __name__ == "__main__":
    sys.exit(main())
    