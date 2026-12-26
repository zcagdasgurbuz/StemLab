"""Read previous library and export formats without modifying their originals."""
from contextlib import closing
import json
from pathlib import Path
import shutil

from project_io import building, destination, encode, linked, publish, read, report, uid, validate, write
from projects import track


def convert(lib, data, paths, *, legacy_id=None, archived=False, hidden=False):
    name = data["name"].strip() or "Project"
    target = destination(lib.home, name, unique=True)
    doc = dict(version=2, id=uid(), name=name, master=data["master"], tracks=[])
    if legacy_id:
        doc["migratedFrom"] = legacy_id
    lib.home.mkdir(parents=True, exist_ok=True)
    if sum(p.stat().st_size for p in paths.values()) > shutil.disk_usage(lib.home).free:
        raise ValueError("Insufficient space for independent audio copies.")
    with building(target) as folder:
        for digest, path in paths.items():
            publish(folder, path, digest)
        for old in data["tracks"]:
            row = track(old["name"], old["audio"], **{k:old[k] for k in (
                "id","gain_db","pan","mute","solo","group_id","source","kind","color","instrument") if k in old})
            if old.get("analysis"):
                a = dict(old["analysis"])
                a["result"] = report(folder, json.loads(a["result"]))
                row["analysis"] = a
            doc["tracks"].append(row)
        write(folder / "project.json", encode(validate(doc)))
        if read(folder)[0] != doc:
            raise ValueError("Could not verify converted project.")
    return lib.register(target, doc, archived=archived, hidden=hidden)


def migrate(lib, source_root=None):
    source_root = source_root or lib.root
    dbfile = source_root / "stemlab.db"
    marker = lib.root / "migration-v2.json"
    if not dbfile.exists() or marker.exists():
        return
    import sqlite3
    import project_folders
    from storage import Library as OldLibrary
    done = {}
    for folder in lib.home.glob("*.stemlab"):
        try:
            doc = json.loads((folder / "project.json").read_bytes())
            if doc.get("migratedFrom"):
                done[doc["migratedFrom"]] = str(folder)
        except (OSError, ValueError, AttributeError):
            continue
    # The old constructor performs schema upgrades. Only use the snapshot reader.
    old = OldLibrary.__new__(OldLibrary)
    old.root = source_root
    with closing(sqlite3.connect(dbfile.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        old.db = db
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "object_checksums" not in tables:
            old.checksum = lambda digest: digest
        hidden = {r[0] for r in db.execute("SELECT id FROM hidden_recents")} if "hidden_recents" in tables else set()
        for key, name, deleted in db.execute("SELECT id,name,archived_at FROM projects ORDER BY updated_at"):
            if key in done:
                continue
            try:
                data, paths = project_folders.snapshot(old, key)
                new = convert(lib, data, paths, legacy_id=key, archived=deleted is not None, hidden=key in hidden)
                done[key] = str(lib.folder(new))
            except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
                lib.warnings.append(f"Could not migrate {name}. {exc}")
    if not lib.warnings:
        write(marker, encode(done))


def import_folder(lib, folder):
    from project_folders import MANIFEST, AUDIO, read_manifest, regular
    manifest = folder / MANIFEST
    if manifest.exists():
        audio = folder / "Audio"
        if not regular(manifest) or linked(audio):
            raise ValueError("Invalid project folder.")
        data = read_manifest(manifest)
        paths = {r["audio"]: audio / r["audio"] for r in data["tracks"]}
        if not all(regular(p) for p in paths.values()):
            raise ValueError("Missing project audio.")
        return convert(lib, data, paths)
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in AUDIO and regular(p)),
                   key=lambda p:p.name.casefold())
    if not files:
        raise ValueError("Select a StemLab project folder or a folder of audio files.")
    return lib.make(folder.name[:100] or "Project", files=files, unique=True)
