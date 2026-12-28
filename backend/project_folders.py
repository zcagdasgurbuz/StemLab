"""Independent local project copies and portable, read-only folder snapshots."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from time import time_ns

from storage import uid

MANIFEST = "StemLab.json"
AUDIO = {".wav", ".flac", ".ogg", ".aif", ".aiff", ".mp3", ".mp4", ".m4a"}


def snapshot(lib, key):
    db = lib.db
    name = db.execute("SELECT name FROM projects WHERE id=?", (key,)).fetchone()
    if not name:
        raise ValueError("Project unavailable.")
    rows, paths = [], {}
    has_analysis = db.execute("SELECT 1 FROM sqlite_master WHERE name='track_analysis'").fetchone()
    for track in lib.tracks(key):
        item = {field: track[field] for field in (
            "id", "name", "group_id", "kind", "gain_db", "pan", "mute", "solo", "instrument", "color")}
        digest = track["digest"]
        item["audio"] = lib.checksum(digest)
        paths[item["audio"]] = lib.path(digest)
        source = db.execute("""SELECT i.track_id FROM operation_tracks o JOIN operation_tracks i
            ON o.operation_id=i.operation_id WHERE o.track_id=? AND o.direction='out'
            AND i.direction='in' AND i.role='source' AND i.ordinal=0""", (track["id"],)).fetchone()
        item["source"] = source[0] if source else None
        if has_analysis:
            report = db.execute("""SELECT a.config,a.overrides,a.reference,a.timing_mode,c.result
                FROM track_analysis a JOIN analysis_cache c ON a.config=c.config
                WHERE a.track_id=? AND c.digest=?""", (track["id"], digest)).fetchone()
            if report:
                item["analysis"] = dict(report)
        rows.append(item)
    return dict(version=1, name=name[0], master=lib.master_gain(key), tracks=rows), paths


def import_snapshot(lib, data, paths, name):
    db, key = lib.db, uid()
    rows = data["tracks"]
    tracks = {r["id"]: uid() for r in rows}
    if len(tracks) != len(rows):
        raise ValueError("Duplicate track identifiers.")
    if any(not p.is_file() for p in paths.values()):
        raise ValueError("An audio file is missing. Restore it and try again.")
    if shutil.disk_usage(lib.root).free < sum(p.stat().st_size for p in paths.values()):
        raise ValueError("Not enough disk space for an independent copy.")
    assets = {}
    try:
        for token, path in paths.items():
            asset = lib._publish(path, key, independent=True, expected=token if isinstance(token, str) else None)
            assets[token] = asset
        with db:
            db.execute("INSERT INTO projects VALUES (?,?,?,NULL)", (key, name, time_ns()))
            db.execute("INSERT INTO independent_projects VALUES (?)", (key,))
            lib.write_master(key, data["master"])
            db.executemany("INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?)", assets.values())
            for i, r in enumerate(rows):
                tid, digest = tracks[r["id"]], assets[r["audio"]][0]
                db.execute("INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                           (tid, key, digest, r["name"], i, r["gain_db"], r["pan"], r["mute"], r["solo"]))
                if r.get("color"):
                    db.execute("INSERT INTO track_colors VALUES (?,?)", (tid, r["color"]))
                if r.get("instrument"):
                    db.execute("INSERT INTO track_instruments VALUES (?,?)", (tid, r["instrument"]))
                if a := r.get("analysis"):
                    db.execute("INSERT INTO track_analysis(track_id,config,overrides,reference,timing_mode) VALUES (?,?,?,?,?)",
                               (tid, a["config"], a["overrides"], a["reference"], a["timing_mode"]))
                    db.execute("INSERT OR IGNORE INTO analysis_cache VALUES (?,?,?)", (digest, a["config"], a["result"]))
            for r in rows:
                tid, op = tracks[r["id"]], uid()
                db.execute("INSERT INTO track_groups VALUES (?,?,?)", (tid, key, tracks.get(r.get("group_id"))))
                db.execute("INSERT INTO operations(id,project_id,kind,created_at) VALUES (?,?,?,?)",
                           (op, key, r.get("kind") or "import", time_ns()))
                if r.get("source") in tracks:
                    db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'in',0,'source')",
                               (key, op, tracks[r["source"]]))
                db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'out',0,'result')", (key, op, tid))
            lib.tracks(key)  # Reject cycles before commit.
            if any(r.get("analysis") for r in rows):
                import analysis
                analysis.view(db, key)
    except Exception:
        for digest in {asset[0] for asset in assets.values()}:
            lib.path(digest).unlink(missing_ok=True)
            with db:
                db.execute("DELETE FROM object_checksums WHERE digest=?", (digest,))
        raise
    return key


def export_folder(lib, key, destination):
    data, paths = snapshot(lib, key)
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', data["name"]).strip(" .") or "Project"
    root = Path(destination)
    target = root / (base + ".stemlab")
    index = 2
    while target.exists():
        target = root / f"{base} {index}.stemlab"
        index += 1
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "snapshot"
        audio = folder / "Audio"
        audio.mkdir(parents=True)
        for checksum, path in paths.items():
            copy = audio / checksum
            shutil.copyfile(path, copy)
            with copy.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                    raise ValueError("Audio verification failed. No folder was exported.")
        (folder / MANIFEST).write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        folder.rename(target)
    return target


def regular(path):
    return not path.is_symlink() and not path.is_junction() and path.is_file()


def read_manifest(path):
    import analysis
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("version") != 1 or not isinstance(data["tracks"], list):
            raise ValueError
        if not isinstance(data["name"], str) or not data["name"].strip():
            raise ValueError
        for track in data["tracks"]:
            if not isinstance(track["name"], str) or not re.fullmatch("[0-9a-f]{32}", track["id"]):
                raise ValueError
            if not re.fullmatch("[0-9a-f]{64}", track["audio"]):
                raise ValueError
            if track.get("color") and not re.fullmatch("#[a-fA-F0-9]{6}", track["color"]):
                raise ValueError
            if a := track.get("analysis"):
                config = json.loads(a["config"])
                analysis.validate(config["tasks"], json.loads(a["overrides"]))
                result = json.loads(a["result"])
                if result.get("bpm") is not None and not 0 < result["bpm"] <= 1000:
                    raise ValueError
                for field in ("notes", "chords"):
                    for event in result.get(field) or []:
                        if not isinstance(event, list) or len(event) < 3 or not isinstance(event[2], str):
                            raise ValueError
        return data
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Invalid or unsupported StemLab project file.") from exc


def open_folder(lib, folder):
    folder = Path(folder)
    manifest = folder / MANIFEST
    if manifest.exists():
        if not regular(manifest):
            raise ValueError("Choose a folder containing a regular StemLab.json file.")
        data = read_manifest(manifest)
        audio = folder / "Audio"
        if audio.is_symlink() or audio.is_junction():
            raise ValueError("The project's Audio folder must be local to the project.")
        paths = {}
        for track in data["tracks"]:
            checksum = track["audio"]
            if not regular(audio / checksum):
                raise ValueError("Invalid or missing audio in the project folder.")
            paths[checksum] = audio / checksum
    else:
        files = sorted((p for p in folder.iterdir() if p.suffix.lower() in AUDIO and regular(p)),
                       key=lambda p: p.name.casefold())
        if not files:
            raise ValueError("Choose a StemLab project folder or a folder containing audio tracks.")
        paths = dict(enumerate(files))
        rows = [dict(id=i, audio=i, name=p.stem, gain_db=0, pan=0, mute=0, solo=0) for i, p in paths.items()]
        data = dict(name=folder.name, master=0, tracks=rows)
    base = data["name"].strip()[:100] or "Project"
    name, index = base, 2
    while lib.db.execute("SELECT 1 FROM projects WHERE name=?", (name,)).fetchone():
        suffix = f" ({index})"
        name = base[:100-len(suffix)] + suffix
        index += 1
    return import_snapshot(lib, data, paths, name)
