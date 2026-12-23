"""Tests for merging the added food folders into new trained classes."""

from pathlib import Path

from PIL import Image

import prepare_expanded_dataset


def _write_image(path: Path, colour: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (12, 12), color=colour).save(path)


def test_prepare_maps_aliases_and_adds_new_classes(tmp_path: Path) -> None:
    canonical = tmp_path / "canonical"
    extra = tmp_path / "extra"
    work = tmp_path / "work"

    apple_colours = [(200 - index, 20, 20) for index in range(3)]
    carrot_colours = [(230, 120 - index, 10) for index in range(3)]
    bread_colours = [(150 + index, 100, 60) for index in range(3)]
    butter_colours = [(245, 230, 150 - index) for index in range(3)]
    for index in range(3):
        _write_image(canonical / "train" / "apple" / f"a{index}.png", apple_colours[index])

    # An alias folder for an existing class, a direct new-class folder and a
    # filename-labelled folder that must become a different new class.
    for index in range(3):
        _write_image(extra / "carrots" / f"c{index}.png", carrot_colours[index])
        _write_image(extra / "bread" / f"b{index}.png", bread_colours[index])
        _write_image(
            extra / "fresh_dairy" / f"fresh_butter_{index}.png", butter_colours[index]
        )

    classes = ["apple", "carrot", "bread", "butter"]
    stats = prepare_expanded_dataset.prepare(
        classes=classes,
        canonical_dir=canonical,
        extra_dir=extra,
        work_dir=work,
        max_per_class=0,
        seed=42,
    )

    assert stats["class_count"] == 4
    assert stats["prepared_class_counts"] == {
        "apple": 3,
        "bread": 3,
        "butter": 3,
        "carrot": 3,
    }
    assert stats["new_images_used"] == 9
    assert (work / "train" / "carrot").is_dir()
    assert not (work / "train" / "carrots").exists()
