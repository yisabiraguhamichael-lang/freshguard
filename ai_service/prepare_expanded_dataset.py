"""
Prepare one merged training folder that includes the newly added food classes.

The original champion knows 36 foods. A second dataset was added with folders for
new foods (bread, dairy, chicken, fish, eggs, strawberry, peppers, ...). This
script builds ``.dataset_expanded/train/<class>`` from:

  * every original image (replay — no class is dropped or renamed), and
  * every new image that can be labelled unambiguously.

New food folders become new classes. Alias folders (``carrots``, ``onions``) and
freshness groups (``fresh_bread``, ``spoiled_fruits``, ``fresh_dairy`` ...) are
resolved to the correct food name from the folder/filename. Numeric-only folders
without any food name in the filename cannot be labelled and are reported as
ignored; guessing would teach the model wrong labels.

No TensorFlow is imported here, so this can run while the stack is up. The
actual training is done by ``train.py`` from ``train_expanded.cmd``.

Usage:
    python prepare_expanded_dataset.py
    python prepare_expanded_dataset.py --max-per-class 300
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import re
import shutil
from typing import Any, Sequence

AI_SERVICE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AI_SERVICE_DIR.parent
DEFAULT_CANONICAL_DIR = PROJECT_ROOT / "backend" / "dataset"
DEFAULT_EXTRA_DIR = AI_SERVICE_DIR / ".dataset_resized" / "train"
DEFAULT_MODELS_DIR = AI_SERVICE_DIR / "models"
DEFAULT_WORK_DIR = AI_SERVICE_DIR / ".dataset_expanded"
DEFAULT_RESULTS_DIR = AI_SERVICE_DIR / "results"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

# The exact 36 labels from the first champion. Kept here so repeated runs after
# an expanded retrain still replay the same original images into the same names.
ORIGINAL_CLASSES = [
    "apple", "banana", "beetroot", "bell pepper", "cabbage", "capsicum",
    "carrot", "cauliflower", "chilli pepper", "corn", "cucumber", "eggplant",
    "garlic", "ginger", "grapes", "jalepeno", "kiwi", "lemon", "lettuce",
    "mango", "onion", "orange", "paprika", "pear", "peas", "pineapple",
    "pomegranate", "potato", "raddish", "soy beans", "spinach", "sweetcorn",
    "sweetpotato", "tomato", "turnip", "watermelon",
]

# Added as real classes. The original 36 labels are preserved byte-for-byte;
# these are appended, never substituted for an existing label.
NEW_CLASSES = [
    "bread",
    "butter",
    "cheese",
    "chicken",
    "eggs",
    "fish",
    "meat",
    "milk",
    "peppers",
    "strawberry",
    "yogurt",
]
# Folder names that are simply alternate spellings of an existing class.
FOLDER_ALIASES = {
    "carrots": "carrot",
    "maet": "meat",
    "onions": "onion",
}
# Whole folders whose every image belongs to one food, whatever the filename.
DIRECT_FOLDERS = {
    "fresh_bread": "bread",
    "spoiled_bread": "bread",
}
# Folders where the food is embedded in each filename.
FILENAME_FOLDERS = {
    "fresh_dairy",
    "spoiled_dairy",
    "fresh_fruits",
    "spoiled_fruits",
}
# Words used instead of a trained class name in some source filenames.
TOKEN_ALIASES = {
    "paneer": "cheese",
    "mozzarella": "cheese",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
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


def canonical_classes(models_dir: Path) -> list[str]:
    path = models_dir / "class_names.json"
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path}; cannot determine the original trained classes.")
    names = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError(f"Invalid class list in {path}")
    return names


def class_from_filename(filename: str, classes: Sequence[str]) -> str | None:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").lower()
    for class_name in sorted(classes, key=len, reverse=True):
        if re.search(r"(?<!\w)" + re.escape(class_name.lower()) + r"(?!\w)", stem):
            return class_name
    for token, class_name in TOKEN_ALIASES.items():
        if re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", stem):
            return class_name
    return None


def prepare(
    *,
    classes: Sequence[str],
    canonical_dir: Path,
    extra_dir: Path,
    work_dir: Path,
    max_per_class: int,
    seed: int,
) -> dict[str, Any]:
    train_dir = work_dir / "train"
    if train_dir.exists():
        shutil.rmtree(train_dir)
    for class_name in classes:
        (train_dir / class_name).mkdir(parents=True, exist_ok=True)

    candidates: dict[str, list[tuple[str, Path]]] = defaultdict(list)
    stats: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "class_count": len(classes),
        "classes": list(classes),
        "original_images_seen": 0,
        "new_images_used": 0,
        "duplicates_skipped": 0,
        "ignored_folders": {},
        "new_images_by_folder": {},
    }

    def add(class_name: str, path: Path, source: str) -> None:
        candidates[class_name].append((source, path))

    # Original images first: they win de-duplication and guarantee replay.
    for class_name in ORIGINAL_CLASSES:
        for path in images_below(canonical_dir / "train" / class_name):
            add(class_name, path, "original")
            stats["original_images_seen"] += 1

    known = set(classes)
    for folder in sorted(p for p in extra_dir.iterdir() if p.is_dir()):
        name = folder.name
        target: str | None
        if name in known or name in FOLDER_ALIASES:
            target = known_name(name, known)
        elif name in DIRECT_FOLDERS:
            target = DIRECT_FOLDERS[name]
        elif name in FILENAME_FOLDERS:
            target = None
        else:
            stats["ignored_folders"][name] = len(images_below(folder))
            continue

        used = 0
        for path in images_below(folder):
            resolved = target or class_from_filename(path.name, classes)
            if resolved is None or resolved not in known:
                key = f"{name} (unmapped filename)"
                stats["ignored_folders"][key] = stats["ignored_folders"].get(key, 0) + 1
                continue
            add(resolved, path, "new")
            used += 1
        if used:
            stats["new_images_by_folder"][name] = used

    rng = random.Random(seed)
    seen: set[str] = set()
    prepared: list[tuple[str, Path]] = []
    for number, class_name in enumerate(classes, start=1):
        bucket = candidates.get(class_name, [])
        originals = [(s, p) for s, p in bucket if s == "original"]
        extras = [(s, p) for s, p in bucket if s == "new"]
        rng.shuffle(extras)
        if max_per_class > 0:
            room = max(0, max_per_class - len(originals))
            selected = originals + extras[:room]
        else:
            selected = originals + extras
        for source, path in selected:
            digest = sha1(path)
            if digest in seen:
                stats["duplicates_skipped"] += 1
                continue
            seen.add(digest)
            suffix = path.suffix.lower() or ".jpg"
            target_path = train_dir / class_name / f"{source}_{digest[:12]}{suffix}"
            shutil.copy2(path, target_path)
            prepared.append((class_name, target_path))
            if source == "new":
                stats["new_images_used"] += 1
        print(
            f"  [{number:02d}/{len(classes)}] {class_name}: "
            f"{len(selected)} selected, {sum(1 for c, _ in prepared if c == class_name)} prepared",
            flush=True,
        )

    counts = Counter(class_name for class_name, _ in prepared)
    stats["prepared_images"] = len(prepared)
    stats["prepared_class_counts"] = dict(sorted(counts.items()))
    missing = [name for name in classes if counts.get(name, 0) < 3]
    if missing:
        raise ValueError(f"Prepared dataset is missing classes: {missing}")
    return stats


def known_name(name: str, known: set[str]) -> str:
    return name if name in known else FOLDER_ALIASES[name]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--canonical-dir", type=Path, default=DEFAULT_CANONICAL_DIR)
    parser.add_argument("--extra-dir", type=Path, default=DEFAULT_EXTRA_DIR)
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument(
        "--max-per-class", type=int, default=0,
        help="0 (default) uses every image; a positive value caps each class.",
    )
    parser.add_argument("--seed", type=int, default=42)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    current = canonical_classes(args.models_dir.expanduser().resolve())
    missing_original = [name for name in ORIGINAL_CLASSES if name not in current]
    if missing_original:
        raise ValueError(
            f"The current class list no longer contains the original labels: {missing_original}. "
            "Refusing to rename trained classes."
        )
    classes = ORIGINAL_CLASSES + NEW_CLASSES

    stats = prepare(
        classes=classes,
        canonical_dir=args.canonical_dir.expanduser().resolve(),
        extra_dir=args.extra_dir.expanduser().resolve(),
        work_dir=args.work_dir.expanduser().resolve(),
        max_per_class=args.max_per_class,
        seed=args.seed,
    )
    write_json(args.results_dir.expanduser().resolve() / "expanded_dataset_report.json", stats)
    print(f"\nPrepared {stats['prepared_images']} images across {stats['class_count']} classes.")
    print(f"New images used: {stats['new_images_used']}")
    print(f"Ignored folders: {stats['ignored_folders']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
