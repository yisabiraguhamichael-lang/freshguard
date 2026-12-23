"""Measure prediction confidence on held-out images through a running /predict.

This calibration probe deliberately uses HTTP instead of importing TensorFlow:
on small hosts a second TensorFlow process exhausts the Windows page file.

Usage (with the AI service already running):

    python calibrate_probe.py

Set FRESHGUARD_AI_URL to point at a non-default service URL.
"""

import json
import os
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = Path(
    os.getenv("FRESHGUARD_TEST_DIR", str(PROJECT_ROOT / "backend" / "dataset" / "test"))
)
URL = os.getenv("FRESHGUARD_AI_URL", "http://127.0.0.1:8001/predict")
RESULTS_PATH = Path(__file__).resolve().parent / "results" / "calibration_probe.json"


def post_image(path: Path) -> dict:
    boundary = "----freshguard-calibration"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        URL,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    index = (len(ordered) - 1) * p / 100
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def main() -> None:
    rows: list[dict] = []
    failures: list[dict] = []
    extensions = ("*.jpg", "*.jpeg", "*.png", "*.bmp", "*.webp")
    paths = sorted(path for pattern in extensions for path in TEST_DIR.glob(f"*/{pattern}"))
    for number, path in enumerate(paths, 1):
        payload = None
        for attempt in (1, 2):
            try:
                payload = post_image(path)
                break
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
                detail = exc.read().decode()[:300] if isinstance(exc, urllib.error.HTTPError) else str(exc)
                if attempt == 2:
                    failures.append({"path": str(path), "error": detail})
                else:
                    time.sleep(2)
        if payload is None:
            continue
        top = payload["top_predictions"][0]
        runner_up = payload["top_predictions"][1]
        rows.append(
            {
                "true": path.parent.name,
                "pred": top["food"],
                "top": round(top["confidence"], 6),
                "margin": round(top["confidence"] - runner_up["confidence"], 6),
                "correct": top["food"] == path.parent.name,
            }
        )
        print(f"[{number}/{len(paths)}] {path.parent.name}: {top['food']} {top['confidence']:.4f}", flush=True)

    tops = [row["top"] for row in rows]
    margins = [row["margin"] for row in rows]
    correct_rows = [row for row in rows if row["correct"]]
    wrong_rows = [row for row in rows if not row["correct"]]
    correct_tops = [row["top"] for row in correct_rows]
    wrong_tops = [row["top"] for row in wrong_rows]
    correct_margins = [row["margin"] for row in correct_rows]
    wrong_margins = [row["margin"] for row in wrong_rows]
    summary = {
        "n": len(rows),
        "failures": failures,
        "accuracy": round(len(correct_rows) / len(rows), 4) if rows else 0,
        "top_min": min(tops) if tops else 0,
        "top_p10": percentile(tops, 10) if tops else 0,
        "top_p25": percentile(tops, 25) if tops else 0,
        "top_median": statistics.median(tops) if tops else 0,
        "top_p75": percentile(tops, 75) if tops else 0,
        "top_p90": percentile(tops, 90) if tops else 0,
        "top_max": max(tops) if tops else 0,
        "margin_min": min(margins) if margins else 0,
        "margin_p10": percentile(margins, 10) if margins else 0,
        "margin_p25": percentile(margins, 25) if margins else 0,
        "margin_median": statistics.median(margins) if margins else 0,
        "correct_n": len(correct_rows),
        "correct_top_p10": percentile(correct_tops, 10) if correct_tops else 0,
        "correct_top_p25": percentile(correct_tops, 25) if correct_tops else 0,
        "correct_top_median": statistics.median(correct_tops) if correct_tops else 0,
        "correct_margin_p10": percentile(correct_margins, 10) if correct_margins else 0,
        "correct_margin_p25": percentile(correct_margins, 25) if correct_margins else 0,
        "wrong_n": len(wrong_rows),
        "wrong_top_p10": percentile(wrong_tops, 10) if wrong_tops else 0,
        "wrong_top_p25": percentile(wrong_tops, 25) if wrong_tops else 0,
        "wrong_top_median": statistics.median(wrong_tops) if wrong_tops else 0,
        "wrong_top_p75": percentile(wrong_tops, 75) if wrong_tops else 0,
        "wrong_margin_p25": percentile(wrong_margins, 25) if wrong_margins else 0,
        "wrong_margin_median": statistics.median(wrong_margins) if wrong_margins else 0,
    }

    # A "known" verdict should be both confident and clearly separated. Sweep
    # the two knobs together so the chosen pair is backed by measured precision
    # and coverage on real held-out images, not a generic softmax cutoff.
    sweep: list[dict[str, float | int | None]] = []
    for confidence in (0.5, 0.7, 0.8, 0.9, 0.95, 0.98):
        for margin in (0.1, 0.2, 0.4, 0.6, 0.8):
            known = [
                row
                for row in rows
                if row["top"] >= confidence and row["margin"] >= margin
            ]
            sweep.append(
                {
                    "confidence": confidence,
                    "margin": margin,
                    "known_n": len(known),
                    "coverage": round(len(known) / len(rows), 4) if rows else 0,
                    "known_accuracy": (
                        round(sum(row["correct"] for row in known) / len(known), 4)
                        if known
                        else None
                    ),
                    "known_wrong": sum(not row["correct"] for row in known),
                }
            )

    print("SUMMARY")
    print(json.dumps(summary, indent=2))
    print("THRESHOLD SWEEP (highest precision with at least 30% coverage)")
    ranked = [
        row
        for row in sweep
        if row["coverage"] >= 0.3 and row["known_accuracy"] is not None
    ]
    ranked.sort(key=lambda row: (row["known_accuracy"], row["coverage"]), reverse=True)
    for row in ranked[:10]:
        print(
            f"  conf>={row['confidence']:.2f} margin>={row['margin']:.2f} "
            f"coverage={row['coverage']:.1%} accuracy={row['known_accuracy']:.1%} "
            f"wrong={row['known_wrong']}"
        )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(
        json.dumps({"summary": summary, "rows": rows, "threshold_sweep": sweep}, indent=2),
        encoding="utf-8",
    )
    print(f"Saved detailed calibration data to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
