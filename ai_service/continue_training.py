"""
Continue training the current champion on newly added images WITHOUT forgetting.

Why this script exists
----------------------
The FreshGuard champion's food classes are defined by
``models/class_names.json``. New images copied into ``.dataset_resized/train``
include both matching classes and folders from a different dataset (bread,
dairy, fresh/spoiled groups, ...). Training the whole folder as-is would change
the class list and break the API/UI contract.

This script therefore:
  1. keeps the champion's canonical class names unchanged;
  2. merges matching new images (exact folder names, ``carrots`` -> ``carrot``,
     ``onions`` -> ``onion``, and fruit names embedded in fresh/spoiled
     filenames) with the original training images (replay);
  3. caps the number of images per class so training stays possible on this
     low-RAM host;
  4. fine-tunes the *existing* champion (not a new model from scratch);
  5. checks every class's recall on the original held-out test set and only
     promotes the new model if no class regresses beyond a small tolerance.

The AI service must be stopped before running this script: TensorFlow uses a
lot of RAM and a second inference process would compete for it. A launcher
(``continue_training.cmd``) stops/restarts the stack around this script.

Typical usage
-------------
    python continue_training.py --dataset-dir .dataset_training_compatible/train --dry-run
    python continue_training.py --dataset-dir .dataset_training_compatible/train --epochs 6
    python continue_training.py --dataset-dir .dataset_training_compatible/train --resume
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import socket
import sys
import time
from typing import Any, Sequence

# Set before TensorFlow is imported (train.py imports it at module level).
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "1")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

from PIL import Image, UnidentifiedImageError

AI_SERVICE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AI_SERVICE_DIR.parent
DEFAULT_CANONICAL_DIR = PROJECT_ROOT / "backend" / "dataset"
DEFAULT_EXTRA_DIR = AI_SERVICE_DIR / ".dataset_resized" / "train"
DEFAULT_DATASET_DIR = AI_SERVICE_DIR / ".dataset_training_compatible" / "train"
DEFAULT_MODELS_DIR = AI_SERVICE_DIR / "models"
DEFAULT_RESULTS_DIR = AI_SERVICE_DIR / "results"
DEFAULT_WORK_DIR = AI_SERVICE_DIR / ".dataset_continue"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# Folder aliases that clearly belong to an existing trained class. Ambiguous
# folders such as "peppers" and non-trained foods (bread, dairy, ...) are
# intentionally ignored so the 36-class contract is preserved.
FOLDER_ALIASES = {
    "carrots": "carrot",
    "onions": "onion",
}
FILENAME_CLASSES_FOLDERS = {"fresh_fruits", "spoiled_fruits"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(json_safe(payload), handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def sha1(path: Path, chunk_size: int = 64 * 1024) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def images_below(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def load_canonical_classes(models_dir: Path) -> list[str]:
    path = models_dir / "class_names.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"Cannot continue training without {path}. It defines the exact trained classes."
        )
    classes = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(classes, list) or len(classes) < 2 or not all(isinstance(c, str) for c in classes):
        raise ValueError(f"Expected at least two string class names in {path}.")
    return classes


def class_from_filename(filename: str, classes: Sequence[str]) -> str | None:
    """Find a canonical class name embedded in a filename (longest match wins)."""
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").lower()
    for class_name in sorted(classes, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(class_name.lower()) + r"(?!\w)"
        if re.search(pattern, stem):
            return class_name
    return None


def prepare_training_images(
    *,
    classes: Sequence[str],
    canonical_dir: Path,
    extra_dir: Path,
    work_dir: Path,
    image_size: int,
    max_per_class: int,
    seed: int,
) -> dict[str, Any]:
    """Prepare a clean, resized, de-duplicated 36-class training folder."""
    train_dir = work_dir / "train"
    if train_dir.exists():
        shutil.rmtree(train_dir)
    for class_name in classes:
        (train_dir / class_name).mkdir(parents=True, exist_ok=True)

    candidates: dict[str, list[tuple[str, Path]]] = defaultdict(list)
    stats: dict[str, Any] = {
        "original_images": 0,
        "new_images_used": 0,
        "duplicate_images_skipped": 0,
        "corrupt_images_skipped": 0,
        "new_images_by_folder": {},
        "ignored_folders": {},
    }

    def add(class_name: str, path: Path, source: str) -> None:
        # De-duplication happens after sampling so the whole (very large) extra
        # folder does not need to be hashed on this low-RAM host.
        candidates[class_name].append((source, path))

    # 1. Original images are added first: they win de-duplication and provide
    #    the replay signal that prevents catastrophic forgetting.
    for class_name in classes:
        for path in images_below(canonical_dir / "train" / class_name):
            add(class_name, path, "original")
            stats["original_images"] += 1

    # 2. New images: only folders that map unambiguously into the 36 classes.
    canonical_set = set(classes)
    for folder in sorted(p for p in extra_dir.iterdir() if p.is_dir()):
        folder_name = folder.name
        if folder_name in canonical_set:
            target = folder_name
        elif folder_name in FOLDER_ALIASES:
            target = FOLDER_ALIASES[folder_name]
        elif folder_name in FILENAME_CLASSES_FOLDERS:
            target = None  # resolved per image from the filename
        else:
            stats["ignored_folders"][folder_name] = len(images_below(folder))
            continue

        used = 0
        for path in images_below(folder):
            resolved = target or class_from_filename(path.name, classes)
            if resolved is None:
                stats["ignored_folders"].setdefault(folder_name + " (unmapped filename)", 0)
                stats["ignored_folders"][folder_name + " (unmapped filename)"] += 1
                continue
            add(resolved, path, "new")
            used += 1
        if used:
            stats["new_images_by_folder"][folder_name] = used

    # 3. Cap per class, keeping originals first and sampling new images.
    rng = random.Random(seed)
    prepared: list[tuple[str, Path]] = []
    seen_hashes: set[str] = set()
    for class_number, class_name in enumerate(classes, start=1):
        bucket = candidates.get(class_name, [])
        originals = [(s, p) for s, p in bucket if s == "original"]
        extras = [(s, p) for s, p in bucket if s == "new"]
        rng.shuffle(extras)
        room = max(0, max_per_class - len(originals))
        selected = originals + extras[:room]
        if len(selected) > max_per_class:
            selected = rng.sample(selected, max_per_class)
        for source, path in selected:
            digest = sha1(path)
            if digest in seen_hashes:
                stats["duplicate_images_skipped"] += 1
                continue
            seen_hashes.add(digest)
            suffix = path.suffix.lower() or ".jpg"
            target = train_dir / class_name / f"{source}_{digest[:12]}{suffix}"
            if target.exists():
                continue
            try:
                # The tf.data pipeline resizes to ``image_size`` on the fly, so
                # copying is much faster than decode+resize+encode here.
                shutil.copy2(path, target)
            except (OSError, ValueError):
                stats["corrupt_images_skipped"] += 1
                continue
            prepared.append((class_name, target))
            if source == "new":
                stats["new_images_used"] += 1
        print(
            f"  [{class_number:02d}/{len(classes)}] {class_name}: "
            f"{len(selected)} selected, {sum(1 for c, _ in prepared if c == class_name)} prepared",
            flush=True,
        )

    counts = Counter(class_name for class_name, _ in prepared)
    stats["prepared_images"] = len(prepared)
    stats["prepared_class_counts"] = dict(sorted(counts.items()))
    stats["classes_with_images"] = len(counts)
    if len(counts) != len(classes):
        missing = [c for c in classes if c not in counts]
        raise ValueError(f"Prepared dataset is missing trained classes: {missing}")
    return stats


def held_out_splits(
    *, classes: Sequence[str], canonical_dir: Path
) -> tuple[dict[str, list[str]], dict[str, list[int]]]:
    """Use the original validation/test folders as an unchanged evaluation set."""
    class_to_index = {name: idx for idx, name in enumerate(classes)}
    paths: dict[str, list[str]] = {"validation": [], "test": []}
    labels: dict[str, list[int]] = {"validation": [], "test": []}
    for split_name in ("validation", "test"):
        for class_name in classes:
            for path in images_below(canonical_dir / split_name / class_name):
                paths[split_name].append(str(path.resolve()))
                labels[split_name].append(class_to_index[class_name])
        if not paths[split_name]:
            raise ValueError(f"No held-out images found in {canonical_dir / split_name}")
    return paths, labels


def dataset_splits(
    trainer: Any,
    *,
    dataset_dir: Path,
    classes: Sequence[str],
    seed: int,
    allow_missing_classes: bool,
) -> tuple[dict[str, list[str]], dict[str, list[int]], dict[str, Any]]:
    """Split every image in a class-folder dataset while preserving model labels."""
    class_folds = {name.casefold() for name in classes}
    ignored_folders = {
        folder.name: len(images_below(folder))
        for folder in dataset_dir.iterdir()
        if folder.is_dir() and folder.name.casefold() not in class_folds
    }
    discovered_classes, samples, metadata = trainer.collect_samples(
        dataset_dir,
        validate_images=True,
        deduplicate=True,
        include_classes=set(classes),
    )
    expected_present = [name for name in classes if name in discovered_classes]
    missing_classes = [name for name in classes if name not in discovered_classes]
    if discovered_classes != expected_present or (
        missing_classes and not allow_missing_classes
    ):
        raise ValueError(
            "Dataset class folders must match the champion class names and order. "
            f"Missing: {missing_classes}; dataset: {discovered_classes}."
        )
    split_paths, split_labels, split_metadata = trainer.make_stratified_split(
        list(classes),
        samples,
        validation_fraction=0.15,
        test_fraction=0.15,
        seed=seed,
    )
    return split_paths, split_labels, {
        "root": str(dataset_dir),
        "class_count": len(classes),
        "present_class_count": len(discovered_classes),
        "missing_classes": missing_classes,
        "valid_images": metadata["valid_images"],
        "corrupt_images_skipped": metadata["skipped_corrupt_images"],
        "duplicate_images_skipped": metadata["skipped_duplicate_images"],
        "ignored_folders": ignored_folders,
        "ignored_folder_images": sum(ignored_folders.values()),
        "split_counts": split_metadata["actual_counts"],
        "train_class_counts": dict(Counter(split_labels["train"])),
        "prepared_images": len(split_paths["train"]),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help=(
            "Use every image in this class-folder dataset and make a stratified "
            f"split (current 56-class dataset: {DEFAULT_DATASET_DIR})."
        ),
    )
    parser.add_argument("--canonical-dir", type=Path, default=DEFAULT_CANONICAL_DIR,
                        help="Original replay dataset (default: backend/dataset).")
    parser.add_argument("--extra-dir", type=Path, default=DEFAULT_EXTRA_DIR,
                        help="Folder with newly added images (default: .dataset_resized/train).")
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR,
                        help="Where prepared/resized training images are written.")
    parser.add_argument("--image-size", type=int, default=128,
                        help="Must match the current champion (MobileNetV2 128px).")
    parser.add_argument("--max-per-class", type=int, default=200,
                        help="Maximum prepared training images per class (default: 200).")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--fine-tune-learning-rate", type=float, default=1e-5)
    parser.add_argument("--unfreeze-layers", type=int, default=0,
                        help="Backbone layers to unfreeze; 0 keeps the backbone frozen (safest).")
    parser.add_argument("--patience", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-recall-drop", type=float, default=0.15,
                        help="Per-class recall drop allowed before promotion is refused.")
    parser.add_argument("--max-f1-drop", type=float, default=0.02,
                        help="Macro-F1 drop allowed before promotion is refused.")
    parser.add_argument("--max-accuracy-drop", type=float, default=0.02,
                        help="Accuracy drop allowed before promotion is refused.")
    parser.add_argument("--force", action="store_true",
                        help="Run even if the AI service is still listening on port 8001.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Prepare the merged dataset and print the plan without training.")
    parser.add_argument("--skip-prepare", action="store_true",
                        help="Reuse the existing .dataset_continue/train folder instead of "
                             "copying images again (saves ~10 minutes on this host).")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from the last saved continued-training checkpoint.",
    )
    parser.add_argument(
        "--allow-missing-classes",
        action="store_true",
        help=(
            "Continue with classes present in the dataset when one or more "
            "champion classes have no images; those classes cannot be evaluated."
        ),
    )
    parser.add_argument("--verbose", type=int, default=1, choices=[0, 1, 2])
    return parser


def ai_service_is_running() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", 8001)) == 0


def reuse_prepared_stats(work_dir: Path, classes: Sequence[str], results_dir: Path) -> dict[str, Any]:
    """Describe the already-prepared dataset without decoding or copying images."""
    counts = {
        class_name: len(images_below(work_dir / "train" / class_name))
        for class_name in classes
    }
    plan_path = results_dir / "continue_training_dry_run.json"
    stats: dict[str, Any] = (
        json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {}
    )
    stats["prepared_class_counts"] = counts
    stats["prepared_images"] = sum(counts.values())
    stats["classes_with_images"] = sum(1 for count in counts.values() if count)
    return stats


def forgetting_guard(
    before: dict[str, Any], after: dict[str, Any], args: argparse.Namespace
) -> dict[str, Any]:
    before_report = before["classification_report"]
    after_report = after["classification_report"]
    deltas: dict[str, float] = {}
    unverified: list[str] = []
    for class_name in before_report:
        before_class = before_report[class_name]
        after_class = after_report.get(class_name, {})
        if not isinstance(before_class, dict):
            continue
        if (
            float(before_class.get("support", 0.0)) == 0
            or float(after_class.get("support", 0.0)) == 0
        ):
            unverified.append(class_name)
            continue
        deltas[class_name] = float(
            after_class.get("recall", 0.0) - before_class.get("recall", 0.0)
        )
    worst = min(deltas.items(), key=lambda item: item[1]) if deltas else ("none", 0.0)
    f1_delta = float(after["f1_macro"]) - float(before["f1_macro"])
    accuracy_delta = float(after["accuracy"]) - float(before["accuracy"])
    failures: list[str] = []
    if worst[1] < -args.max_recall_drop:
        failures.append(
            f"class '{worst[0]}' recall dropped {abs(worst[1]):.3f} "
            f"(limit {args.max_recall_drop:.3f})"
        )
    if f1_delta < -args.max_f1_drop:
        failures.append(f"macro-F1 dropped {abs(f1_delta):.3f} (limit {args.max_f1_drop:.3f})")
    if accuracy_delta < -args.max_accuracy_drop:
        failures.append(
            f"accuracy dropped {abs(accuracy_delta):.3f} (limit {args.max_accuracy_drop:.3f})"
        )
    return {
        "passed": not failures,
        "failures": failures,
        "worst_class": worst[0],
        "worst_recall_delta": worst[1],
        "unverified_classes": unverified,
        "recall_deltas": deltas,
        "f1_macro_delta": f1_delta,
        "accuracy_delta": accuracy_delta,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.image_size < 32 or args.batch_size < 2 or args.epochs < 1:
        parser.error("Invalid image-size, batch-size or epochs value.")
    if args.max_per_class < 3:
        parser.error("--max-per-class must be at least 3.")
    if args.dataset_dir is not None and args.skip_prepare:
        parser.error("--skip-prepare cannot be used with --dataset-dir.")

    models_dir = args.models_dir.expanduser().resolve()
    results_dir = args.results_dir.expanduser().resolve()
    work_dir = args.work_dir.expanduser().resolve()
    canonical_dir = args.canonical_dir.expanduser().resolve()
    extra_dir = args.extra_dir.expanduser().resolve()
    dataset_dir = args.dataset_dir.expanduser().resolve() if args.dataset_dir else None
    classes = load_canonical_classes(models_dir)

    if ai_service_is_running() and not args.force and not args.dry_run:
        print(
            "[ERROR] The AI service is still listening on port 8001. Stop the "
            "FreshGuard stack (or use continue_training.cmd) before training, "
            "or pass --force if you know what you are doing.",
            file=sys.stderr,
        )
        return 2

    if dataset_dir is not None:
        sys.path.insert(0, str(AI_SERVICE_DIR))
        import train as trainer  # noqa: WPS433 - delayed on purpose (RAM + safety)

        print(f"[DATA] Validating and splitting all images in {dataset_dir}.", flush=True)
        split_paths, split_labels, stats = dataset_splits(
            trainer,
            dataset_dir=dataset_dir,
            classes=classes,
            seed=args.seed,
            allow_missing_classes=args.allow_missing_classes,
        )
        print(
            f"  valid images: {stats['valid_images']}; "
            f"train/validation/test: {stats['split_counts']}",
            flush=True,
        )
        if stats["ignored_folders"]:
            print(f"  ignored non-champion folders: {stats['ignored_folders']}", flush=True)
        if stats["missing_classes"]:
            print(
                f"  WARNING: no training or held-out images for "
                f"{stats['missing_classes']}; their accuracy is unverified.",
                flush=True,
            )
        if args.dry_run:
            write_json(results_dir / "continue_training_dry_run.json", stats)
            print("\nDry run complete. No model was trained or changed.")
            return 0
    elif args.skip_prepare:
        stats = reuse_prepared_stats(work_dir, classes, results_dir)
        missing = [name for name, count in stats["prepared_class_counts"].items() if count < 3]
        if missing:
            parser.error(
                "Prepared dataset is missing trained classes: "
                f"{missing}. Run without --skip-prepare first."
            )
        print(
            f"[PREP] Reusing {stats['prepared_images']} prepared images across "
            f"{stats['classes_with_images']} classes."
        )
    else:
        print("[PREP] Merging original + newly added images into the champion classes.")
        stats = prepare_training_images(
            classes=classes,
            canonical_dir=canonical_dir,
            extra_dir=extra_dir,
            work_dir=work_dir,
            image_size=args.image_size,
            max_per_class=args.max_per_class,
            seed=args.seed,
        )
        print(f"  original images seen: {stats['original_images']}")
        print(f"  new images used:      {stats['new_images_used']}")
        print(f"  duplicates skipped:   {stats['duplicate_images_skipped']}")
        print(f"  corrupt skipped:      {stats['corrupt_images_skipped']}")
        print(f"  prepared for training:{stats['prepared_images']:>5}")
        print(f"  ignored folders:      {stats['ignored_folders']}")
        if args.dry_run:
            write_json(results_dir / "continue_training_dry_run.json", stats)
            print("\nDry run complete. No model was trained or changed.")
            return 0

    # TensorFlow is imported only now, after preparation (and after the AI
    # service has been confirmed stopped).
    if "trainer" not in locals():
        sys.path.insert(0, str(AI_SERVICE_DIR))
        import train as trainer  # noqa: WPS433 - delayed on purpose (RAM + safety)
    import tensorflow as tf
    from tensorflow import keras

    seed = args.seed
    trainer.seed_everything(seed)

    if dataset_dir is None:
        train_paths = []
        train_labels = []
        for index, class_name in enumerate(classes):
            for path in images_below(work_dir / "train" / class_name):
                train_paths.append(str(path.resolve()))
                train_labels.append(index)

        heldout_paths, heldout_labels = held_out_splits(
            classes=classes, canonical_dir=canonical_dir
        )
        split_paths = {
            "train": train_paths,
            "validation": heldout_paths["validation"],
            "test": heldout_paths["test"],
        }
        split_labels = {
            "train": train_labels,
            "validation": heldout_labels["validation"],
            "test": heldout_labels["test"],
        }
    else:
        train_paths = split_paths["train"]
        train_labels = split_labels["train"]
        heldout_paths = {
            "validation": split_paths["validation"],
            "test": split_paths["test"],
        }
        heldout_labels = {
            "validation": split_labels["validation"],
            "test": split_labels["test"],
        }

    def dataset_for(paths: Sequence[str], labels: Sequence[int], training: bool):
        return trainer.make_dataset(
            paths,
            labels,
            model_key="mobilenet_v2",
            image_size=args.image_size,
            batch_size=args.batch_size,
            training=training,
            seed=seed,
        )

    train_dataset = dataset_for(train_paths, train_labels, True)
    validation_dataset = dataset_for(
        heldout_paths["validation"], heldout_labels["validation"], False
    )
    test_dataset = dataset_for(heldout_paths["test"], heldout_labels["test"], False)

    champion_path = models_dir / "champion_model.keras"
    if not champion_path.is_file():
        raise FileNotFoundError(f"No champion model to continue from: {champion_path}")
    candidate_dir = models_dir / ".continue_candidates"
    candidate_dir.mkdir(parents=True, exist_ok=True)
    candidate_path = candidate_dir / "mobilenet_v2_continue.keras"
    manifest_path = candidate_dir / "mobilenet_v2_continue.json"

    if args.resume:
        if not candidate_path.is_file() or not manifest_path.is_file():
            raise FileNotFoundError(
                f"No resumable checkpoint and manifest found in {candidate_dir}."
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("class_names") != classes or manifest.get("image_size") != args.image_size:
            raise ValueError(
                "The saved checkpoint's classes or image size do not match this run."
            )
        source_model = candidate_path
    else:
        source_model = champion_path
        write_json(
            manifest_path,
            {"class_names": classes, "image_size": args.image_size, "model": "mobilenet_v2"},
        )

    print(f"\n[MODEL] Loading champion {champion_path.name} for baseline evaluation.", flush=True)
    model = keras.models.load_model(champion_path, compile=False)
    if model.output_shape[-1] != len(classes):
        raise ValueError(
            f"Champion predicts {model.output_shape[-1]} classes but {len(classes)} were expected."
        )
    trainer.compile_model(model, args.learning_rate)

    print("[EVAL] Baseline champion on the unchanged held-out test set.", flush=True)
    before_metrics, _ = trainer.evaluate_split(
        model, test_dataset, heldout_labels["test"], classes
    )
    print(
        f"  baseline accuracy={before_metrics['accuracy']:.4f} "
        f"macro-F1={before_metrics['f1_macro']:.4f}",
        flush=True,
    )

    if source_model != champion_path:
        del model
        keras.backend.clear_session()
        model = keras.models.load_model(source_model, compile=False)
        if model.output_shape[-1] != len(classes):
            raise ValueError(
                f"Checkpoint predicts {model.output_shape[-1]} classes but "
                f"{len(classes)} were expected."
            )
        trainer.compile_model(model, args.learning_rate)
        print(f"[MODEL] Resuming weights from {source_model.name}.", flush=True)

    if args.unfreeze_layers > 0:
        backbone = next(
            (layer for layer in model.layers if isinstance(layer, keras.Model)), None
        )
        if backbone is None:
            raise ValueError("Could not find the backbone inside the champion model.")
        trainer.unfreeze_for_fine_tuning(backbone, args.unfreeze_layers)
        trainer.compile_model(model, args.fine_tune_learning_rate)
        print(
            f"[MODEL] Fine-tuning top {args.unfreeze_layers} backbone layers "
            f"at lr={args.fine_tune_learning_rate}.",
            flush=True,
        )
    else:
        print("[MODEL] Backbone frozen; training only the classification head.", flush=True)

    callbacks = trainer.callbacks_for(candidate_path, patience=args.patience)
    class_counts = Counter(train_labels)
    class_weight = {
        index: len(train_labels) / (len(classes) * class_counts.get(index, 1))
        for index in range(len(classes))
    }
    interrupted = False
    started = time.perf_counter()
    try:
        history = model.fit(
            train_dataset,
            validation_data=validation_dataset,
            epochs=args.epochs,
            steps_per_epoch=math.ceil(len(train_paths) / args.batch_size),
            validation_steps=math.ceil(
                len(heldout_paths["validation"]) / args.batch_size
            ),
            callbacks=callbacks,
            class_weight=class_weight,
            verbose=args.verbose,
        )
        history_dict = trainer.history_to_dict(history)
    except (tf.errors.ResourceExhaustedError, MemoryError) as exc:
        interrupted = True
        history_dict = {}
        print(
            f"[WARN] Training interrupted by memory pressure ({exc}); "
            "using the best checkpoint written so far.",
            flush=True,
        )
        keras.backend.clear_session()
        if not candidate_path.exists():
            raise

    if candidate_path.exists():
        model = keras.models.load_model(candidate_path, compile=False)
        trainer.compile_model(model, args.learning_rate)

    print("[EVAL] Continued model on the unchanged held-out test set.", flush=True)
    after_metrics, _ = trainer.evaluate_split(
        model, test_dataset, heldout_labels["test"], classes
    )
    guard = forgetting_guard(before_metrics, after_metrics, args)
    print(
        f"  continued accuracy={after_metrics['accuracy']:.4f} "
        f"macro-F1={after_metrics['f1_macro']:.4f}",
        flush=True,
    )
    print(
        f"  worst per-class recall change: {guard['worst_class']} "
        f"{guard['worst_recall_delta']:+.3f}",
        flush=True,
    )
    if guard["unverified_classes"]:
        print(
            f"  [WARN] No held-out images for: {guard['unverified_classes']}.",
            flush=True,
        )

    report: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "mode": "continued_training",
        "champion_key": "mobilenet_v2",
        "class_names": classes,
        "preparation": stats,
        "training": {
            "epochs": args.epochs,
            "batch_size": args.batch_size,
            "learning_rate": args.learning_rate,
            "fine_tune_learning_rate": args.fine_tune_learning_rate,
            "unfreeze_layers": args.unfreeze_layers,
            "max_per_class": args.max_per_class,
            "resume": args.resume,
            "seed": seed,
            "interrupted_by_memory": interrupted,
            "duration_seconds": round(time.perf_counter() - started, 3),
            "history": history_dict,
        },
        "baseline_test_metrics": before_metrics,
        "continued_test_metrics": after_metrics,
        "forgetting_guard": guard,
        "promoted": guard["passed"],
    }
    if guard["passed"]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = models_dir / f"backup_pre_continue_{stamp}"
        backup.mkdir(parents=True, exist_ok=True)
        for name in (
            "champion_model.keras",
            "champion_metadata.json",
            "class_names.json",
        ):
            source = models_dir / name
            if source.exists():
                shutil.copy2(source, backup / name)
        benchmark_report_path = results_dir / "benchmark_report.json"
        if benchmark_report_path.exists():
            shutil.copy2(benchmark_report_path, backup / "benchmark_report.json")

        temp_model = models_dir / "champion_model.tmp.keras"
        model.save(temp_model)
        os.replace(temp_model, champion_path)

        metadata_path = models_dir / "champion_metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
        metadata["trained_at"] = report["generated_at"]
        metadata["smoke_run"] = False
        metadata["training_config"] = {
            "mode": "continued_training",
            **report["training"],
        }
        metadata["dataset"] = {
            "root": str(dataset_dir or work_dir),
            "split_mode": (
                "stratified_all_images" if dataset_dir is not None
                else "continued_with_original_replay"
            ),
            "counts": {
                "train": stats["prepared_images"],
                "validation": len(heldout_labels["validation"]),
                "test": len(heldout_labels["test"]),
            },
        }
        metadata["test_metrics"] = after_metrics
        metadata.setdefault("all_model_test_metrics", {})["mobilenet_v2"] = after_metrics
        metadata["continued_from"] = {
            "backup_directory": str(backup),
            "test_metrics": before_metrics,
        }
        write_json(metadata_path, metadata)

        if benchmark_report_path.exists():
            benchmark = json.loads(benchmark_report_path.read_text(encoding="utf-8"))
            benchmark["generated_at"] = report["generated_at"]
            benchmark["champion"]["test"] = after_metrics
            benchmark.setdefault("algorithms", {}).setdefault("mobilenet_v2", {})["test"] = after_metrics
            benchmark.setdefault("dataset", {})["counts"] = metadata["dataset"]["counts"]
            write_json(benchmark_report_path, benchmark)

        print(f"[PROMOTE] Champion updated. Backup: {backup}", flush=True)
    else:
        print("[KEEP] Forgetting guard failed; the previous champion was kept.", flush=True)
        for failure in guard["failures"]:
            print(f"  - {failure}", flush=True)
        print(f"  candidate kept at {candidate_path}", flush=True)

    write_json(results_dir / "continue_training_report.json", report)
    print(f"\nReport: {results_dir / 'continue_training_report.json'}", flush=True)
    return 0 if guard["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
