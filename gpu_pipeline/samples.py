"""Offline import and read-only lookup of version-matched local LoRA stills."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def fingerprint(path):
    st = path.stat()
    # macOS can assign different device numbers to the same volume after reboot.
    return [str(path.absolute()), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def valid_source(source):
    if not isinstance(source, str) or len(source) > 512:
        return False
    url = urlsplit(source)
    return url.scheme == "https" and url.netloc in {"civitai.com", "huggingface.co"} and bool(url.path)


def read_index(folder):
    try:
        path = folder / "index.json"
        if folder.is_symlink() or path.is_symlink() or path.stat().st_size > 8 * 1024**2:
            return {}
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def lookup(folder, index, row):
    """Reject stale bindings. Only the offline importer opens sample image data."""
    try:
        key = row["id"]
        if not re.fullmatch("[0-9a-f]{64}", key) or key not in index:
            return None
        item = index[key]
        ext = item["format"]
        mime = MIME[ext]
        file = folder / f"{key}.{ext}"
        weight = Path(row["path"]).expanduser()
        if (folder.is_symlink() or file.is_symlink() or weight.is_symlink()
                or not file.is_file() or not weight.is_file()
                or fingerprint(weight) != item["weight"] or fingerprint(file) != item["image"]
                or not valid_source(item["source"])
                or not all(type(item[k]) is int and 0 < item[k] <= 8192 for k in ("width", "height"))):
            return None
        return dict(path=str(file.absolute()), mime_type=mime, width=item["width"],
                    height=item["height"], source=item["source"])
    except (KeyError, OSError, ValueError, TypeError, RuntimeError):
        return None


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def install(folder, records):
    """Import a trusted mapping of adapter SHA to weight, still and publisher URL.

    Pillow is needed only on the machine preparing the cache. The running daemon
    never fetches URLs or decodes external images.
    """
    from PIL import Image
    from io import BytesIO
    if folder.is_symlink():
        raise ValueError("Refusing symlinked sample cache")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    index = read_index(folder)
    for key, (weight, still, source) in records.items():
        if (not re.fullmatch("[0-9a-f]{64}", key) or not valid_source(source)
                or still.stem != key or still.is_symlink() or weight.is_symlink()
                or not still.is_file() or not weight.is_file()):
            raise ValueError("Invalid sample binding")
        stamp = fingerprint(weight)
        with weight.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != key or fingerprint(weight) != stamp:
                raise ValueError("Adapter hash mismatch")
        with still.open("rb") as f:
            data = f.read(10 * 1024**2 + 1)
        if len(data) > 10 * 1024**2:
            raise ValueError("Oversized sample")
        with Image.open(BytesIO(data), formats=list(FORMATS)) as image:
            w, h = image.size
            if max(w, h) > 8192 or w*h > 24000000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Expected a bounded still image")
            image.load()
            ext = FORMATS[image.format]
        path = folder / f"{key}.{ext}"
        _write(path, data)
        index[key] = dict(weight=stamp, image=fingerprint(path), width=w, height=h,
                          source=source, format=ext)
    _write(folder / "index.json", json.dumps(index).encode())
