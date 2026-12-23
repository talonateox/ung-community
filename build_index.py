#!/usr/bin/env python3
import hashlib
import json
import os
import re
import sys
import zipfile
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

MAPS = Path("maps")
PUBLISHED = Path("published")
INDEX = Path("index.json")
BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")

class MapError(Exception):
    pass

@dataclass(frozen=True)
class Metadata:
    title: str
    artist: str
    mapper: str
    audio: str
    cover: str | None = None

    @classmethod
    def parse(cls, text):
        values, inside = {}, False
        for line in map(str.strip, text.splitlines()):
            if line == "metadata start":
                inside = True
            elif line == "metadata end":
                break
            elif inside and ":" in line:
                key, value = line.split(":", 1)
                values[key.strip()] = value.strip()
        else:
            raise MapError("missing 'metadata end'")

        missing = [k for k in ("title", "artist", "mapper", "audio") if not values.get(k)]
        if missing:
            raise MapError(f"missing metadata: {', '.join(missing)}")

        return cls(values["title"], values["artist"], values["mapper"],
                   values["audio"], values.get("cover") or None)

class MapFolder:
    NAME = re.compile(r"^(\d{15,}) .+$")

    def __init__(self, path, map_id):
        self.path = path
        self.id = map_id

    @cached_property
    def files(self):
        found = {p.relative_to(self.path).as_posix(): p
                 for p in self.path.rglob("*")
                 if p.is_file() and not p.is_symlink()}
        return dict(sorted(found.items(), key=lambda item: item[0].encode()))

    @cached_property
    def metadata(self):
        found = []
        for path in self.files.values():
            with path.open("rb") as f:
                head = f.read(64).removeprefix(b"\xef\xbb\xbf").lstrip()
            if head.startswith(b"metadata start"):
                found.append(path)
        if len(found) != 1:
            raise MapError(f"expected 1 map file, found {len(found)}")

        meta = Metadata.parse(found[0].read_text(encoding="utf-8-sig"))
        for name in (meta.audio, meta.cover):
            if name and name not in self.files:
                raise MapError(f"file not found: {name}")
        return meta

    def content_hash(self):
        digest = hashlib.sha256()
        for name, path in self.files.items():
            if name == self.metadata.cover:
                continue
            data = path.read_bytes()
            digest.update(name.encode() + b"\0" + len(data).to_bytes(8, "little") + data)
        return digest.hexdigest()

    def write_zip(self, target):
        with zipfile.ZipFile(target, "w") as archive:
            for name, path in self.files.items():
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                archive.writestr(info, path.read_bytes(),
                                 compress_type=zipfile.ZIP_DEFLATED)

class Publisher:
    def __init__(self):
        self.entries = {}
        self.errors = []

    def run(self):
        PUBLISHED.mkdir(exist_ok=True)
        for path in sorted(p for p in MAPS.iterdir() if p.is_dir()):
            try:
                self.publish(path)
            except (MapError, UnicodeDecodeError) as error:
                self.errors.append(f"{path.name}: {error}")

        if self.errors:
            sys.exit("\n".join(self.errors))

        self.remove_stale()
        self.write_index()

    def publish(self, path):
        match = MapFolder.NAME.match(path.name)
        if not match:
            print(f"skipping (no ID): {path.name}", file=sys.stderr)
            return

        folder = MapFolder(path, match[1])
        if folder.id in self.entries:
            raise MapError(f"duplicate ID {folder.id}")

        meta = folder.metadata
        target = PUBLISHED / f"{folder.id}.zip"
        folder.write_zip(target)

        self.entries[folder.id] = {
            "id": folder.id,
            "title": meta.title,
            "artist": meta.artist,
            "mapper": meta.mapper,
            "hash": folder.content_hash(),
            "url": f"{BASE_URL}/{target.as_posix()}",
            "size": target.stat().st_size,
        }

    def remove_stale(self):
        for archive in PUBLISHED.glob("*.zip"):
            if archive.stem not in self.entries:
                archive.unlink()

    def write_index(self):
        newest_first = sorted(self.entries.values(),
                              key=lambda e: int(e["id"]), reverse=True)
        INDEX.write_text(
            json.dumps({"version": 1, "maps": newest_first}, indent=2, ensure_ascii=False),
            encoding="utf-8")
        print(f"indexed {len(newest_first)} maps")


if __name__ == "__main__":
    Publisher().run()