"""Normalize and validate the prepared training dataset."""

from pathlib import Path

from PIL import Image, ImageOps


ROOT = Path(__file__).resolve().parent / ".dataset_training_compatible" / "train"
MAX_SIDE = 640
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".jfif"}


def main() -> None:
    bad: list[Path] = []
    normalized = 0

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            continue
        try:
            with Image.open(path) as source:
                source.verify()
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                image.load()
                normalized_path = path.with_suffix(".jpg")
                image.save(normalized_path, "JPEG", quality=92)
                if normalized_path != path:
                    path.unlink()
            normalized += 1
        except Exception:
            bad.append(path)
            path.unlink(missing_ok=True)

    print(f"[SETUP] Normalized {normalized} images.")
    print(f"[SETUP] Removed {len(bad)} unreadable images.")


if __name__ == "__main__":
    main()
