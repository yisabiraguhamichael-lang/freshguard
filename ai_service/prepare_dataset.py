"""Create a memory-safe, resized copy of the dataset for training.

TensorFlow's ``decode_image`` allocates the full source resolution before the
``tf.image.resize`` step. A handful of dataset images are over 6000 px wide,
which caused ``ResourceExhaustedError`` during a full retrain on this host.

This script writes a copy of every usable image whose longest side is at most
``MAX_SIDE`` pixels. Existing files in the prepared dataset are kept, including
images added directly for training. Byte-identical source images stay
byte-identical in the copy, so train.py's global SHA-1 de-duplication still
behaves the same way.
"""

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "backend" / "dataset"
TARGET = ROOT / "ai_service" / ".dataset_resized"
MAX_SIDE = 640
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def main() -> None:
    prepared = 0
    preserved = 0
    skipped = 0

    # Existing targets may have come from sources with misleading extensions
    # (for example, WEBP or MPO bytes stored in a .jpg file). Normalize every
    # prepared image to real JPEG so TensorFlow can decode the complete run.
    normalized = 0
    if TARGET.exists():
        for destination in sorted(TARGET.rglob("*")):
            if not destination.is_file() or destination.suffix.lower() not in {
                ".jpg",
                ".jpeg",
                ".png",
                ".bmp",
                ".webp",
            }:
                continue
            try:
                with Image.open(destination) as source:
                    image_format = source.format
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                    image.load()
                    normalized_path = destination.with_suffix(".jpg")
                    if (
                        destination.suffix.lower() in {".jpg", ".jpeg"}
                        and image_format == "JPEG"
                    ):
                        continue
                    if normalized_path != destination:
                        image.save(normalized_path, "JPEG", quality=92)
                        destination.unlink()
                    else:
                        image.save(destination, "JPEG", quality=92)
                    normalized += 1
            except Exception:
                destination.unlink(missing_ok=True)
                skipped += 1

    for split in ("train", "validation", "test"):
        source_split = SOURCE / split
        if not source_split.exists():
            continue
        target_split = TARGET / split
        target_split.mkdir(parents=True, exist_ok=True)

        for class_dir in sorted(source_split.iterdir()):
            if not class_dir.is_dir():
                continue
            target_class = target_split / class_dir.name
            target_class.mkdir(parents=True, exist_ok=True)

            for path in sorted(class_dir.iterdir()):
                if path.suffix.lower() not in EXTENSIONS:
                    continue
                destination = target_class / f"{path.stem}.jpg"
                if destination.exists():
                    preserved += 1
                    continue
                try:
                    with Image.open(path) as source:
                        image = ImageOps.exif_transpose(source).convert("RGB")
                        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                        image.save(destination, "JPEG", quality=92)
                    prepared += 1
                except Exception:
                    skipped += 1

    print(
        f"[SETUP] Prepared {prepared} new images in {TARGET}; "
        f"preserved {preserved} existing files (skipped {skipped} invalid images)."
    )
    print(f"[SETUP] Longest side capped at {MAX_SIDE}px to prevent TensorFlow OOM.")


if __name__ == "__main__":
    main()
