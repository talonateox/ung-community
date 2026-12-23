import hashlib, json, os, re, sys, zipfile
from pathlib import Path

MAPS, DIST = Path("maps"), Path("published")
MAP_GLOB = "*.ungm"
BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")
FOLDER = re.compile(r"^(\d{15,}) (.+)$")


def read_meta(folder):
    meta = {}
    for path in sorted(folder.glob(MAP_GLOB)):
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition(":")
            key = key.strip().lower()
            if sep and key in ("title", "artist", "mapper", "cover"):
                meta.setdefault(key, value.strip())
    return meta


def files_in(folder):
    """(relative path, full path), sorted by the path's UTF-8 bytes."""
    found = [(p.relative_to(folder).as_posix(), p)
             for p in folder.rglob("*") if p.is_file() and not p.is_symlink()]
    return sorted(found, key=lambda f: f[0].encode())


def content_hash(files, cover):
    h = hashlib.sha256()
    for rel, path in files:
        if rel == cover:
            continue
        data = path.read_bytes()
        h.update(rel.encode() + b"\0" + len(data).to_bytes(8, "little") + data)
    return h.hexdigest()


def write_zip(target, files):
    with zipfile.ZipFile(target, "w") as z:
        for rel, path in files:
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            z.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

def main():
    DIST.mkdir(exist_ok=True)
    entries, seen = [], set()
    for folder in sorted(p for p in MAPS.iterdir() if p.is_dir()):
        match = FOLDER.match(folder.name)
        if not match:
            print(f"skipping (no ID): {folder.name}", file=sys.stderr)
            continue
        map_id, label = match.groups()
        if map_id in seen:
            sys.exit(f"duplicate ID: {map_id}")
        seen.add(map_id)
        if not any(folder.glob(MAP_GLOB)):
            sys.exit(f"no {MAP_GLOB} file in {folder.name}")

        meta, files = read_meta(folder), files_in(folder)
        write_zip(DIST / f"{map_id}.zip", files)

        entries.append({
            "id": map_id,
            "title": meta.get("title", label),
            "artist": meta.get("artist", ""),
            "mapper": meta.get("mapper", ""),
            "hash": content_hash(files, meta.get("cover")),
            "url": f"{BASE_URL}/published/{map_id}.zip",
            "size": (DIST / f"{map_id}.zip").stat().st_size,
        })

    for old in DIST.glob("*.zip"):
        if old.stem not in seen:
            old.unlink()

    entries.sort(key=lambda e: int(e["id"]), reverse=True)
    Path("index.json").write_text(
        json.dumps({"version": 1, "maps": entries}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    print(f"indexed {len(entries)} maps")

if __name__ == "__main__":
    main()
