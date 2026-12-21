"""Content-addressed response bodies and append-only capture receipts."""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import VERSION


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode()


def check_id(value, length=16):
    if not re.fullmatch(r"[a-f0-9]{%d}" % length, value):
        raise ValueError(f"Expected a {length}-character lowercase hexadecimal ID")
    return value


def atomic(path, data, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if replace:
                temp.replace(path)
            else:
                try:
                    os.link(temp, path)
                except FileExistsError:
                    if path.read_bytes() != data:
                        raise ValueError(f"Existing file differs at {path}")
        finally:
            temp.unlink(missing_ok=True)


def put(root, data):
    key = digest(data)
    atomic(root / "objects" / key, data)
    return key


def get(root, key):
    data = (root / "objects" / check_id(key, 64)).read_bytes()
    if digest(data) != key:
        raise ValueError(f"Integrity failure in object {key}")
    return data


def save_capture(root, kind, sources, **options):
    body = encode(dict(created=now(), version=VERSION, kind=kind,
                       sources=sources, options=options))
    capture = digest(body)[:16]
    atomic(root / kind / capture / "manifest.json", body)
    return capture


def load_capture(root, kind, capture=None):
    if not capture:
        files = (root / kind).glob("*/manifest.json")
        latest = max(files, key=lambda p: json.loads(p.read_bytes())["created"], default=None)
        if not latest:
            raise ValueError(f"No {kind} available. Capture data first.")
        capture = latest.parent.name
    path = root / kind / check_id(capture)
    data = (path / "manifest.json").read_bytes()
    if digest(data)[:16] != capture:
        raise ValueError("Manifest does not match capture ID")
    manifest = json.loads(data)
    if manifest["kind"] != kind:
        raise ValueError("Wrong capture kind")
    return path, manifest
