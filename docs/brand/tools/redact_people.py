"""Remove identifiable people from the committed brand screenshots (E03.S1).

The public pages we captured show real people: event attendees and a presenter
in Pathfinder's sign-in photo, the presenter of the "What is Create?" video, and
named FaithTech staff (headshots with job titles) on faithtech.com/about. We only
need these screenshots for layout and colour, so after every capture run:

  * faces are pixelated + blurred in the sign-in photo panel (the yellow text
    panel on top of it is kept sharp) and in the video thumbnail;
  * faithtech-about-desktop.jpg is cropped above the "Meet our team" grid.

Idempotent: running it twice gives the same kind of result (the regions are
already unreadable). Run from anywhere:

    uv run --with pillow==11.0.0 python docs/brand/tools/redact_people.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

BRAND = Path(__file__).resolve().parent.parent
SHOTS = BRAND / "screenshots"

# (left, top, right, bottom) in image pixels.
PHOTO_DESKTOP = (0, 0, 745, None)      # left half photo panel at 1440px; None = full height
YELLOW_900 = (48, 477, 496, 851)       # yellow text panel on the 900px-high sign-in
YELLOW_934 = (48, 510, 496, 885)       # ... and on the 934px-high sign-up view
VIDEO_SIGNIN = (900, 508, 1284, 724)   # "What is Create?" thumbnail, desktop sign-in
VIDEO_SIGNUP = (900, 570, 1284, 786)   # ... desktop sign-up view
VIDEO_PHONE = (24, 592, 366, 784)      # ... phone sign-in
VIDEO_CARD = (0, 432, 384, 648)        # ... component-signin-card crop

# file -> (regions to obscure, regions to keep sharp inside them)
REDACT: dict[Path, tuple[list[tuple], list[tuple]]] = {
    SHOTS / "pathfinder-signin-dark-desktop.jpg": ([PHOTO_DESKTOP, VIDEO_SIGNIN], [YELLOW_900]),
    SHOTS / "pathfinder-signin-light-desktop.jpg": ([PHOTO_DESKTOP], [YELLOW_900]),  # video failed to load
    SHOTS / "pathfinder-signup-dark-desktop.jpg": ([PHOTO_DESKTOP, VIDEO_SIGNUP], [YELLOW_934]),
    SHOTS / "pathfinder-signup-light-desktop.jpg": ([PHOTO_DESKTOP], [YELLOW_934]),
    SHOTS / "pathfinder-signin-dark-phone.jpg": ([VIDEO_PHONE], []),
    SHOTS / "pathfinder-signin-light-phone.jpg": ([VIDEO_PHONE], []),
    SHOTS / "component-signin-card-dark.png": ([VIDEO_CARD], []),
    BRAND / "assets" / "pathfinder__pathfinder-social-preview.jpg": ([(0, 0, 625, None)], [(48, 234, 496, 582)]),
}

# Crop the staff grid off the about page: keep everything above "Meet our team."
CROP_BOTTOM = {SHOTS / "faithtech-about-desktop.jpg": 2620}


def obscure(img: Image.Image, box: tuple) -> None:
    l, t, r, b = box
    b = img.height if b is None else b
    region = img.crop((l, t, r, b))
    w, h = region.size
    block = 18
    small = region.resize((max(1, w // block), max(1, h // block)), Image.Resampling.BILINEAR)
    region = small.resize((w, h), Image.Resampling.NEAREST).filter(ImageFilter.GaussianBlur(10))
    img.paste(region, (l, t))


def save(img: Image.Image, path: Path) -> None:
    if path.suffix == ".png":
        img.save(path, optimize=True)
    else:
        img.convert("RGB").save(path, quality=80, optimize=True, progressive=True)


def main() -> None:
    for path, (boxes, keep) in REDACT.items():
        if not path.exists():
            continue
        img = Image.open(path)
        img.load()
        sharp = [(k, img.crop(k)) for k in keep]
        for box in boxes:
            obscure(img, box)
        for k, patch in sharp:
            img.paste(patch, k[:2])
        save(img, path)
        print(f"redacted {path.relative_to(BRAND)}")
    for path, bottom in CROP_BOTTOM.items():
        if not path.exists():
            continue
        img = Image.open(path)
        if img.height > bottom:
            save(img.crop((0, 0, img.width, bottom)), path)
            print(f"cropped  {path.relative_to(BRAND)} to {bottom}px high")


if __name__ == "__main__":
    main()
