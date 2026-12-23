"""AI service test suite."""

import pytest
from fastapi.testclient import TestClient

from api import (
    BENCHMARK_REPORT_PATH,
    CHAMPION_METADATA_PATH,
    CHAMPION_MODEL_PATH,
    CLASS_NAMES_PATH,
    RESULTS_DIR,
    app,
)

pytestmark = pytest.mark.skipif(
    not CHAMPION_MODEL_PATH.exists(),
    reason="Champion artefacts are missing. Run `pipenv run python train.py --smoke` first.",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def test_health_reports_ready_artifacts(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["model_artifact_present"] is True
    assert payload["class_names_present"] is True
    assert payload["benchmark_report_present"] is True
    assert payload["champion_model"]


def test_synthetic_image_inference(client: TestClient) -> None:
    import io

    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(2026)
    pixels = rng.integers(0, 256, size=(224, 224, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(pixels, mode="RGB").save(buffer, format="PNG")
    buffer.seek(0)

    response = client.post(
        "/predict",
        files={"file": ("synthetic.png", buffer.getvalue(), "image/png")},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == {
        "food",
        "confidence",
        "champion_model",
        "image_size",
        "top_predictions",
        "all_predictions",
        "known",
        "decision",
        "confidence_threshold",
        "margin_threshold",
        "min_match_confidence",
        "min_match_margin",
        "message",
    }
    assert payload["decision"] in {"known", "best_match", "unknown"}
    assert payload["known"] == (payload["decision"] == "known")
    assert payload["food"] == payload["top_predictions"][0]["food"]
    assert isinstance(payload["food"], str) and payload["food"]
    assert 0.0 <= payload["confidence"] <= 1.0
    assert payload["image_size"] == 128
    assert len(payload["top_predictions"]) == 5
    confidences = [item["confidence"] for item in payload["top_predictions"]]
    assert confidences == sorted(confidences, reverse=True)

    # Every trained class must be visible in the ranked result.
    import json

    trained_classes = json.loads(CLASS_NAMES_PATH.read_text(encoding="utf-8"))
    all_confidences = [item["confidence"] for item in payload["all_predictions"]]
    assert len(all_confidences) == len(trained_classes)
    assert all_confidences == sorted(all_confidences, reverse=True)
    assert {item["food"] for item in payload["all_predictions"]} == set(trained_classes)


def test_classes_exposes_calibrated_thresholds(client: TestClient) -> None:
    response = client.get("/classes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == len(payload["classes"])
    assert 0 < payload["confidence_threshold"] < 1
    assert 0 <= payload["margin_threshold"] < 1
    assert 0 <= payload["min_match_confidence"] < payload["confidence_threshold"]


def test_invalid_upload_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/predict",
        files={"file": ("notes.txt", b"this is not an image", "text/plain")},
    )
    assert response.status_code == 415

    response = client.post(
        "/predict",
        files={"file": ("broken.png", b"definitely-not-a-png", "image/png")},
    )
    assert response.status_code == 400


def test_metrics_returns_report_and_chart_urls(client: TestClient) -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    payload = response.json()
    assert "report" in payload
    assert set(payload["charts"]) == {
        "model_comparison",
        "training_history",
        "confusion_matrix",
        "roc_auc_curves",
    }
    assert set(payload["tables"]) == {
        "model_comparison_csv",
        "confusion_matrix_csv",
        "per_class_metrics_csv",
    }
    algorithms = payload["report"]["algorithms"]
    assert algorithms
    assert payload["report"]["champion"]["key"] in algorithms
    assert payload["report"]["champion"]["key"] in payload["report"]["algorithms"]


def test_result_artifacts_exist_and_are_non_empty() -> None:
    expected = [
        RESULTS_DIR / "model_comparison.png",
        RESULTS_DIR / "training_history.png",
        RESULTS_DIR / "confusion_matrix.png",
        RESULTS_DIR / "roc_auc_curves.png",
        BENCHMARK_REPORT_PATH,
        RESULTS_DIR / "model_comparison.csv",
        RESULTS_DIR / "confusion_matrix.csv",
        RESULTS_DIR / "per_class_metrics.csv",
        CHAMPION_METADATA_PATH,
        CLASS_NAMES_PATH,
        CHAMPION_MODEL_PATH,
    ]
    for path in expected:
        assert path.exists(), f"Missing artifact: {path}"
        assert path.stat().st_size > 0, f"Empty artifact: {path}"


def test_numeric_csv_tables_are_served(client: TestClient) -> None:
    response = client.get("/results/model_comparison.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    header = response.text.splitlines()[0]
    assert header.startswith("key,algorithm,champion")
    assert "test_f1_macro" in header
    assert len(response.text.splitlines()) >= 2  # header + at least the champion

    confusion = client.get("/results/confusion_matrix.csv")
    assert confusion.status_code == 200
    assert confusion.text.splitlines()[0].startswith("true_label")

    per_class = client.get("/results/per_class_metrics.csv")
    assert per_class.status_code == 200
    assert per_class.text.splitlines()[0] == "class,precision,recall,f1_score,support"


def test_static_charts_are_served(client: TestClient) -> None:
    for filename in (
        "model_comparison.png",
        "training_history.png",
        "confusion_matrix.png",
        "roc_auc_curves.png",
    ):
        response = client.get(f"/results/{filename}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/png")
        assert len(response.content) > 1000
