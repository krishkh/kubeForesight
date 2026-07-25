"""Build labeled 60-second feature windows from synthetic CSV streams."""

import argparse
from pathlib import Path

from modules.data_loading import load_synthetic_streams
from modules.features import build_feature_table


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="public/dataset/synthetic")
    parser.add_argument("--output", default="artifacts/window_features.csv")
    parser.add_argument("--window-seconds", type=int, default=60)
    parser.add_argument("--stride-seconds", type=int, default=30)
    parser.add_argument("--normal-buffer-seconds", type=int, default=120)
    return parser.parse_args(argv)


def main():
    args = parse_args()
    streams = load_synthetic_streams(args.data_dir)
    features = build_feature_table(
        streams,
        window_seconds=args.window_seconds,
        stride_seconds=args.stride_seconds,
        normal_buffer_s=args.normal_buffer_seconds,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    features.to_csv(output, index=False)
    print(f"Wrote {len(features):,} labeled feature windows to {output}")
    print(features["label"].value_counts().to_string())


if __name__ == "__main__":
    main()
