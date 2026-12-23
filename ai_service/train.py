"""
Five-algorithm food-image benchmark, champion selection and reporting.

This script reads the existing image dataset, builds a deterministic stratified
70/15/15 train/validation/test split, trains five independent computer-vision
models on exactly the same data, evaluates all of them on the held-out test set,
selects the best model by test macro-F1 (accuracy as tie-breaker), and writes the
champion artefacts and high-resolution analysis charts.

Algorithms
----------
1. Custom Deep CNN (from scratch)
2. MobileNetV2 (ImageNet transfer learning)
3. ResNet50 (ImageNet transfer learning)
4. EfficientNetB0 (ImageNet transfer learning)
5. DenseNet121 (ImageNet transfer learning)

Typical usage
-------------
    pipenv run python train.py
    pipenv run python train.py --smoke
    pipenv run python train.py --epochs 12 --batch-size 16

Configuration is intentionally explicit through CLI flags or environment
variables. No .env file is used.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import sys
import time
from typing import Any, Callable, Iterable, Sequence

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "1")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import seaborn as sns
import tensorflow as tf
from PIL import Image, UnidentifiedImageError
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
    roc_curve,
)
from sklearn.preprocessing import label_binarize
from tensorflow import keras
from tensorflow.keras import applications, layers

# ---------------------------------------------------------------------------
# Project paths and constants
# ---------------------------------------------------------------------------
AI_SERVICE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_DIR = AI_SERVICE_DIR / ".dataset_resized" / "train"
DEFAULT_MODEL_DIR = AI_SERVICE_DIR / "models"
DEFAULT_RESULTS_DIR = AI_SERVICE_DIR / "results"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".jfif"}
SPLIT_ALIASES = {
    "train": {"train", "training"},
    "validation": {"validation", "valid", "val"},
    "test": {"test", "testing"},
}

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "custom_cnn": {
        "display_name": "Custom Deep CNN",
        "transfer_learning": False,
    },
    "mobilenet_v2": {
        "display_name": "MobileNetV2",
        "transfer_learning": True,
    },
    "resnet50": {
        "display_name": "ResNet50",
        "transfer_learning": True,
    },
    "efficientnetb0": {
        "display_name": "EfficientNetB0",
        "transfer_learning": True,
    },
    "densenet121": {
        "display_name": "DenseNet121",
        "transfer_learning": True,
    },
}

CHART_FILES = {
    "model_comparison": "model_comparison.png",
    "training_history": "training_history.png",
    "confusion_matrix": "confusion_matrix.png",
    "roc_auc_curves": "roc_auc_curves.png",
}
REPORT_FILE = "benchmark_report.json"
MARKDOWN_REPORT_FILE = "benchmark_report.md"
MODEL_COMPARISON_CSV = "model_comparison.csv"
CONFUSION_MATRIX_CSV = "confusion_matrix.csv"
PER_CLASS_METRICS_CSV = "per_class_metrics.csv"
CLASS_NAMES_FILE = "class_names.json"
CHAMPION_MODEL_FILE = "champion_model.keras"
CHAMPION_METADATA_FILE = "champion_metadata.json"

AUTOTUNE = tf.data.AUTOTUNE
# Bound concurrent image decodes: even with the pre-resized dataset, letting
# AUTOTUNE decode many files at once can exhaust the page file on 2-core hosts.
DECODE_PARALLEL_CALLS = 1

sns.set_theme(style="whitegrid", context="notebook")


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------
def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def seed_everything(seed: int) -> None:
    """Seed Python, NumPy and TensorFlow for reproducible experiment runs."""
    random.seed(seed)
    np.random.seed(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)
    tf.keras.utils.set_random_seed(seed)


def json_safe(value: Any) -> Any:
    """Recursively convert NumPy scalars/arrays and non-finite floats to JSON."""
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return [json_safe(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    return value


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(json_safe(payload), handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def human_duration(seconds: float) -> str:
    minutes, remainder = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {remainder}s"
    if minutes:
        return f"{minutes}m {remainder}s"
    return f"{remainder}s"


# ---------------------------------------------------------------------------
# Dataset discovery and deterministic splitting
# ---------------------------------------------------------------------------
def _images_below(directory: Path) -> list[Path]:
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def _detect_split_directories(root: Path) -> dict[str, Path]:
    detected: dict[str, Path] = {}
    for child in root.iterdir():
        if not child.is_dir():
            continue
        lowered = child.name.lower()
        for logical_name, aliases in SPLIT_ALIASES.items():
            if lowered in aliases:
                detected[logical_name] = child
    return detected


def _valid_image(path: Path) -> bool:
    """Cheaply validate that a file is a decodable image."""
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
        return True
    except (UnidentifiedImageError, OSError, ValueError):
        return False


def _sha1(path: Path, chunk_size: int = 64 * 1024) -> str:
    digest = hashlib.sha1()
    buffer = bytearray(chunk_size)
    view = memoryview(buffer)
    with path.open("rb") as handle:
        while bytes_read := handle.readinto(buffer):
            digest.update(view[:bytes_read])
    return digest.hexdigest()


def collect_samples(
    root: Path,
    *,
    validate_images: bool,
    deduplicate: bool,
    include_classes: set[str] | None = None,
) -> tuple[list[str], list[tuple[str, Path, str]], dict[str, Any]]:
    """
    Discover images and labels from either layout:

    * root/train/<class>/**/*.jpg + root/validation/... + root/test/...
    * root/<class>/**/*.jpg (single unsplit collection)

    Class subdirectories may contain arbitrary nested folders. Corrupt images
    and exact duplicate files inside the same class are skipped and reported.
    """
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Dataset directory does not exist: {root}")

    included_folds = (
        {name.casefold() for name in include_classes}
        if include_classes is not None
        else None
    )

    def is_included(class_directory: Path) -> bool:
        return (
            included_folds is None
            or class_directory.name.casefold() in included_folds
        )

    split_directories = _detect_split_directories(root)
    raw: list[tuple[str, Path, str]] = []
    unsupported: list[str] = []

    if split_directories:
        for logical_split, directory in split_directories.items():
            for class_directory in sorted(
                child
                for child in directory.iterdir()
                if child.is_dir() and is_included(child)
            ):
                for image_path in _images_below(class_directory):
                    raw.append((class_directory.name, image_path, logical_split))
    else:
        class_directories = [
            child
            for child in sorted(root.iterdir())
            if child.is_dir() and is_included(child) and _images_below(child)
        ]
        if not class_directories:
            raise ValueError(
                f"No class folders containing images were found below {root}."
            )
        for class_directory in class_directories:
            for image_path in _images_below(class_directory):
                raw.append((class_directory.name, image_path, "unsplit"))

    if not raw:
        raise ValueError(f"No supported image files were found below {root}.")

    class_lookup: dict[str, str] = {}
    for class_name, _, _ in raw:
        class_lookup.setdefault(class_name.casefold(), class_name)
    classes = sorted(class_lookup.values(), key=str.casefold)
    canonical_by_fold = {name.casefold(): name for name in classes}

    valid: list[tuple[str, Path, str]] = []
    corrupt = 0
    for class_name, path, split_name in raw:
        canonical_class = canonical_by_fold[class_name.casefold()]
        if validate_images and not _valid_image(path):
            corrupt += 1
            if len(unsupported) < 10:
                unsupported.append(str(path))
            continue
        valid.append((canonical_class, path, split_name))

    duplicates = 0
    if deduplicate:
        # De-duplicate by image bytes alone. Including the class in the key kept
        # 17 byte-identical images under two labels (corn/sweetcorn,
        # potato/sweetpotato, bell pepper/capsicum, chilli pepper/jalepeno),
        # which is label noise for the exact pairs the model confuses.
        seen: set[str] = set()
        deduplicated: list[tuple[str, Path, str]] = []
        for class_name, path, split_name in valid:
            key = _sha1(path)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            deduplicated.append((class_name, path, split_name))
        valid = deduplicated

    if len(classes) < 2:
        raise ValueError("At least two food classes are required for classification.")
    if not valid:
        raise ValueError("No valid images remain after validation and de-duplication.")

    class_counts = Counter(sample[0] for sample in valid)
    metadata = {
        "root": str(root.resolve()),
        "layout": "pre_split" if split_directories else "unsplit",
        "detected_splits": {
            key: str(value.resolve()) for key, value in split_directories.items()
        },
        "classes": classes,
        "class_count": len(classes),
        "valid_images": len(valid),
        "skipped_corrupt_images": corrupt,
        "skipped_duplicate_images": duplicates,
        "sample_corrupt_paths": unsupported,
        "class_counts": dict(sorted(class_counts.items(), key=lambda item: item[0].casefold())),
    }
    return classes, valid, metadata


def cap_samples_per_class(
    samples: list[tuple[str, Path, str]],
    cap: int | None,
    seed: int,
) -> list[tuple[str, Path, str]]:
    """Deterministically cap class sizes, useful for quick smoke benchmarks."""
    if not cap:
        return samples

    grouped: dict[str, list[tuple[str, Path, str]]] = defaultdict(list)
    for sample in samples:
        grouped[sample[0]].append(sample)

    rng = random.Random(seed)
    capped: list[tuple[str, Path, str]] = []
    for class_name in sorted(grouped, key=str.casefold):
        class_samples = sorted(grouped[class_name], key=lambda item: str(item[1]))
        rng.shuffle(class_samples)
        capped.extend(class_samples[:cap])
    return capped


def use_provided_splits(
    classes: list[str],
    samples: list[tuple[str, Path, str]],
) -> tuple[dict[str, list[str]], dict[str, list[int]], dict[str, Any]]:
    """Use an existing train/validation/test layout without reshuffling."""
    class_to_index = {name: index for index, name in enumerate(classes)}
    split_paths: dict[str, list[str]] = {"train": [], "validation": [], "test": []}
    split_labels: dict[str, list[int]] = {"train": [], "validation": [], "test": []}

    skipped = 0
    for class_name, path, split_name in samples:
        if split_name not in split_labels:
            skipped += 1
            continue
        split_paths[split_name].append(str(path.resolve()))
        split_labels[split_name].append(class_to_index[class_name])

    for split_name in split_labels:
        if not split_labels[split_name]:
            raise ValueError(
                f"The provided '{split_name}' split is empty. Run without "
                "--use-provided-splits to create a 70/15/15 split."
            )

    absent_classes = {
        split_name: sorted(
            {
                classes[label]
                for label in range(len(classes))
                if label not in set(split_labels[split_name])
            }
        )
        for split_name in split_labels
    }
    if any(absent_classes.values()):
        raise ValueError(
            "Every class must appear in every provided split. Missing classes: "
            f"{absent_classes}. Run without --use-provided-splits."
        )

    info = {
        "mode": "provided",
        "counts": {name: len(values) for name, values in split_labels.items()},
        "skipped_unsplit_samples": skipped,
        "class_distribution": {
            split_name: dict(Counter(labels)) for split_name, labels in split_labels.items()
        },
    }
    return split_paths, split_labels, info


def make_stratified_split(
    classes: list[str],
    samples: list[tuple[str, Path, str]],
    *,
    validation_fraction: float,
    test_fraction: float,
    seed: int,
) -> tuple[dict[str, list[str]], dict[str, list[int]], dict[str, Any]]:
    """Create a deterministic, class-stratified 70/15/15 style split."""
    if not 0 < validation_fraction < 0.5:
        raise ValueError("Validation fraction must be between 0 and 0.5.")
    if not 0 < test_fraction < 0.5:
        raise ValueError("Test fraction must be between 0 and 0.5.")
    if validation_fraction + test_fraction >= 0.8:
        raise ValueError("Validation + test fractions must leave a meaningful train set.")

    class_to_index = {name: index for index, name in enumerate(classes)}
    grouped: dict[str, list[Path]] = defaultdict(list)
    for class_name, path, _ in samples:
        grouped[class_name].append(path)

    rng = random.Random(seed)
    split_paths: dict[str, list[str]] = {"train": [], "validation": [], "test": []}
    split_labels: dict[str, list[int]] = {"train": [], "validation": [], "test": []}

    for class_name in sorted(grouped, key=str.casefold):
        class_paths = sorted(grouped[class_name], key=str)
        rng.shuffle(class_paths)
        count = len(class_paths)
        if count < 3:
            raise ValueError(
                f"Class '{class_name}' has only {count} images. At least 3 are "
                "required for a stratified train/validation/test split."
            )

        n_test = max(1, int(round(count * test_fraction)))
        n_validation = max(1, int(round(count * validation_fraction)))
        while n_test + n_validation >= count:
            if n_test >= n_validation and n_test > 1:
                n_test -= 1
            elif n_validation > 1:
                n_validation -= 1
            else:
                break
        n_train = count - n_test - n_validation
        if n_train < 1:
            raise ValueError(f"Class '{class_name}' cannot produce a non-empty train set.")

        label = class_to_index[class_name]
        assigned = {
            "train": class_paths[:n_train],
            "validation": class_paths[n_train : n_train + n_validation],
            "test": class_paths[n_train + n_validation :],
        }
        for split_name, paths in assigned.items():
            split_paths[split_name].extend(str(path.resolve()) for path in paths)
            split_labels[split_name].extend([label] * len(paths))

    total = sum(len(values) for values in split_labels.values())
    info = {
        "mode": "stratified",
        "requested_validation_fraction": validation_fraction,
        "requested_test_fraction": test_fraction,
        "actual_counts": {
            name: len(values) for name, values in split_labels.items()
        },
        "actual_fractions": {
            name: round(len(values) / total, 4) for name, values in split_labels.items()
        },
        "class_distribution": {
            split_name: dict(Counter(labels)) for split_name, labels in split_labels.items()
        },
    }
    return split_paths, split_labels, info


def choose_splits(
    classes: list[str],
    samples: list[tuple[str, Path, str]],
    args: argparse.Namespace,
) -> tuple[dict[str, list[str]], dict[str, list[int]], dict[str, Any]]:
    if args.use_provided_splits:
        return use_provided_splits(classes, samples)
    return make_stratified_split(
        classes,
        samples,
        validation_fraction=args.validation_split,
        test_fraction=args.test_split,
        seed=args.seed,
    )


# ---------------------------------------------------------------------------
# tf.data pipelines
# ---------------------------------------------------------------------------
def preprocess_function(model_key: str) -> Callable[[tf.Tensor], tf.Tensor]:
    """Return the ImageNet-correct preprocessing function for a model."""
    if model_key == "custom_cnn":
        return lambda image: tf.cast(image, tf.float32) / 255.0
    if model_key == "mobilenet_v2":
        return applications.mobilenet_v2.preprocess_input
    if model_key == "resnet50":
        return applications.resnet50.preprocess_input
    if model_key == "efficientnetb0":
        return applications.efficientnet.preprocess_input
    if model_key == "densenet121":
        return applications.densenet.preprocess_input
    raise ValueError(f"Unknown model key: {model_key}")


def make_augmenter() -> keras.Sequential:
    """Geometric/colour augmentation applied only to the training split."""
    return keras.Sequential(
        [
            layers.RandomFlip("horizontal"),
            layers.RandomRotation(0.06, fill_mode="reflect"),
            layers.RandomZoom(height_factor=0.12, width_factor=0.12, fill_mode="reflect"),
            layers.RandomTranslation(0.08, 0.08, fill_mode="reflect"),
            layers.RandomContrast(0.08),
        ],
        name="food_augmentation",
    )


def make_dataset(
    paths: Sequence[str],
    labels: Sequence[int],
    *,
    model_key: str,
    image_size: int,
    batch_size: int,
    training: bool,
    seed: int,
) -> tf.data.Dataset:
    """Build a decoded, resized, augmented and model-specific dataset."""
    if len(paths) == 0:
        raise ValueError("Cannot build a dataset from zero images.")

    path_tensor = tf.constant([str(path) for path in paths], dtype=tf.string)
    label_tensor = tf.constant(list(labels), dtype=tf.int32)
    dataset = tf.data.Dataset.from_tensor_slices((path_tensor, label_tensor))

    if training:
        dataset = dataset.shuffle(
            buffer_size=max(1, min(len(paths), 4096)),
            seed=seed,
            reshuffle_each_iteration=True,
        )

    preprocess = preprocess_function(model_key)
    augmenter = make_augmenter() if training else None

    def decode(path: tf.Tensor, label: tf.Tensor):
        raw = tf.io.read_file(path)
        image = tf.io.decode_image(
            raw,
            channels=3,
            expand_animations=False,
            dtype=tf.uint8,
        )
        image.set_shape([None, None, 3])
        image = tf.image.resize(
            image,
            [image_size, image_size],
            method=tf.image.ResizeMethod.BILINEAR,
            antialias=True,
        )
        image = tf.cast(image, tf.float32)
        return image, label

    def augment(image: tf.Tensor, label: tf.Tensor):
        return augmenter(image, training=True), label

    def preprocess_sample(image: tf.Tensor, label: tf.Tensor):
        return preprocess(image), label

    dataset = dataset.map(decode, num_parallel_calls=DECODE_PARALLEL_CALLS)
    # A dataset can contain a file whose bytes become unreadable after collection
    # or preparation. Drop only that sample instead of aborting the full fit.
    dataset = dataset.ignore_errors()
    if training:
        dataset = dataset.map(augment, num_parallel_calls=DECODE_PARALLEL_CALLS)
    dataset = dataset.map(preprocess_sample, num_parallel_calls=DECODE_PARALLEL_CALLS)
    dataset = dataset.batch(batch_size, drop_remainder=False)
    # AUTOTUNE prefetch can queue a huge number of decoded batches on a fast
    # producer, which exhausts the page file on 2-core hosts. One batch is
    # enough to keep the CPU busy with a bounded memory footprint.
    dataset = dataset.prefetch(1)
    return dataset


# ---------------------------------------------------------------------------
# Model factories
# ---------------------------------------------------------------------------
def build_custom_cnn(image_size: int, num_classes: int) -> keras.Model:
    """A compact from-scratch CNN with batch normalization and dropout."""
    inputs = keras.Input(shape=(image_size, image_size, 3), name="food_image")
    x = layers.Conv2D(32, 3, padding="same", activation="relu")(inputs)
    x = layers.BatchNormalization()(x)
    x = layers.Conv2D(32, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.MaxPooling2D()(x)
    x = layers.Dropout(0.25)(x)

    x = layers.Conv2D(64, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.Conv2D(64, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.MaxPooling2D()(x)
    x = layers.Dropout(0.30)(x)

    x = layers.Conv2D(128, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.Conv2D(128, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.MaxPooling2D()(x)
    x = layers.Dropout(0.35)(x)

    x = layers.Conv2D(256, 3, padding="same", activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.GlobalAveragePooling2D()(x)
    x = layers.Dense(256, activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.Dropout(0.45)(x)
    outputs = layers.Dense(num_classes, activation="softmax", name="predictions")(x)

    return keras.Model(inputs, outputs, name="custom_deep_cnn")


def _build_transfer_model(
    model_key: str,
    image_size: int,
    num_classes: int,
    alpha: float | None = None,
    weights_path: Path | None = None,
) -> tuple[keras.Model, keras.Model]:
    """Build a frozen ImageNet backbone plus a trainable classification head.

    When ``weights_path`` is supplied the backbone is built without Keras'
    automatic download and the cached weights are loaded directly. Keras names
    weight files after the input size, so reusing the cached 224px MobileNetV2
    file at 128px would otherwise trigger a network download. The backbone is
    fully convolutional, so the same weights work at any input size >= 32px.
    """
    input_shape = (image_size, image_size, 3)
    weights = None if weights_path else "imagenet"
    if model_key == "mobilenet_v2":
        base = applications.MobileNetV2(
            include_top=False,
            weights=weights,
            input_shape=input_shape,
            alpha=alpha or 1.0,
        )
    elif model_key == "resnet50":
        base = applications.ResNet50(
            include_top=False, weights=weights, input_shape=input_shape
        )
    elif model_key == "efficientnetb0":
        base = applications.EfficientNetB0(
            include_top=False, weights=weights, input_shape=input_shape
        )
    elif model_key == "densenet121":
        base = applications.DenseNet121(
            include_top=False, weights=weights, input_shape=input_shape
        )
    else:
        raise ValueError(f"Unsupported transfer-learning model: {model_key}")

    if weights_path is not None:
        if not weights_path.is_file():
            raise FileNotFoundError(f"Cached weights not found: {weights_path}")
        base.load_weights(str(weights_path))
        print(f"[MODEL] Loaded cached weights from {weights_path} (no download).")

    base.trainable = False
    x = base.output
    x = layers.GlobalAveragePooling2D(name="global_average_pool")(x)
    x = layers.BatchNormalization(name="head_batch_norm")(x)
    x = layers.Dropout(0.35, name="head_dropout")(x)
    x = layers.Dense(256, activation="relu", name="head_dense")(x)
    x = layers.Dropout(0.25, name="head_dropout_2")(x)
    outputs = layers.Dense(num_classes, activation="softmax", name="predictions")(x)
    model = keras.Model(base.input, outputs, name=model_key)
    return model, base


def build_model(
    model_key: str,
    image_size: int,
    num_classes: int,
    alpha: float | None = None,
    weights_path: Path | None = None,
) -> tuple[keras.Model, keras.Model | None]:
    if model_key == "custom_cnn":
        return build_custom_cnn(image_size, num_classes), None
    return _build_transfer_model(
        model_key, image_size, num_classes, alpha=alpha, weights_path=weights_path
    )


def compile_model(
    model: keras.Model,
    learning_rate: float,
    optimizer: str = "adam",
) -> None:
    if optimizer == "sgd":
        selected_optimizer = keras.optimizers.SGD(
            learning_rate=learning_rate,
            momentum=0.9,
            nesterov=True,
        )
    else:
        selected_optimizer = keras.optimizers.Adam(learning_rate=learning_rate)
    model.compile(
        optimizer=selected_optimizer,
        loss=keras.losses.SparseCategoricalCrossentropy(),
        metrics=["accuracy"],
    )


def unfreeze_for_fine_tuning(base: keras.Model, layers_to_unfreeze: int) -> None:
    """Unfreeze the top backbone layers while preserving BatchNorm statistics."""
    base.trainable = True
    cutoff = max(0, len(base.layers) - max(1, layers_to_unfreeze))
    for index, layer in enumerate(base.layers):
        layer.trainable = index >= cutoff
    for layer in base.layers:
        if isinstance(layer, layers.BatchNormalization):
            layer.trainable = False


# ---------------------------------------------------------------------------
# Training and evaluation
# ---------------------------------------------------------------------------
def callbacks_for(
    checkpoint_path: Path,
    *,
    patience: int,
) -> list[keras.callbacks.Callback]:
    return [
        keras.callbacks.ModelCheckpoint(
            filepath=str(checkpoint_path),
            monitor="val_accuracy",
            mode="max",
            save_best_only=True,
            verbose=1,
        ),
        keras.callbacks.EarlyStopping(
            monitor="val_accuracy",
            mode="max",
            patience=patience,
            restore_best_weights=True,
            verbose=1,
        ),
        keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss",
            mode="min",
            factor=0.5,
            patience=max(1, patience // 2),
            min_lr=1e-6,
            verbose=1,
        ),
    ]


def history_to_dict(history: keras.callbacks.History) -> dict[str, list[float]]:
    return {
        key: [float(value) for value in values]
        for key, values in history.history.items()
    }


def merge_histories(histories: Iterable[dict[str, list[float]]]) -> dict[str, list[float]]:
    merged: dict[str, list[float]] = defaultdict(list)
    for history in histories:
        for key, values in history.items():
            merged[key].extend(values)
    return dict(merged)


def safe_auc(y_true: np.ndarray, probabilities: np.ndarray) -> float | None:
    try:
        return float(
            roc_auc_score(
                y_true,
                probabilities,
                multi_class="ovr",
                average="macro",
            )
        )
    except ValueError:
        return None


def evaluate_predictions(
    y_true: np.ndarray,
    probabilities: np.ndarray,
    class_names: Sequence[str],
    loss: float | None,
) -> dict[str, Any]:
    """Calculate the complete metric set for one split."""
    predictions = probabilities.argmax(axis=1)
    labels = np.arange(len(class_names))
    precision_macro, recall_macro, f1_macro, _ = precision_recall_fscore_support(
        y_true, predictions, labels=labels, average="macro", zero_division=0
    )
    precision_weighted, recall_weighted, f1_weighted, _ = (
        precision_recall_fscore_support(
            y_true, predictions, labels=labels, average="weighted", zero_division=0
        )
    )
    report = classification_report(
        y_true,
        predictions,
        labels=labels,
        target_names=list(class_names),
        output_dict=True,
        zero_division=0,
    )
    return {
        "loss": float(loss) if loss is not None else None,
        "accuracy": float(accuracy_score(y_true, predictions)),
        "precision_macro": float(precision_macro),
        "recall_macro": float(recall_macro),
        "f1_macro": float(f1_macro),
        "precision_weighted": float(precision_weighted),
        "recall_weighted": float(recall_weighted),
        "f1_weighted": float(f1_weighted),
        "roc_auc_macro": safe_auc(y_true, probabilities),
        "classification_report": report,
    }


def evaluate_split(
    model: keras.Model,
    dataset: tf.data.Dataset,
    y_true: Sequence[int],
    class_names: Sequence[str],
) -> tuple[dict[str, Any], np.ndarray]:
    evaluation = model.evaluate(dataset, verbose=0, return_dict=True)
    probabilities = np.asarray(model.predict(dataset, verbose=0), dtype=np.float64)
    metrics = evaluate_predictions(
        np.asarray(y_true, dtype=np.int32),
        probabilities,
        class_names,
        float(evaluation.get("loss", 0.0)),
    )
    return metrics, probabilities


def train_candidate(
    model_key: str,
    *,
    image_size: int,
    class_names: Sequence[str],
    split_paths: dict[str, list[str]],
    split_labels: dict[str, list[int]],
    args: argparse.Namespace,
    candidate_path: Path,
) -> dict[str, Any]:
    """Train one algorithm and return metrics, probabilities and history."""
    seed_everything(args.seed)
    num_classes = len(class_names)

    train_dataset = make_dataset(
        split_paths["train"],
        split_labels["train"],
        model_key=model_key,
        image_size=image_size,
        batch_size=args.batch_size,
        training=True,
        seed=args.seed,
    )
    train_eval_dataset = make_dataset(
        split_paths["train"],
        split_labels["train"],
        model_key=model_key,
        image_size=image_size,
        batch_size=args.batch_size,
        training=False,
        seed=args.seed,
    )
    validation_dataset = make_dataset(
        split_paths["validation"],
        split_labels["validation"],
        model_key=model_key,
        image_size=image_size,
        batch_size=args.batch_size,
        training=False,
        seed=args.seed,
    )
    test_dataset = make_dataset(
        split_paths["test"],
        split_labels["test"],
        model_key=model_key,
        image_size=image_size,
        batch_size=args.batch_size,
        training=False,
        seed=args.seed,
    )

    weights_path = getattr(args, "weights_path", None)
    model, base = build_model(
        model_key,
        image_size,
        num_classes,
        alpha=getattr(args, "backbone_alpha", None),
        weights_path=Path(weights_path) if weights_path else None,
    )
    compile_model(model, args.learning_rate, getattr(args, "optimizer", "adam"))

    # Balanced weights compensate for uneven per-class image counts so rare
    # foods (e.g. jalepeno, orange) are not sacrificed for common ones.
    class_weight = None
    if getattr(args, "class_weights", "none") == "balanced":
        counts = Counter(split_labels["train"])
        total_train = len(split_labels["train"])
        class_weight = {
            index: total_train / (num_classes * counts.get(index, 1))
            for index in range(num_classes)
        }
        print(
            f"[{model_key}] balanced class weights: "
            f"min={min(class_weight.values()):.2f} max={max(class_weight.values()):.2f}",
            flush=True,
        )

    print(
        f"\n[{model_key}] training {model.count_params():,} parameters "
        f"({len(split_paths['train'])} train images).",
        flush=True,
    )
    callbacks = callbacks_for(candidate_path, patience=args.patience)
    started = time.perf_counter()
    histories: list[dict[str, Any]] = []
    interrupted = False
    try:
        first_history = model.fit(
            train_dataset,
            validation_data=validation_dataset,
            epochs=args.epochs,
            callbacks=callbacks,
            class_weight=class_weight,
            verbose=args.verbose,
        )
        histories.append(history_to_dict(first_history))

        if args.fine_tune_epochs > 0 and base is not None:
            print(
                f"[{model_key}] fine-tuning the top {args.fine_tune_layers} "
                "backbone layers.",
                flush=True,
            )
            unfreeze_for_fine_tuning(base, args.fine_tune_layers)
            compile_model(
                model,
                args.fine_tune_learning_rate,
                getattr(args, "optimizer", "adam"),
            )
            fine_history = model.fit(
                train_dataset,
                validation_data=validation_dataset,
                epochs=args.fine_tune_epochs,
                callbacks=callbacks_for(candidate_path, patience=args.fine_tune_patience),
                class_weight=class_weight,
                verbose=args.verbose,
            )
            histories.append(history_to_dict(fine_history))
    except (tf.errors.ResourceExhaustedError, MemoryError) as exc:
        # Low-RAM hosts can OOM mid-epoch even after several good epochs. The
        # ModelCheckpoint callback has already written the best model by then,
        # so keep it instead of throwing away hours of training.
        interrupted = True
        print(
            f"[{model_key}] training interrupted by memory pressure ({exc}). "
            "Evaluating the best saved checkpoint instead.",
            flush=True,
        )
        keras.backend.clear_session()
        gc.collect()
        if not candidate_path.exists():
            raise

    # Restore the best checkpoint (EarlyStopping also restores weights, but the
    # checkpoint is the durable record). Loaded models are uncompiled, so the
    # optimizer/loss/metrics must be rebuilt before evaluate()/predict().
    if candidate_path.exists():
        model = keras.models.load_model(candidate_path, compile=False)
        compile_model(model, args.learning_rate, getattr(args, "optimizer", "adam"))
    model.save(candidate_path)
    if interrupted:
        print(
            f"[{model_key}] promoted checkpoint {candidate_path} after the "
            "memory-pressure interruption.",
            flush=True,
        )
    training_seconds = time.perf_counter() - started

    train_metrics, train_probabilities = evaluate_split(
        model,
        train_eval_dataset,
        split_labels["train"],
        class_names,
    )
    validation_metrics, validation_probabilities = evaluate_split(
        model,
        validation_dataset,
        split_labels["validation"],
        class_names,
    )
    test_metrics, test_probabilities = evaluate_split(
        model,
        test_dataset,
        split_labels["test"],
        class_names,
    )

    result = {
        "key": model_key,
        "display_name": MODEL_SPECS[model_key]["display_name"],
        "transfer_learning": MODEL_SPECS[model_key]["transfer_learning"],
        "parameters": int(model.count_params()),
        "training_seconds": round(training_seconds, 3),
        "candidate_model": str(candidate_path),
        "history": merge_histories(histories),
        "train": train_metrics,
        "validation": validation_metrics,
        "test": test_metrics,
        "_test_probabilities": test_probabilities,
        "_train_probabilities": train_probabilities,
        "_validation_probabilities": validation_probabilities,
    }

    print(
        f"[{model_key}] test accuracy={test_metrics['accuracy']:.4f} "
        f"f1={test_metrics['f1_macro']:.4f} "
        f"auc={test_metrics['roc_auc_macro']}",
        flush=True,
    )

    del model
    del train_dataset, train_eval_dataset, validation_dataset, test_dataset
    keras.backend.clear_session()
    gc.collect()
    return result


# ---------------------------------------------------------------------------
# Charts and reports
# ---------------------------------------------------------------------------
def plot_model_comparison(results: dict[str, dict[str, Any]], output_path: Path) -> None:
    keys = list(results)
    labels = [results[key]["display_name"] for key in keys]
    accuracy = [results[key]["test"]["accuracy"] for key in keys]
    f1_scores = [results[key]["test"]["f1_macro"] for key in keys]
    auc_scores = [
        results[key]["test"]["roc_auc_macro"] or 0.0 for key in keys
    ]

    x = np.arange(len(keys))
    width = 0.26
    fig, ax = plt.subplots(figsize=(15, 8))
    bars_accuracy = ax.bar(
        x - width, accuracy, width, label="Accuracy", color="#2563eb"
    )
    bars_f1 = ax.bar(x, f1_scores, width, label="Macro F1", color="#16a34a")
    bars_auc = ax.bar(x + width, auc_scores, width, label="Macro ROC-AUC", color="#f97316")

    for bars in (bars_accuracy, bars_f1, bars_auc):
        for bar in bars:
            height = bar.get_height()
            ax.annotate(
                f"{height:.3f}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8,
                rotation=90,
            )

    ax.set_ylabel("Score")
    ax.set_ylim(0, 1.12)
    ax.set_title("Smart Fridge: Five-Algorithm Test-Set Comparison")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.legend(loc="upper right", ncol=3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_training_history(
    results: dict[str, dict[str, Any]],
    champion_key: str,
    output_path: Path,
) -> None:
    champion_history = results[champion_key]["history"]
    fig, axes = plt.subplots(2, 2, figsize=(18, 12))

    axes[0, 0].plot(
        champion_history.get("accuracy", []),
        label="Training accuracy",
        color="#2563eb",
    )
    axes[0, 0].plot(
        champion_history.get("val_accuracy", []),
        label="Validation accuracy",
        color="#f97316",
    )
    axes[0, 0].set_title(f"{results[champion_key]['display_name']} - Accuracy")
    axes[0, 0].set_xlabel("Epoch")
    axes[0, 0].set_ylabel("Accuracy")
    axes[0, 0].legend()

    axes[0, 1].plot(
        champion_history.get("loss", []), label="Training loss", color="#2563eb"
    )
    axes[0, 1].plot(
        champion_history.get("val_loss", []),
        label="Validation loss",
        color="#f97316",
    )
    axes[0, 1].set_title(f"{results[champion_key]['display_name']} - Loss")
    axes[0, 1].set_xlabel("Epoch")
    axes[0, 1].set_ylabel("Cross-entropy loss")
    axes[0, 1].legend()

    for index, (key, result) in enumerate(results.items()):
        history = result["history"]
        colour = plt.cm.tab10(index % 10)
        axes[1, 0].plot(
            history.get("val_accuracy", []),
            label=result["display_name"],
            color=colour,
        )
        axes[1, 1].plot(
            history.get("val_loss", []),
            label=result["display_name"],
            color=colour,
        )

    axes[1, 0].set_title("Validation Accuracy - All Algorithms")
    axes[1, 0].set_xlabel("Epoch")
    axes[1, 0].set_ylabel("Accuracy")
    axes[1, 0].legend(fontsize=8)
    axes[1, 1].set_title("Validation Loss - All Algorithms")
    axes[1, 1].set_xlabel("Epoch")
    axes[1, 1].set_ylabel("Loss")
    axes[1, 1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_confusion_matrix(
    y_true: Sequence[int],
    probabilities: np.ndarray,
    class_names: Sequence[str],
    output_path: Path,
) -> None:
    predictions = np.asarray(probabilities).argmax(axis=1)
    matrix = confusion_matrix(y_true, predictions, labels=np.arange(len(class_names)))

    fig, ax = plt.subplots(figsize=(24, 21))
    sns.heatmap(
        matrix,
        annot=True,
        fmt="d",
        cmap="Blues",
        cbar=True,
        square=True,
        linewidths=0.2,
        linecolor="white",
        xticklabels=class_names,
        yticklabels=class_names,
        annot_kws={"size": 5},
        ax=ax,
    )
    ax.set_title("Champion Model - Test-Set Confusion Matrix")
    ax.set_xlabel("Predicted label")
    ax.set_ylabel("True label")
    ax.tick_params(axis="x", labelrotation=90, labelsize=7)
    ax.tick_params(axis="y", labelrotation=0, labelsize=7)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_roc_curves(
    y_true: Sequence[int],
    probabilities: np.ndarray,
    class_names: Sequence[str],
    output_path: Path,
) -> dict[str, float | None]:
    classes = np.arange(len(class_names))
    y_true_array = np.asarray(y_true, dtype=np.int32)
    y_binary = label_binarize(y_true_array, classes=classes)

    all_fpr = np.unique(
        np.concatenate(
            [
                roc_curve(y_binary[:, index], probabilities[:, index])[0]
                for index in classes
            ]
        )
    )
    mean_tpr = np.zeros_like(all_fpr)
    per_class_auc: dict[str, float | None] = {}

    fig, ax = plt.subplots(figsize=(18, 12))
    colours = plt.cm.turbo(np.linspace(0.05, 0.95, len(classes)))

    for index, class_name in enumerate(class_names):
        fpr, tpr, _ = roc_curve(y_binary[:, index], probabilities[:, index])
        interpolated_tpr = np.interp(all_fpr, fpr, tpr)
        interpolated_tpr[0] = 0.0
        mean_tpr += interpolated_tpr
        try:
            class_auc = float(roc_auc_score(y_binary[:, index], probabilities[:, index]))
        except ValueError:
            class_auc = None
        per_class_auc[class_name] = class_auc
        ax.plot(
            fpr,
            tpr,
            color=colours[index],
            linewidth=1.2,
            alpha=0.75,
            label=f"{class_name} (AUC={class_auc:.3f})" if class_auc is not None else class_name,
        )

    mean_tpr /= max(1, len(classes))
    mean_tpr[-1] = 1.0
    macro_auc = float(np.mean([value for value in per_class_auc.values() if value is not None]))
    ax.plot(
        all_fpr,
        mean_tpr,
        color="black",
        linestyle="--",
        linewidth=3,
        label=f"Macro average (AUC={macro_auc:.3f})",
    )
    ax.plot([0, 1], [0, 1], color="grey", linestyle=":", linewidth=1, label="Chance")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("False positive rate")
    ax.set_ylabel("True positive rate")
    ax.set_title("Champion Model - One-vs-Rest ROC Curves")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)

    per_class_auc["macro_average"] = macro_auc
    return per_class_auc


METRIC_FIELDS = (
    "loss",
    "accuracy",
    "precision_macro",
    "recall_macro",
    "f1_macro",
    "precision_weighted",
    "recall_weighted",
    "f1_weighted",
    "roc_auc_macro",
)


def write_model_comparison_csv(
    public_results: dict[str, dict[str, Any]],
    champion_key: str,
    output_path: Path,
) -> None:
    """Flatten every algorithm's train/validation/test metrics into one CSV."""
    fieldnames = [
        "key",
        "algorithm",
        "champion",
        "transfer_learning",
        "parameters",
        "training_seconds",
    ]
    for split_name in ("train", "validation", "test"):
        fieldnames.extend(f"{split_name}_{field}" for field in METRIC_FIELDS)

    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for key, result in public_results.items():
            row: dict[str, Any] = {
                "key": key,
                "algorithm": result.get("display_name", key),
                "champion": "yes" if key == champion_key else "no",
                "transfer_learning": "yes" if result.get("transfer_learning") else "no",
                "parameters": result.get("parameters", ""),
                "training_seconds": result.get("training_seconds", ""),
            }
            for split_name in ("train", "validation", "test"):
                metrics = result.get(split_name) or {}
                for field in METRIC_FIELDS:
                    value = metrics.get(field)
                    row[f"{split_name}_{field}"] = "" if value is None else value
            writer.writerow(row)


def write_confusion_matrix_csv(
    y_true: Sequence[int],
    probabilities: np.ndarray,
    class_names: Sequence[str],
    output_path: Path,
) -> None:
    """Export the champion's test-set confusion matrix as a labelled CSV."""
    predictions = np.asarray(probabilities).argmax(axis=1)
    matrix = confusion_matrix(y_true, predictions, labels=np.arange(len(class_names)))
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["true_label \\ predicted_label", *class_names])
        for index, row in enumerate(matrix):
            writer.writerow([class_names[index], *[int(value) for value in row]])


def write_per_class_metrics_csv(
    classification_report_data: dict[str, Any],
    class_names: Sequence[str],
    output_path: Path,
) -> None:
    """Export per-class precision, recall, F1 and support for the champion."""
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["class", "precision", "recall", "f1_score", "support"])
        for class_name in class_names:
            metrics = classification_report_data.get(class_name)
            if not isinstance(metrics, dict):
                continue
            writer.writerow(
                [
                    class_name,
                    metrics.get("precision", ""),
                    metrics.get("recall", ""),
                    metrics.get("f1-score", ""),
                    metrics.get("support", ""),
                ]
            )
        for label in ("macro avg", "weighted avg"):
            metrics = classification_report_data.get(label)
            if not isinstance(metrics, dict):
                continue
            writer.writerow(
                [
                    label,
                    metrics.get("precision", ""),
                    metrics.get("recall", ""),
                    metrics.get("f1-score", ""),
                    metrics.get("support", ""),
                ]
            )


def markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# Smart Food Storage - AI Benchmark Report",
        "",
        f"Generated: **{report['generated_at']}**",
        f"Champion: **{report['champion']['display_name']}**",
        f"Dataset: `{report['dataset']['root']}`",
        f"Split mode: **{report['dataset']['split']['mode']}**",
        "",
        "## Test-set comparison",
        "",
        "| Algorithm | Accuracy | Precision (macro) | Recall (macro) | F1 (macro) | ROC-AUC (macro) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for result in report["algorithms"].values():
        metrics = result["test"]
        auc = metrics["roc_auc_macro"]
        lines.append(
            "| {name} | {accuracy:.4f} | {precision:.4f} | {recall:.4f} | "
            "{f1:.4f} | {auc} |".format(
                name=result["display_name"],
                accuracy=metrics["accuracy"],
                precision=metrics["precision_macro"],
                recall=metrics["recall_macro"],
                f1=metrics["f1_macro"],
                auc=f"{auc:.4f}" if auc is not None else "n/a",
            )
        )

    lines.extend(
        [
            "",
            "## Dataset split",
            "",
            f"- Train: **{report['dataset']['split'].get('actual_counts', report['dataset']['split'].get('counts', {})).get('train', 0)}** images",
            f"- Validation: **{report['dataset']['split'].get('actual_counts', report['dataset']['split'].get('counts', {})).get('validation', 0)}** images",
            f"- Test: **{report['dataset']['split'].get('actual_counts', report['dataset']['split'].get('counts', {})).get('test', 0)}** images",
            "",
            "## Generated artefacts",
            "",
        ]
    )
    for name, relative_path in report["artifacts"].items():
        lines.append(f"- `{relative_path}` ({name})")
    lines.append("")
    return "\n".join(lines)


def generate_reports(
    *,
    results: dict[str, dict[str, Any]],
    champion_key: str,
    class_names: Sequence[str],
    dataset_metadata: dict[str, Any],
    split_metadata: dict[str, Any],
    args: argparse.Namespace,
    image_size: int,
    total_seconds: float,
    models_dir: Path,
    results_dir: Path,
) -> dict[str, Any]:
    results_dir.mkdir(parents=True, exist_ok=True)

    # Remove private NumPy arrays before serializing/returning public metadata.
    public_results = {
        key: {
            field: value
            for field, value in result.items()
            if not field.startswith("_") and field != "candidate_model"
        }
        for key, result in results.items()
    }

    champion = results[champion_key]
    champion_y_true = np.asarray(split_metadata["_labels"]["test"], dtype=np.int32)
    champion_probabilities = champion["_test_probabilities"]

    plot_model_comparison(public_results, results_dir / CHART_FILES["model_comparison"])
    plot_training_history(
        public_results,
        champion_key,
        results_dir / CHART_FILES["training_history"],
    )
    plot_confusion_matrix(
        champion_y_true,
        champion_probabilities,
        class_names,
        results_dir / CHART_FILES["confusion_matrix"],
    )
    per_class_auc = plot_roc_curves(
        champion_y_true,
        champion_probabilities,
        class_names,
        results_dir / CHART_FILES["roc_auc_curves"],
    )

    generated_at = utc_now_iso()
    report = {
        "generated_at": generated_at,
        "service": "Smart Food Storage AI Service",
        "dataset": {
            **dataset_metadata,
            "split": {
                key: value
                for key, value in split_metadata.items()
                if not key.startswith("_")
            },
            "image_size": image_size,
        },
        "training_config": {
            "epochs": args.epochs,
            "class_weights": getattr(args, "class_weights", "none"),
            "fine_tune_epochs": args.fine_tune_epochs,
            "fine_tune_layers": args.fine_tune_layers,
            "batch_size": args.batch_size,
            "learning_rate": args.learning_rate,
            "fine_tune_learning_rate": args.fine_tune_learning_rate,
            "seed": args.seed,
            "smoke_run": args.smoke,
            "max_samples_per_class": args.max_samples_per_class,
            "total_training_seconds": round(total_seconds, 3),
        },
        "algorithms": public_results,
        "champion": {
            "key": champion_key,
            "display_name": champion["display_name"],
            "selection_metric": "test macro-F1, then accuracy",
            "test": champion["test"],
            "per_class_roc_auc": per_class_auc,
        },
        "artifacts": {
            "model_comparison": f"/results/{CHART_FILES['model_comparison']}",
            "training_history": f"/results/{CHART_FILES['training_history']}",
            "confusion_matrix": f"/results/{CHART_FILES['confusion_matrix']}",
            "roc_auc_curves": f"/results/{CHART_FILES['roc_auc_curves']}",
            "benchmark_report": f"/results/{REPORT_FILE}",
            "model_comparison_csv": f"/results/{MODEL_COMPARISON_CSV}",
            "confusion_matrix_csv": f"/results/{CONFUSION_MATRIX_CSV}",
            "per_class_metrics_csv": f"/results/{PER_CLASS_METRICS_CSV}",
            "champion_model": f"/models/{CHAMPION_MODEL_FILE}",
            "class_names": f"/models/{CLASS_NAMES_FILE}",
            "champion_metadata": f"/models/{CHAMPION_METADATA_FILE}",
        },
    }

    # Persist the canonical artefacts, including machine-readable numeric tables.
    write_model_comparison_csv(
        public_results, champion_key, results_dir / MODEL_COMPARISON_CSV
    )
    write_confusion_matrix_csv(
        champion_y_true,
        champion_probabilities,
        class_names,
        results_dir / CONFUSION_MATRIX_CSV,
    )
    write_per_class_metrics_csv(
        champion["test"]["classification_report"],
        class_names,
        results_dir / PER_CLASS_METRICS_CSV,
    )
    write_json(results_dir / REPORT_FILE, report)
    (results_dir / MARKDOWN_REPORT_FILE).write_text(
        markdown_report(report), encoding="utf-8"
    )
    write_json(models_dir / CLASS_NAMES_FILE, list(class_names))

    metadata = {
        "champion_key": champion_key,
        "champion_model": champion["display_name"],
        "selected_by": "highest test macro-F1; test accuracy tie-breaker",
        "image_size": image_size,
        "num_classes": len(class_names),
        "preprocessing": champion_key,
        "class_names_file": CLASS_NAMES_FILE,
        "trained_at": generated_at,
        "smoke_run": args.smoke,
        "training_config": report["training_config"],
        "dataset": {
            "root": dataset_metadata["root"],
            "split_mode": split_metadata["mode"],
            "counts": split_metadata.get("actual_counts", {}),
        },
        "test_metrics": champion["test"],
        "all_model_test_metrics": {
            key: value["test"] for key, value in public_results.items()
        },
        "artifacts": report["artifacts"],
    }
    write_json(models_dir / CHAMPION_METADATA_FILE, metadata)
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark five food-image classifiers, select a champion and "
            "generate 300-DPI reports."
        )
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=Path(os.getenv("DATASET_DIR", str(DEFAULT_DATASET_DIR))),
        help="Dataset root (default: ai_service/.dataset_resized/train or DATASET_DIR).",
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=Path(os.getenv("AI_MODEL_DIR", str(DEFAULT_MODEL_DIR))),
        help="Champion output directory (default: ai_service/models).",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path(os.getenv("AI_RESULTS_DIR", str(DEFAULT_RESULTS_DIR))),
        help="Report output directory (default: ai_service/results).",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        choices=list(MODEL_SPECS),
        default=list(MODEL_SPECS),
        help="Subset of algorithms to run (default: all five).",
    )
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument(
        "--class-weights",
        choices=("none", "balanced"),
        default="none",
        help=(
            "Use 'balanced' to weight under-represented trained classes more "
            "heavily, improving recall on foods the model currently misses."
        ),
    )
    parser.add_argument("--fine-tune-epochs", type=int, default=None)
    parser.add_argument("--fine-tune-layers", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument(
        "--backbone-alpha",
        type=float,
        default=None,
        help=(
            "MobileNetV2 width multiplier (e.g. 0.5) to shrink the model on "
            "memory-constrained hosts. Default: 1.0."
        ),
    )
    parser.add_argument(
        "--weights-path",
        type=Path,
        default=None,
        help=(
            "Load cached backbone weights from this file instead of letting "
            "Keras download weights for the requested input size."
        ),
    )
    parser.add_argument("--image-size", type=int, default=180)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument(
        "--optimizer",
        choices=("adam", "sgd"),
        default="adam",
        help="Training optimizer; SGD uses less memory on low-RAM hosts.",
    )
    parser.add_argument("--fine-tune-learning-rate", type=float, default=1e-5)
    parser.add_argument("--validation-split", type=float, default=0.15)
    parser.add_argument("--test-split", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--fine-tune-patience", type=int, default=2)
    parser.add_argument(
        "--promote-checkpoint",
        action="store_true",
        help=(
            "Evaluate models/<name>.keras from .candidates and write the "
            "champion artefacts without training (recovery after an OOM)."
        ),
    )
    parser.add_argument("--max-samples-per-class", type=int, default=None)
    parser.add_argument(
        "--use-provided-splits",
        action="store_true",
        help="Use existing train/validation/test directories instead of re-splitting.",
    )
    parser.add_argument(
        "--skip-image-validation",
        action="store_true",
        help="Skip Pillow decoding checks for faster dataset scanning.",
    )
    parser.add_argument(
        "--no-deduplicate",
        action="store_true",
        help="Keep byte-identical images even when they appear in multiple splits.",
    )
    parser.add_argument(
        "--keep-candidates",
        action="store_true",
        help="Keep every trained candidate model instead of only the champion.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Fast functional run: one epoch, no fine-tuning, 12 images per class.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover and report the dataset split without training.",
    )
    parser.add_argument("--verbose", type=int, default=1, choices=[0, 1, 2])
    return parser


def apply_smoke_defaults(args: argparse.Namespace) -> None:
    if args.smoke:
        args.epochs = 1 if args.epochs is None else args.epochs
        args.fine_tune_epochs = 0 if args.fine_tune_epochs is None else args.fine_tune_epochs
        args.batch_size = 8 if args.batch_size is None else args.batch_size
        args.max_samples_per_class = (
            12 if args.max_samples_per_class is None else args.max_samples_per_class
        )
    else:
        args.epochs = 12 if args.epochs is None else args.epochs
        args.fine_tune_epochs = 2 if args.fine_tune_epochs is None else args.fine_tune_epochs
        args.batch_size = 16 if args.batch_size is None else args.batch_size


def evaluate_checkpoint(
    model_key: str,
    *,
    image_size: int,
    class_names: Sequence[str],
    split_paths: dict[str, list[str]],
    split_labels: dict[str, list[int]],
    args: argparse.Namespace,
    candidate_path: Path,
) -> dict[str, Any]:
    """Evaluate an already-trained checkpoint and build a normal result record.

    Used by ``--promote-checkpoint`` when a retrain was interrupted by memory
    pressure after ModelCheckpoint had already written a good model. It avoids
    building or fitting a new network, so it needs far less RAM than training.
    """
    if not candidate_path.is_file():
        raise FileNotFoundError(f"No checkpoint to promote: {candidate_path}")
    seed_everything(args.seed)
    started = time.perf_counter()

    model = keras.models.load_model(candidate_path, compile=False)
    compile_model(model, args.learning_rate)

    def eval_dataset(name: str):
        return make_dataset(
            split_paths[name],
            split_labels[name],
            model_key=model_key,
            image_size=image_size,
            batch_size=args.batch_size,
            training=False,
            seed=args.seed,
        )

    train_dataset = eval_dataset("train")
    validation_dataset = eval_dataset("validation")
    test_dataset = eval_dataset("test")

    print(f"\n[{model_key}] evaluating saved checkpoint {candidate_path.name}.", flush=True)
    train_metrics, train_probabilities = evaluate_split(
        model, train_dataset, split_labels["train"], class_names
    )
    validation_metrics, validation_probabilities = evaluate_split(
        model, validation_dataset, split_labels["validation"], class_names
    )
    test_metrics, test_probabilities = evaluate_split(
        model, test_dataset, split_labels["test"], class_names
    )

    result = {
        "key": model_key,
        "display_name": MODEL_SPECS[model_key]["display_name"],
        "transfer_learning": MODEL_SPECS[model_key]["transfer_learning"],
        "parameters": int(model.count_params()),
        "training_seconds": round(time.perf_counter() - started, 3),
        "candidate_model": str(candidate_path),
        "history": {},
        "train": train_metrics,
        "validation": validation_metrics,
        "test": test_metrics,
        "_test_probabilities": test_probabilities,
        "_train_probabilities": train_probabilities,
        "_validation_probabilities": validation_probabilities,
    }
    print(
        f"[{model_key}] test accuracy={test_metrics['accuracy']:.4f} "
        f"f1={test_metrics['f1_macro']:.4f}",
        flush=True,
    )
    del model, train_dataset, validation_dataset, test_dataset
    keras.backend.clear_session()
    gc.collect()
    return result


def print_dataset_summary(
    dataset_metadata: dict[str, Any],
    split_metadata: dict[str, Any],
) -> None:
    print("\nDataset")
    print(f"  root: {dataset_metadata['root']}")
    print(f"  layout: {dataset_metadata['layout']}")
    print(f"  classes: {dataset_metadata['class_count']}")
    print(f"  valid images: {dataset_metadata['valid_images']}")
    print(f"  corrupt skipped: {dataset_metadata['skipped_corrupt_images']}")
    print(f"  duplicates skipped: {dataset_metadata['skipped_duplicate_images']}")
    counts = split_metadata.get("actual_counts", split_metadata.get("counts", {}))
    for split_name in ("train", "validation", "test"):
        print(f"  {split_name}: {counts.get(split_name, 0)}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    apply_smoke_defaults(args)

    if args.epochs < 1:
        parser.error("--epochs must be at least 1.")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1.")
    if len(args.models) != len(set(args.models)):
        parser.error("--models contains duplicates.")

    seed_everything(args.seed)
    dataset_root = args.dataset_dir.expanduser().resolve()
    models_dir = args.models_dir.expanduser().resolve()
    results_dir = args.results_dir.expanduser().resolve()

    print("Smart Food Storage - AI benchmark")
    print(f"  TensorFlow: {tf.__version__}")
    print(f"  devices: {[device.device_type for device in tf.config.list_physical_devices()]}")
    print(f"  smoke mode: {args.smoke}")

    classes, samples, dataset_metadata = collect_samples(
        dataset_root,
        validate_images=not args.skip_image_validation,
        deduplicate=not args.no_deduplicate,
    )
    samples = cap_samples_per_class(
        samples,
        args.max_samples_per_class,
        seed=args.seed,
    )
    dataset_metadata["used_images"] = len(samples)
    dataset_metadata["used_class_counts"] = dict(
        sorted(Counter(sample[0] for sample in samples).items())
    )
    split_paths, split_labels, split_metadata = choose_splits(classes, samples, args)
    split_metadata["_labels"] = split_labels

    print_dataset_summary(dataset_metadata, split_metadata)

    if args.dry_run:
        print("\nDry run complete. No models were trained.")
        return 0

    models_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    candidate_dir = models_dir / ".candidates"
    if not args.promote_checkpoint:
        if candidate_dir.exists():
            shutil.rmtree(candidate_dir)
        candidate_dir.mkdir(parents=True, exist_ok=True)

    image_size = args.image_size
    started = time.perf_counter()
    results: dict[str, dict[str, Any]] = {}

    for model_key in args.models:
        candidate_path = candidate_dir / f"{model_key}.keras"
        try:
            if args.promote_checkpoint:
                results[model_key] = evaluate_checkpoint(
                    model_key,
                    image_size=image_size,
                    class_names=classes,
                    split_paths=split_paths,
                    split_labels=split_labels,
                    args=args,
                    candidate_path=candidate_path,
                )
            else:
                results[model_key] = train_candidate(
                    model_key,
                    image_size=image_size,
                    class_names=classes,
                    split_paths=split_paths,
                    split_labels=split_labels,
                    args=args,
                    candidate_path=candidate_path,
                )
        except Exception:
            print(f"\nTraining failed for {model_key}.", file=sys.stderr)
            raise

    if not results:
        raise RuntimeError("No models were trained.")

    champion_key = max(
        results,
        key=lambda key: (
            results[key]["test"]["f1_macro"] if results[key]["test"]["f1_macro"] is not None else -1,
            results[key]["test"]["accuracy"],
        ),
    )
    champion_source = Path(results[champion_key]["candidate_model"])
    champion_target = models_dir / CHAMPION_MODEL_FILE
    shutil.copy2(champion_source, champion_target)

    total_seconds = time.perf_counter() - started
    report = generate_reports(
        results=results,
        champion_key=champion_key,
        class_names=classes,
        dataset_metadata=dataset_metadata,
        split_metadata=split_metadata,
        args=args,
        image_size=image_size,
        total_seconds=total_seconds,
        models_dir=models_dir,
        results_dir=results_dir,
    )

    if not args.keep_candidates and not args.promote_checkpoint:
        shutil.rmtree(candidate_dir, ignore_errors=True)

    print("\nBenchmark complete")
    print(f"  champion: {report['champion']['display_name']}")
    print(f"  test F1: {report['champion']['test']['f1_macro']:.4f}")
    print(f"  test accuracy: {report['champion']['test']['accuracy']:.4f}")
    print(f"  model: {champion_target}")
    print(f"  report: {results_dir / REPORT_FILE}")
    print(f"  duration: {human_duration(total_seconds)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
