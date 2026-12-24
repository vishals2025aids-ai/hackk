import argparse
from datetime import UTC, datetime
from pathlib import Path

from evaluation.reporting import build_rag_comparison, load_summary, write_comparison


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare measured RAG OFF and RAG ON runs")
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("evaluation/results"))
    arguments = parser.parse_args()
    comparison = build_rag_comparison(
        load_summary(arguments.first),
        load_summary(arguments.second),
    )
    destination = arguments.output_dir / datetime.now(UTC).strftime("comparison_%Y%m%dT%H%M%SZ")
    write_comparison(destination, comparison)
    print(f"Comparison written to {destination}")


if __name__ == "__main__":
    main()
