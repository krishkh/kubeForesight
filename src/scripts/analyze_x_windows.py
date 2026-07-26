"""Analyze rolling x-window alert confirmation over saved predictions."""

import argparse

import pandas as pd

from modules.x_window_evaluation import (
    analyze_x_windows,
    write_x_window_reports,
)


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--predictions",
        default="artifacts/reports/predictions.csv",
    )
    parser.add_argument("--x", nargs="+", type=int, default=[2, 3, 4])
    parser.add_argument("--stride-seconds", type=int, default=30)
    parser.add_argument(
        "--output-dir", default="artifacts/reports/x_window"
    )
    args = parser.parse_args(argv)
    if any(value < 2 for value in args.x):
        parser.error("--x values must all be at least 2")
    if args.stride_seconds <= 0:
        parser.error("--stride-seconds must be positive")
    return args


def main():
    args = parse_args()
    predictions = pd.read_csv(args.predictions, low_memory=False)
    result = analyze_x_windows(
        predictions,
        x_values=args.x,
        stride_seconds=args.stride_seconds,
    )
    write_x_window_reports(result, args.output_dir)
    print(
        f"Wrote x-window analysis for x={sorted(set(args.x))} "
        f"to {args.output_dir}"
    )
    print(result["summary"].to_string(index=False))


if __name__ == "__main__":
    main()
