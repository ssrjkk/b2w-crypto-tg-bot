"""Build local photo-backed B2W collages from pinned, credited archive sources."""
import argparse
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


LOC_SHA256 = {
    "market": "30b9816487b14d599197db32b22e6daa44614decc692074301f8f5df8de1d245",
    "history": "4d096094c87445bd1f1a5f7221ce24483116f996b8627cf6b63bed6fcaa24323",
    "portfolio": "51af084cc9e308b79f3d37d716696b239dcf76c3aad588201460323510ac55d1",
    "alerts": "89754ca885d2bfa846edc343125bcb260f39b77d2ef5e2fa962acc082d5ede9b",
    "workspace": "17282600bfd8094aac9ba30c0b830be1801fdd51efacd16aad90a2a2ff2a61c4",
    "wallet": "6b2b4102e502c9c66bc9d293f4b287a961c160922c5b0ae6bd0df5ee97189819",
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
    digest = hashlib.sha256(raw).hexdigest()
    if digest != LOC_SHA256[section]:
        raise ValueError("LOC archive source hash mismatch")
    print("LOC source", section, digest)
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


def build(force=False):
    output = ROOT / "docs" / "assets" / "editorial"
    staged = {}
    embedded = 0
    for section, (name, sha, bounds) in SOURCES.items():
        path = output / (section + ".svg")
        root = ET.fromstring(path.read_text(encoding="utf-8"))
        group = root.find(f".//{{{NS}}}g[@id='archive-photo']")
        if group is None:
            raise ValueError("Missing archive photo layer")
        if not force and group.find(f"{{{NS}}}image") is not None:
            print("Already embedded:", section)
            embedded += 1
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
    if not staged and embedded == len(SOURCES):
        print('All six local photos already embedded.')
        return
    if not staged:
        raise RuntimeError('No archive images available; original illustrations retained')
    for path, svg in staged.items():
        path.write_text(svg, encoding="utf-8")
        # Print only public asset bytes in short lines for the read-only connector import.
        payload = base64.b64encode(svg.encode()).decode()
        if os.getenv('B2W_ARCHIVE_LOG_PAYLOAD') == '1':
            for offset in range(0, len(payload), 1200):
                print(f"B2W_ARCHIVE {path.stem} {offset // 1200:04d} {payload[offset:offset + 1200]}")
            print(f"B2W_ARCHIVE_DONE {path.stem} {len(payload)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Rebuild existing photo layers from pinned sources")
    build(force=parser.parse_args().force)
