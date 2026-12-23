import json

from PIL import Image
import pytest

import train
from continue_training import dataset_splits, load_canonical_classes


def _write_class_images(root, class_names):
    for class_index, class_name in enumerate(class_names):
        class_dir = root / class_name
        class_dir.mkdir(parents=True)
        for image_index in range(4):
            image = Image.new(
                "RGB",
                (8, 8),
                (class_index, image_index, class_index + image_index),
            )
            image.save(class_dir / f"{image_index}.png")


def test_loads_champion_class_lists_larger_than_36(tmp_path):
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    class_names = [f"class_{index:02}" for index in range(56)]
    (model_dir / "class_names.json").write_text(json.dumps(class_names))

    assert load_canonical_classes(model_dir) == class_names


def test_dataset_split_uses_all_images_and_keeps_classes_aligned(tmp_path):
    class_names = ["apple", "banana"]
    _write_class_images(tmp_path, class_names)
    _write_class_images(tmp_path, ["maet", "meat"])

    paths, labels, stats = dataset_splits(
        train,
        dataset_dir=tmp_path,
        classes=class_names,
        seed=42,
        allow_missing_classes=False,
    )

    assert stats["valid_images"] == 8
    assert stats["ignored_folders"] == {"maet": 4, "meat": 4}
    assert sum(map(len, paths.values())) == 8
    assert set(labels["train"]) == {0, 1}
    assert sum(stats["split_counts"].values()) == 8


def test_dataset_split_rejects_class_order_or_set_mismatch(tmp_path):
    _write_class_images(tmp_path, ["apple", "banana"])

    with pytest.raises(ValueError, match="class names and order"):
        dataset_splits(
            train,
            dataset_dir=tmp_path,
            classes=["banana", "apple"],
            seed=42,
            allow_missing_classes=False,
        )


def test_missing_class_requires_explicit_opt_in_and_keeps_model_indices(tmp_path):
    class_names = ["apple", "banana", "fish"]
    _write_class_images(tmp_path, class_names[:2])

    with pytest.raises(ValueError, match="Missing"):
        dataset_splits(
            train,
            dataset_dir=tmp_path,
            classes=class_names,
            seed=42,
            allow_missing_classes=False,
        )

    paths, labels, stats = dataset_splits(
        train,
        dataset_dir=tmp_path,
        classes=class_names,
        seed=42,
        allow_missing_classes=True,
    )

    assert stats["missing_classes"] == ["fish"]
    assert set(labels["train"]) == {0, 1}
    assert sum(map(len, paths.values())) == 8
