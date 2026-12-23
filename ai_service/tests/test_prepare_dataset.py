"""Tests for preparing resized training data without deleting additions."""

from pathlib import Path

from PIL import Image

import prepare_dataset


def test_main_preserves_existing_training_images_and_adds_source_images(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "source"
    target = tmp_path / "prepared"
    source_image = source / "train" / "apple" / "source.png"
    source_image.parent.mkdir(parents=True)
    Image.new("RGB", (20, 20), color="red").save(source_image)

    custom_image = target / "train" / "custom_food" / "added.jpg"
    custom_image.parent.mkdir(parents=True)
    Image.new("RGB", (20, 20), color="blue").save(custom_image)

    collision = target / "train" / "apple" / "source.jpg"
    collision.parent.mkdir(parents=True)
    Image.new("RGB", (20, 20), color="green").save(collision)
    original_collision = collision.read_bytes()

    monkeypatch.setattr(prepare_dataset, "SOURCE", source)
    monkeypatch.setattr(prepare_dataset, "TARGET", target)

    prepare_dataset.main()

    assert custom_image.is_file()
    assert collision.read_bytes() == original_collision
    with Image.open(collision) as image:
        assert image.getpixel((10, 10))[0] < 100
