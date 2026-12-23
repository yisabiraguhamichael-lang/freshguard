"""Report how many food classes the champion model actually recognises.

This is the concrete check for the "only banana works" complaint. It reads the
 artefacts produced by train.py and prints a short, honest summary:

  * how many classes have test support,
  * how many classes the model ever predicts correctly (recall > 0),
  * how many classes appear at all in its top prediction,
  * accuracy / macro-F1 from the champion metadata.

Usage:
    python scripts\\verify_recognition.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "ai_service" / "results"
MODELS = ROOT / "ai_service" / "models"


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def number(row: dict[str, str], key: str) -> float:
    try:
        return float(row.get(key, 0) or 0)
    except ValueError:
        return 0.0


def main() -> int:
    metrics_path = RESULTS / "per_class_metrics.csv"
    if not metrics_path.exists():
        print(f"[ERROR] Missing {metrics_path}. Run train-full.cmd first.")
        return 1

    rows = [
        r
        for r in load_csv(metrics_path)
        if r.get("class") not in {"macro avg", "weighted avg"}
    ]
    supported = [r for r in rows if number(r, "support") > 0]
    recognised = [r for r in rows if number(r, "recall") > 0]
    predicted = [r for r in rows if number(r, "precision") > 0]
    with_f1 = [r for r in rows if number(r, "f1_score") > 0]

    print("Champion recognition summary")
    print("-" * 40)
    print(f"  classes in dataset        : {len(rows)}")
    print(f"  classes with test images  : {len(supported)}")
    print(f"  classes ever recognised   : {len(recognised)}  (recall > 0)")
    print(f"  classes ever predicted    : {len(predicted)}  (precision > 0)")
    print(f"  classes with useful F1    : {len(with_f1)}")

    metadata_path = MODELS / "champion_metadata.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        test = metadata.get("test_metrics", metadata.get("metrics", {}))
        if isinstance(test, dict):
            accuracy = test.get("accuracy")
            f1 = test.get("f1_macro")
            if accuracy is not None:
                print(f"  test accuracy             : {float(accuracy):.4f}")
            if f1 is not None:
                print(f"  test macro-F1             : {float(f1):.4f}")
        print(f"  champion                  : {metadata.get('champion_model', '?')}")
        print(f"  input size                : {metadata.get('image_size', '?')}")
        print(f"  smoke run                 : {metadata.get('smoke_run', '?')}")

    print()
    best = sorted(
        rows,
        key=lambda r: (number(r, "f1_score"), number(r, "recall")),
        reverse=True,
    )
    print("  Best recognised classes (class / recall / support):")
    for row in best[:8]:
        print(
            f"    {row.get('class', '?'):<20} "
            f"{number(row, 'recall'):5.2f}   {int(number(row, 'support'))}"
        )

    never = [r.get("class", "?") for r in rows if number(r, "recall") == 0]
    if never:
        print()
        print(f"  Still never correct ({len(never)}): {', '.join(never)}")

    print()
    if len(recognised) <= 10:
        print("  RESULT: weak coverage - still close to 'only a few classes' behaviour.")
        return 2
    print(f"  RESULT: {len(recognised)} of {len(rows)} classes are recognised. ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
