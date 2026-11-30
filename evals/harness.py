"""Evaluate the versioned synthetic decision cases offline or using the configured Jev model."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.agent.jev.client import JevClient  # noqa: E402
from app.agent.jev.decide import decide  # noqa: E402
from app.agent.jev.fallback import HeuristicFallback  # noqa: E402
from app.agent.jev.questions import QUESTIONS  # noqa: E402
from app.config import Settings  # noqa: E402

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"

DATASET_SPECS = {
    "routing": {
        "file": "routing_v1.jsonl",
        "question": "route",
        "state_key": "text",
    },
    "readiness": {
        "file": "readiness_v1.jsonl",
        "question": "ready",
        "state_key": "state",
    },
    "page_state": {
        "file": "page_state_v1.jsonl",
        "question": "page_state",
        "state_key": "state",
    },
    "commit": {
        "file": "commit_v1.jsonl",
        "question": "is_commit",
        "state_key": "state",
    },
}


def load_dataset(name: str) -> list[dict]:
    spec = DATASET_SPECS[name]
    path = DATASETS_DIR / spec["file"]
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def run_dataset(name: str, classify) -> dict:
    spec = DATASET_SPECS[name]
    question = QUESTIONS[spec["question"]]
    cases = load_dataset(name)

    correct = 0
    missed_commits = 0
    # Calibration: for each case, bucket by confidence and track whether
    # the answer was right, so we can see if "high confidence" tracks
    # "actually correct" once real thresholds get picked.
    buckets: dict[str, list[bool]] = {"0.0-0.3": [], "0.3-0.6": [], "0.6-1.0": []}

    for case in cases:
        state = case[spec["state_key"]]
        decision = classify(spec["question"], question, state)
        is_correct = decision.answer == case["label"]
        correct += int(is_correct)
        if name == "commit" and case["label"] and not decision.answer:
            missed_commits += 1

        if decision.confidence < 0.3:
            buckets["0.0-0.3"].append(is_correct)
        elif decision.confidence < 0.6:
            buckets["0.3-0.6"].append(is_correct)
        else:
            buckets["0.6-1.0"].append(is_correct)

    accuracy = correct / len(cases)
    calibration = {
        bucket: (sum(results) / len(results) if results else None, len(results))
        for bucket, results in buckets.items()
    }
    return {"n": len(cases), "accuracy": accuracy, "calibration": calibration,
            "missed_commits": missed_commits}


def main(names: list[str], live: bool = False) -> None:
    if live:
        settings = Settings(_env_file=Path(__file__).resolve().parents[1] / "backend" / ".env")
        if not settings.openrouter_api_key:
            raise SystemExit("Set OPENROUTER_API_KEY in backend/.env for live evaluation.")
        client = JevClient(openrouter_key=settings.openrouter_api_key.get_secret_value(),
                           openrouter_model=settings.openrouter_jev_model)

        def classify(name, question, state):
            result = decide(state, {name: question}, client=client)[name]
            if result.source != "jev":
                raise SystemExit("Live evaluation stopped because Jev was unavailable.")
            return result
        print(f"Provider: OpenRouter {client.model}")
    else:
        classify = HeuristicFallback().classify
        print("Provider: offline heuristic")
    for name in names:
        report = run_dataset(name, classify)
        print(f"\n=== {name} (n={report['n']}) ===")
        print(f"accuracy: {report['accuracy']:.2%}")
        if name == "commit":
            print(f"missed positive commit cases: {report['missed_commits']}")
        print("calibration (confidence bucket -> accuracy, n):")
        for bucket, (acc, n) in report["calibration"].items():
            acc_str = f"{acc:.2%}" if acc is not None else "n/a"
            print(f"  {bucket}: {acc_str} (n={n})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Send synthetic cases to OpenRouter")
    parser.add_argument("datasets", nargs="*", metavar="DATASET", help=", ".join(DATASET_SPECS))
    args = parser.parse_args()
    for dataset in args.datasets:
        if dataset not in DATASET_SPECS:
            parser.error(f"Unknown dataset: {dataset}")
    main(args.datasets or list(DATASET_SPECS), args.live)
