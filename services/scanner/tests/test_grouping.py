from photo_scanner.grouping import group_files


def _groups(*paths: str) -> list[list[str]]:
    return sorted(sorted(g.paths) for g in group_files(paths)[0])


def test_camera_pairs_and_live_photo() -> None:
    assert _groups("a/DSCF1.RAF", "a/DSCF1.JPG", "a/IMG_2.HEIC", "a/IMG_2.MOV") == [
        ["a/DSCF1.JPG", "a/DSCF1.RAF"],
        ["a/IMG_2.HEIC", "a/IMG_2.MOV"],
    ]


def test_same_name_in_other_folder_is_separate() -> None:
    assert len(_groups("a/DSCF1.RAF", "b/DSCF1.JPG")) == 2


def test_case_and_unicode_form_do_not_split_a_pair() -> None:
    assert len(_groups("x/S\u0301nieg.raf", "x/\u015anieg.JPG", "x/dscf1.RAF", "x/DSCF1.jpg")) == 2


def test_images_with_same_name_but_no_raw_stay_separate() -> None:
    groups, _ = group_files(["IMG_1.HEIC", "IMG_1.jpg", "IMG_1.MOV", "IMG_1.AAE"])
    assert sorted(sorted(g.paths) for g in groups) == [
        ["IMG_1.AAE", "IMG_1.HEIC", "IMG_1.MOV"],
        ["IMG_1.jpg"],
    ]
    assert len({g.key for g in groups}) == 2


def test_png_export_is_not_part_of_raw_pair() -> None:
    assert _groups("D.RAF", "D.JPG", "D.png") == [["D.JPG", "D.RAF"], ["D.png"]]


def test_sidecar_with_full_name_goes_to_that_file() -> None:
    assert _groups("I.HEIC", "I.jpg", "I.jpg.xmp", "I.xmp") == [
        ["I.HEIC", "I.xmp"],
        ["I.jpg", "I.jpg.xmp"],
    ]


def test_standalone_video_and_orphan_sidecar_are_skipped() -> None:
    groups, orphans = group_files(["film.MOV", "sam.xmp", "a.jpg", "notatki.txt"])
    assert [g.paths for g in groups] == [["a.jpg"]]
    assert orphans == ["film.MOV", "sam.xmp"]


def test_keys_are_unique_for_confusing_names() -> None:
    groups, _ = group_files(["a.jpg", "a.png", "a.png.jpg", "A.JPG", "x/a.jpg"])
    assert len({g.key for g in groups}) == len(groups) == 5
