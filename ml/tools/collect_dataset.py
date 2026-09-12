from __future__ import annotations

import argparse
from pathlib import Path

from ml.data.collector import CollectionConfig, DatasetCollector


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect a real production-safe workstation-state dataset")
    parser.add_argument("--label", required=True, choices=["ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED"])
    parser.add_argument("--duration", type=int, default=60, help="Collection duration in seconds")
    parser.add_argument("--interval", type=int, default=5, help="Sampling interval in seconds")
    parser.add_argument("--sessions", type=int, default=1, help="Number of independent sessions to collect for this label")
    parser.add_argument("--device-id", default="local-device")
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--feature-schema-version", default="v1")
    parser.add_argument("--output", default="ml/data/raw")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    collector = DatasetCollector(
        device_id=args.device_id,
        dataset_version=args.dataset_version,
        feature_schema_version=args.feature_schema_version,
    )
    collection_path = Path(args.output) / f"{args.label.lower()}_{args.dataset_version}.csv"
    rows: list[dict[str, object]] = []
    for session_index in range(args.sessions):
        session_rows = collector.collect_for_duration(
            args.label,
            duration_seconds=args.duration,
            interval_seconds=args.interval,
            output_path=None,
        )
        rows.extend(session_rows)
    if rows:
        collector.write_csv(rows, collection_path)
    print(f"Collected {len(rows)} samples for {args.label} across {args.sessions} independent sessions to {collection_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
