"""Build local photo-backed B2W collages from pinned, credited archive sources."""
import base64
import hashlib
import io
import os
from urllib.parse import urlparse
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
SOURCES = {
    "market": ("Stockexchange.jpg", "cc290d3538e4c6e46d3b40b87ea1f6be57833954", (10, 10, 402, 185)),
    "history": ("Apollo_11_video_console.jpg", "538c29745408db7735f1aebabf8b539debf265aa", (7, 7, 254, 148)),
    "portfolio": ("Adding_machine,_1909.jpg", "49042d1b4b24d7efd7883c6fb547415c819f4bef", (11, 12, 250, 170)),
    "alerts": ("J38TelegraphKey.jpg", "2fee837117e275c3f8d9afb60c6fe3604217525b", (8, 8, 289, 186)),
    "workspace": ("Floppy_disk_2009_G1.jpg", "41d7255d47bd635168a736fa5948dd204d89e70e", (8, 8, 280, 149)),
    "wallet": ("Computer_Motherboard_Closeup.jpg", "25d13999f0b31a1cc2b3e016f1eb197f02e6167e", (7, 7, 296, 185)),
}


# Independent public archive; used when Wikimedia is unavailable.
LOC_SOURCES = {
    "market": "https://tile.loc.gov/storage-services/service/pnp/gsc/5a30000/5a30000/5a30032r.jpg",
    "history": "https://tile.loc.gov/storage-services/service/pnp/ds/06700/06719r.jpg",
    "portfolio": "https://tile.loc.gov/storage-services/service/pnp/cph/3a00000/3a09000/3a09300/3a09325r.jpg",
    "alerts": "https://tile.loc.gov/storage-services/service/pnp/ppmsca/34300/34371r.jpg",
    "workspace": "https://cdn.loc.gov/service/pnp/ppmsca/41500/41590r.jpg",
    "wallet": "https://tile.loc.gov/storage-services/service/pnp/highsm/17900/17910r.jpg",
}


def loc_bytes(section):
    url = LOC_SOURCES[section]
    request = Request(url, headers={"User-Agent": "B2W editorial archive import (github.com/ssrjkk/b2w-crypto-tg-bot)"})
    with urlopen(request, timeout=25) as response:
        if urlparse(response.geturl()).hostname not in {"cdn.loc.gov", "tile.loc.gov", "loc.gov", "www.loc.gov"}:
            raise ValueError("Unexpected LOC archive origin")
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Archive image too large")
    print("LOC source", section, hashlib.sha256(raw).hexdigest())
    return raw


def source_bytes(name, sha):
    prefix = hashlib.md5(name.encode(), usedforsecurity=False).hexdigest()
    url = f"https://upload.wikimedia.org/wikipedia/commons/{prefix[0]}/{prefix[:2]}/{quote(name)}"
    request = Request(url, headers={"User-Agent": "B2W editorial asset import/1.0 (github.com/ssrjkk/b2w-crypto-tg-bot)"})
    with urlopen(request, timeout=25) as response:
        if response.geturl().split("/")[2] != "upload.wikimedia.org":
            raise ValueError("Unexpected archive origin")
        raw = response.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024 or hashlib.sha1(raw, usedforsecurity=False).hexdigest() != sha:
        raise ValueError("Archive source hash mismatch: " + name)
    return raw


def build():
    output = ROOT / "docs" / "assets" / "editorial"
    staged = {}
    for section, (name, sha, bounds) in SOURCES.items():
        path = output / (section + ".svg")
        root = ET.fromstring(path.read_text(encoding="utf-8"))
        group = root.find(f".//{{{NS}}}g[@id='archive-photo']")
        if group is None:
            raise ValueError("Missing archive photo layer")
        if group.find(f"{{{NS}}}image") is not None:
            print("Already embedded:", section)
            continue
        x, y, w, h = bounds
        try:
            raw = loc_bytes(section) if os.getenv('B2W_ARCHIVE_SOURCE') == 'loc' else source_bytes(name, sha)
        except (OSError, ValueError) as exc:
            print(f'Archive unavailable for {section}: {type(exc).__name__}: {exc}')
            continue
        with Image.open(io.BytesIO(raw)) as original:
            photo = ImageOps.fit(ImageOps.exif_transpose(original).convert("RGB"), (w * 2, h * 2))
        grey = ImageOps.grayscale(photo)
        photo = ImageOps.colorize(ImageOps.autocontrast(grey), "#1b2018", "#ece7d5")
        buffer = io.BytesIO()
        photo.save(buffer, format="JPEG", quality=82, optimize=True)
        for child in list(group):
            group.remove(child)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        ET.SubElement(group, f"{{{NS}}}image", {
            "x": str(x), "y": str(y), "width": str(w), "height": str(h),
            "href": "data:image/jpeg;base64," + encoded,
        })
        staged[path] = ET.tostring(root, encoding="unicode") + "\n"
    if not staged:
        raise RuntimeError('No archive images available; original illustrations retained')
    for path, svg in staged.items():
        path.write_text(svg, encoding="utf-8")
        # Print only public asset bytes in short lines for the read-only connector import.
        payload = base64.b64encode(svg.encode()).decode()
        for offset in range(0, len(payload), 1200):
            print(f"B2W_ARCHIVE {path.stem} {offset // 1200:04d} {payload[offset:offset + 1200]}")
        print(f"B2W_ARCHIVE_DONE {path.stem} {len(payload)}")


if __name__ == "__main__":
    build()
