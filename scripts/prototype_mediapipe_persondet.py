"""SmartLab Guardian - Isolated Developer Prototype: MediaPipe Person Detector.

EXPERIMENTAL PROTOTYPE - NOT INTEGRATED INTO PRODUCTION CODE.
This script evaluates the offline MediaPipe BlazePose Person Detector (ONNX)
from the official OpenCV Zoo (person_detection_mediapipe_2023mar.onnx)
for seated student presence detection using CPU inference.

SAFETY INVARIANTS:
1. No shutdown controllers, shutdown providers, or OS shutdown commands are imported or executed.
2. Production configuration, PresenceValidator, and AgentCore remain untouched.
3. Frames are processed strictly in-memory and immediately discarded.
4. No image saving, no GUI windows, no network transmission, no facial recognition, no biometric tracking.
5. Missing detection is strictly a prototype observation, NEVER an authoritative absence signal for shutdown.
"""

import argparse
import hashlib
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

import cv2 as cv
import numpy as np

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from prototype.mp_persondet import MPPersonDet

EXPECTED_SHA256 = "47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f"
MODEL_RELATIVE_PATH = Path("prototype/models/person_detection_mediapipe_2023mar.onnx")


def verify_model_checksum(model_path: Path) -> Tuple[bool, str, int]:
    """Verifies that the model binary exists and matches the expected SHA-256."""
    if not model_path.exists():
        return False, f"Model file not found at {model_path}", 0
    file_size = model_path.stat().st_size
    h = hashlib.sha256()
    with open(model_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    actual_hash = h.hexdigest().lower()
    if actual_hash != EXPECTED_SHA256:
        return (
            False,
            f"Checksum mismatch!\n  Expected: {EXPECTED_SHA256}\n  Actual:   {actual_hash}",
            file_size,
        )
    return True, actual_hash, file_size


def run_synthetic_benchmark(detector: MPPersonDet) -> dict:
    """Executes deterministic synthetic frame benchmarks to measure loading and inference latency."""
    print("\n" + "=" * 72)
    print(" [BENCHMARK] RUNNING SYNTHETIC BENCHMARK TESTS")
    print("=" * 72)

    # 1. Synthetic empty frame
    empty_frame = np.full((480, 640, 3), 120, dtype=np.uint8)
    t0 = time.perf_counter()
    res_empty = detector.infer(empty_frame)
    warmup_latency_ms = (time.perf_counter() - t0) * 1000.0

    # 2. Repeated runs for steady-state latency
    latencies = []
    for _ in range(15):
        t_start = time.perf_counter()
        _ = detector.infer(empty_frame)
        latencies.append((time.perf_counter() - t_start) * 1000.0)
    avg_latency_ms = float(np.mean(latencies))
    min_latency_ms = float(np.min(latencies))
    max_latency_ms = float(np.max(latencies))

    # 3. Synthetic shape (geometric test - NOT a real person)
    shape_frame = empty_frame.copy()
    cv.rectangle(shape_frame, (200, 100), (440, 400), (200, 200, 200), -1)
    cv.circle(shape_frame, (320, 160), 40, (50, 50, 50), -1)
    res_shape = detector.infer(shape_frame)

    # 4. Extreme lighting test: dark frame (< 15)
    dark_frame = np.full((480, 640, 3), 8, dtype=np.uint8)
    res_dark = detector.infer(dark_frame)

    # 5. Extreme lighting test: glare frame (> 245)
    glare_frame = np.full((480, 640, 3), 250, dtype=np.uint8)
    res_glare = detector.infer(glare_frame)

    print(f"  Warm-up Inference Latency      : {warmup_latency_ms:0.2f} ms")
    print(f"  Steady-State Latency (avg)     : {avg_latency_ms:0.2f} ms (min: {min_latency_ms:0.2f} ms, max: {max_latency_ms:0.2f} ms)")
    print(f"  Empty Frame Detection Count    : {len(res_empty)} persons detected")
    print(f"  Synthetic Shape Detection Count: {len(res_shape)} (Labelled: NOT valid real-person test)")
    print(f"  Dark Frame Detection Count     : {len(res_dark)} persons detected")
    print(f"  Glare Frame Detection Count    : {len(res_glare)} persons detected")

    return {
        "warmup_ms": warmup_latency_ms,
        "avg_ms": avg_latency_ms,
        "min_ms": min_latency_ms,
        "max_ms": max_latency_ms,
        "empty_detections": len(res_empty),
        "shape_detections": len(res_shape),
        "dark_detections": len(res_dark),
        "glare_detections": len(res_glare),
    }


def run_live_prototype(detector: MPPersonDet, camera_index: int = 0, sample_interval: float = 1.0) -> int:
    """Runs the live webcam evaluation loop with in-memory frame processing and privacy preservation."""
    print("\n" + "=" * 72)
    print(" [LIVE PROTOTYPE] CONNECTING TO WEBCAM (LOCAL IN-MEMORY ONLY)")
    print("=" * 72)

    # Windows DirectShow fallback
    cap = cv.VideoCapture(camera_index, cv.CAP_DSHOW) if hasattr(cv, "CAP_DSHOW") else cv.VideoCapture(camera_index)
    if not cap or not cap.isOpened():
        print(f"\n[!] Camera device at index {camera_index} could not be opened.")
        print("    Possible causes:")
        print("    - Windows Camera privacy settings: 'Allow desktop apps to access camera' is OFF.")
        print("    - Another application (Teams, Zoom, browser) currently locks the camera.")
        print("    - Camera disconnected or requires different index (e.g. index 1).")
        return 1

    print(f"  Webcam device opened successfully at index {camera_index}.")
    print("  Privacy Guarantee: Frames are processed in RAM and immediately freed.")
    print("  Press Ctrl+C to terminate the prototype safely at any time.\n")
    print("-" * 76)
    print(f"{'TIME':<10} | {'PERSON DETECTED':<16} | {'SCORE':<7} | {'BBOX (% ROI)':<14} | {'LATENCY':<10} | {'MEMORY'}")
    print("-" * 76)

    import psutil
    process = psutil.Process()

    try:
        iteration = 0
        while True:
            iteration += 1
            ret, frame = cap.read()
            if not ret or frame is None:
                print(f"{datetime.now().strftime('%H:%M:%S'):<10} | CAMERA_READ_FAIL | N/A     | N/A            | N/A        | N/A")
                time.sleep(sample_interval)
                continue

            h, w = frame.shape[:2]
            mean_brightness = float(np.mean(cv.cvtColor(frame, cv.COLOR_BGR2GRAY)))

            # Fail-closed check for dark or covered lens
            if mean_brightness < 15.0:
                print(f"{datetime.now().strftime('%H:%M:%S'):<10} | LENS_DARK/COVERED| 0.00    | N/A            | < 1 ms     | {process.memory_info().rss / 1e6:0.1f} MB")
                del frame
                time.sleep(sample_interval)
                continue

            # Model inference
            t_infer_start = time.perf_counter()
            results = detector.infer(frame)
            infer_ms = (time.perf_counter() - t_infer_start) * 1000.0

            # Memory clean-up: raw frame is never retained
            del frame

            time_str = datetime.now().strftime("%H:%M:%S")
            mem_mb = process.memory_info().rss / 1e6

            if len(results) > 0:
                # Results format: [x1, y1, x2, y2, l1_x, l1_y, ..., score]
                best_det = results[0]
                box = best_det[:4]
                score = float(best_det[-1])
                # Clip box to frame boundaries to compute visible intersection ROI
                ix1 = max(0.0, min(float(w), float(box[0])))
                iy1 = max(0.0, min(float(h), float(box[1])))
                ix2 = max(0.0, min(float(w), float(box[2])))
                iy2 = max(0.0, min(float(h), float(box[3])))
                bw = max(0.0, ix2 - ix1)
                bh = max(0.0, iy2 - iy1)
                bbox_pct = (bw * bh) / max(1.0, float(w * h)) * 100.0
                detected_str = f"YES ({len(results)} person)"
                print(
                    f"{time_str:<10} | {detected_str:<16} | {score:0.2f}    | {bbox_pct:5.1f}% ROI      | {infer_ms:5.1f} ms   | {mem_mb:0.1f} MB"
                )
            else:
                print(
                    f"{time_str:<10} | {'NO':<16} | 0.00    | 0.0% ROI        | {infer_ms:5.1f} ms   | {mem_mb:0.1f} MB"
                )

            time.sleep(sample_interval)

    except KeyboardInterrupt:
        print("\n\n[!] User interrupted test (Ctrl+C). Terminating safely...")
    except Exception as exc:
        print(f"\n\n[!] Exception during prototype execution: {exc}")
    finally:
        cap.release()
        print("[!] Camera resource released.")
        print("=" * 72)
        print(" Prototype execution completed cleanly.")
        print("=" * 72)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MediaPipe Person Detection Prototype")
    parser.add_argument("--benchmark-only", action="store_true", help="Run synthetic benchmarks only without camera")
    parser.add_argument("--camera-index", type=int, default=0, help="Camera device index (default: 0)")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval in seconds (default: 1.0)")
    parser.add_argument("--score-threshold", type=float, default=0.50, help="Score threshold for detection (default: 0.50)")
    args = parser.parse_args()

    print("=" * 72)
    print(" SmartLab Guardian - Isolated Prototype: MediaPipe Person Detector")
    print("=" * 72)

    # 1. Safety Check
    from agent.app.core.config import AgentConfig
    config = AgentConfig.from_environment()
    print("\n[1] SAFETY GUARANTEES:")
    print(f"    SMARTLAB_SHUTDOWN_ENABLED           : {config.shutdown_enabled}")
    print(f"    SMARTLAB_SHUTDOWN_EXECUTION_ENABLED : {config.shutdown_execution_enabled}")
    print("    Shutdown Controller / Execution     : STRICTLY DECOUPLED / UNACCESSIBLE")
    print("    Image Frame Logging / Transmission  : STRICTLY ZERO (RAM-only)")
    print("    Facial Recognition / Biometrics     : ZERO (Class 'person' bounding box only)")

    if config.shutdown_enabled or config.shutdown_execution_enabled:
        print("\n[!] SAFETY ERROR: Shutdown is enabled in the current environment! Aborting.")
        return 1

    # 2. Model Checksum & Integrity
    model_path = REPO_ROOT / MODEL_RELATIVE_PATH
    print(f"\n[2] VERIFYING MODEL ARTIFACT: {model_path}")
    ok, hash_or_msg, file_size = verify_model_checksum(model_path)
    if not ok:
        print(f"[!] MODEL INTEGRITY FAILURE: {hash_or_msg}")
        return 1

    print(f"    File Size: {file_size:,} bytes")
    print(f"    SHA-256  : {hash_or_msg}")
    print("    Integrity: VERIFIED MATCH with authoritative OpenCV Zoo release")

    # 3. Model Loading
    print("\n[3] LOADING MODEL (CPU INFERENCE)...")
    try:
        detector = MPPersonDet(str(model_path), scoreThreshold=args.score_threshold, nmsThreshold=0.3)
        detector.setBackendAndTarget(cv.dnn.DNN_BACKEND_OPENCV, cv.dnn.DNN_TARGET_CPU)
        print("    Model successfully loaded into cv2.dnn engine.")
    except Exception as e:
        print(f"[!] Failed to load model into cv2.dnn: {e}")
        return 1

    # 4. Synthetic Pre-flight Benchmark
    bench_results = run_synthetic_benchmark(detector)

    if args.benchmark_only:
        print("\n[+] Benchmark-only completed. Exiting without opening webcam.")
        return 0

    # 5. Live Webcam Prototype Loop
    return run_live_prototype(detector, camera_index=args.camera_index, sample_interval=args.interval)


if __name__ == "__main__":
    sys.exit(main())
