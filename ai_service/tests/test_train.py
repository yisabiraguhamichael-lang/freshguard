"""Tests for training data discovery and hashing."""

import hashlib

import numpy as np

from train import (
    DEFAULT_DATASET_DIR,
    IMAGE_EXTENSIONS,
    _sha1,
    build_parser,
    evaluate_predictions,
)


def test_training_defaults_to_prepared_train_folder() -> None:
    args = build_parser().parse_args([])

    assert args.dataset_dir == DEFAULT_DATASET_DIR
    assert DEFAULT_DATASET_DIR.parts[-2:] == (".dataset_resized", "train")


def test_training_accepts_jfif_images() -> None:
    assert ".jfif" in IMAGE_EXTENSIONS


def test_sha1_reads_files_in_bounded_chunks(tmp_path) -> None:
    image = tmp_path / "image.jpg"
    content = bytes(range(256)) * 1024
    image.write_bytes(content)

    assert _sha1(image, chunk_size=1024) == hashlib.sha1(content).hexdigest()


def test_evaluation_keeps_metrics_for_classes_missing_from_a_split() -> None:
    metrics = evaluate_predictions(
        np.array([0, 1]),
        np.array([[0.9, 0.1, 0.0], [0.1, 0.9, 0.0]]),
        ["apple", "banana", "fish"],
        loss=0.1,
    )

    assert metrics["classification_report"]["fish"]["support"] == 0.0
