"""One local writer. Publish files before committing the references to them."""
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from time import time_ns
from uuid import uuid4

import soundfile as sf


def uid():
    return uuid4().hex


class Library:
    def __init__(self, root):
        self.root = Path(root)
        self.staging = self.root / "staging"
        self.staging.mkdir(parents=True, exist_ok=True)
        self.guard = (self.root / "writer.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.guard.seek(0)
                msvcrt.locking(self.guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.guard.close()
            raise RuntimeError("This StemLab library is already open.") from exc
        try:
            self.db = sqlite3.connect(self.root / "stemlab.db", check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self.db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf8"))
            elif version != 1:
                raise RuntimeError("This library needs a newer version of StemLab.")
            self.db.execute("CREATE TABLE IF NOT EXISTS hidden_recents(id TEXT PRIMARY KEY)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS independent_projects(
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE)""")
            # Keep verification data until the physical object is removed, even after a purge.
            self.db.execute("""CREATE TABLE IF NOT EXISTS object_checksums(
                digest TEXT PRIMARY KEY, checksum TEXT NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS project_master(
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                gain_db REAL NOT NULL CHECK(gain_db BETWEEN -60 AND 6))""")
            # A missing override follows the recorded split. NULL explicitly means top level.
            self.db.execute("""CREATE TABLE IF NOT EXISTS track_groups(
                track_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL, group_id TEXT,
                FOREIGN KEY(project_id,track_id) REFERENCES tracks(project_id,id),
                FOREIGN KEY(project_id,group_id) REFERENCES tracks(project_id,id))""")
            # A deleted imported project must not reappear from its legacy manifest.
            self.db.execute("CREATE TABLE IF NOT EXISTS deleted_imports(id TEXT PRIMARY KEY)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS track_instruments(
                track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                instrument TEXT NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS track_colors(
                track_id TEXT PRIMARY KEY REFERENCES tracks(id), color TEXT NOT NULL)""")
        except Exception:
            self.close()
            raise

    def close(self):
        if hasattr(self, "db"):
            self.db.close()
        self.guard.close()

    def path(self, digest):
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid audio identifier")
        return self.root / "objects" / digest[:2] / digest

    def checksum(self, digest):
        row = self.db.execute("SELECT checksum FROM object_checksums WHERE digest=?", (digest,)).fetchone()
        return row[0] if row else digest

    def _publish(self, source, key=None, *, independent=False, expected=None):
        tmp = self.staging / uid()
        sha = hashlib.sha256()
        try:
            with tmp.open("xb") as dest, Path(source).open("rb") as src:
                while chunk := src.read(1024 * 1024):
                    sha.update(chunk)
                    dest.write(chunk)
                dest.flush()
                os.fsync(dest.fileno())
            info = sf.info(tmp)
            if info.channels not in (1, 2) or info.frames <= 0:
                raise ValueError("Choose nonempty mono or stereo audio.")
            checksum = digest = sha.hexdigest()
            if expected is not None and checksum != expected:
                raise ValueError("Stored audio failed verification. Nothing was duplicated.")
            if independent or (key and self.db.execute(
                    "SELECT 1 FROM independent_projects WHERE project_id=?", (key,)).fetchone()):
                digest = hashlib.sha256(f"{key}:{checksum}".encode()).hexdigest()
                # Register before publishing so interrupted copies remain verifiable for cleanup.
                if self.db.in_transaction:
                    raise RuntimeError("Publish audio before editing project metadata.")
                with self.db:
                    self.db.execute("INSERT OR IGNORE INTO object_checksums VALUES (?,?)", (digest, checksum))
            obj = self.path(digest)
            obj.parent.mkdir(exist_ok=True, parents=True)
            if obj.exists():
                with obj.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
                        raise ValueError("Stored audio failed verification. Import stopped.")
            elif os.name == "nt":
                # Windows rename fails if the destination already exists.
                tmp.rename(obj)
            else:
                os.link(tmp, obj)
            return (digest, obj.stat().st_size, info.format, info.samplerate, info.channels, info.frames)
        finally:
            tmp.unlink(missing_ok=True)

    def projects(self):
        return [dict(r) for r in self.db.execute(
            "SELECT id,name FROM projects WHERE archived_at IS NULL ORDER BY updated_at DESC")]

    def set_recent(self, key, visible):
        with self.db:
            if visible:
                self.db.execute("DELETE FROM hidden_recents WHERE id=?", (key,))
            else:
                self.db.execute("INSERT OR IGNORE INTO hidden_recents VALUES (?)", (key,))

    def trash(self):
        return [dict(r) for r in self.db.execute(
            "SELECT id,name FROM projects WHERE archived_at IS NOT NULL ORDER BY archived_at DESC")]

    def set_deleted(self, key, deleted):
        with self.db:
            changed = self.db.execute("""UPDATE projects SET archived_at=?
                WHERE id=? AND (archived_at IS NULL)=?""",
                (time_ns() if deleted else None, key, deleted))
            if not changed.rowcount:
                raise ValueError("Project unavailable.")

    def create(self, name):
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Choose a project name between 1 and 100 characters.")
        key = uid()
        try:
            with self.db:
                self.db.execute("INSERT INTO projects VALUES (?,?,?,NULL)", (key, name, time_ns()))
        except sqlite3.IntegrityError as exc:
            raise ValueError("That project name is already in use. Check Open project and Trash.") from exc
        return key

    def duplicate_project(self, source, name):
        db = self.db
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Choose a project name between 1 and 100 characters.")
        if db.execute("SELECT 1 FROM projects WHERE name=?", (name,)).fetchone():
            raise ValueError("Name already in use. Choose another name or check Trash.")
        if not db.execute("SELECT 1 FROM projects WHERE id=? AND archived_at IS NULL", (source,)).fetchone():
            raise ValueError("Project unavailable.")
        from project_folders import snapshot, import_snapshot
        data, paths = snapshot(self, source)
        return import_snapshot(self, data, paths, name)

    def touch(self, key):
        if not self.db.execute("UPDATE projects SET updated_at=? WHERE id=? AND archived_at IS NULL",
                               (time_ns(), key)).rowcount:
            raise ValueError("Project unavailable")

    def set_instrument(self, track, instrument):
        with self.db:
            if instrument:
                self.db.execute("INSERT OR REPLACE INTO track_instruments VALUES (?, ?)", (track, instrument))
            else:
                self.db.execute("DELETE FROM track_instruments WHERE track_id=?", (track,))

    def tracks(self, key):
        rows = self.db.execute(
            """SELECT t.*, c.color, inst.instrument, op.kind, parent.name AS parent_name,
                CASE WHEN g.track_id IS NULL THEN parent.id ELSE g.group_id END AS group_id, EXISTS(SELECT 1 FROM operation_tracks o
                JOIN operation_tracks output ON output.operation_id=o.operation_id AND output.direction='out'
                JOIN tracks child ON child.id=output.track_id AND child.removed_at IS NULL
                WHERE o.track_id=t.id AND o.direction='in' AND o.role='source') AS is_source
                FROM tracks t
                LEFT JOIN track_instruments inst ON inst.track_id=t.id
                LEFT JOIN track_colors c ON c.track_id=t.id
                LEFT JOIN track_groups g ON g.track_id=t.id
                LEFT JOIN operation_tracks result ON result.track_id=t.id AND result.direction='out'
                LEFT JOIN operations op ON op.id=result.operation_id
                LEFT JOIN operation_tracks input ON input.operation_id=result.operation_id AND input.role='source'
                    AND input.direction='in' AND input.ordinal=0
                LEFT JOIN tracks parent ON parent.id=input.track_id
                WHERE t.project_id=? AND t.removed_at IS NULL ORDER BY t.position""", (key,))
        children = {}
        for row in rows:
            children.setdefault(row["group_id"], []).append(row)
        ordered = []
        pending = list(reversed(children.pop(None, [])))
        while pending:
            row = pending.pop()
            ordered.append(row)
            pending.extend(reversed(children.pop(row["id"], [])))
        if children:
            raise ValueError("Invalid track group or circular nesting.")
        return ordered

    def _positions(self, key, ids):
        # Park active positions below zero to avoid transient UNIQUE collisions.
        self.db.execute("""UPDATE tracks SET position=-position-1
            WHERE project_id=? AND removed_at IS NULL""", (key,))
        self.db.executemany("UPDATE tracks SET position=? WHERE project_id=? AND id=?",
                            [(i, key, tid) for i, tid in enumerate(ids)])

    def reorder(self, key, ids, moved=None, group=None):
        rows = self.tracks(key)
        if len(ids) != len(rows) or set(ids) != {r["id"] for r in rows}:
            raise ValueError("Track list changed. Reopen the project.")
        with self.db:
            self.touch(key)
            if moved is not None:
                if moved not in ids or (group is not None and group not in ids):
                    raise ValueError("Unknown track or group.")
                self.db.execute("""INSERT INTO track_groups(track_id,project_id,group_id)
                    VALUES(?,?,?) ON CONFLICT(track_id) DO UPDATE SET group_id=excluded.group_id""",
                    (moved, key, group))
            self._positions(key, ids)
            if [r["id"] for r in self.tracks(key)] != ids:
                raise ValueError("Keep each group together.")

    def master_gain(self, key):
        row = self.db.execute("SELECT gain_db FROM project_master WHERE project_id=?", (key,)).fetchone()
        return row[0] if row else 0.

    def write_master(self, key, db):
        # Called inside the same transaction as track state on save and undo.
        if type(db) not in (float, int) or not -60 <= db <= 6:
            raise ValueError("Invalid master gain")
        self.db.execute("INSERT OR REPLACE INTO project_master VALUES (?,?)", (key, db))

    def save(self, key, ids, settings, master_db=None):
        if ids != [r["id"] for r in self.tracks(key)] or len(ids) != len(settings):
            raise ValueError("Track list changed. Reopen the project.")
        with self.db:
            self.touch(key)
            if master_db is not None:
                self.write_master(key, master_db)
            self.db.executemany(
                "UPDATE tracks SET gain_db=?,pan=?,mute=?,solo=? WHERE project_id=? AND id=?",
                [(s["gain"], s["pan"], s["mute"], s["solo"], key, tid)
                 for tid, s in zip(ids, settings)])

    def add(self, key, files):
        muted = bool(self.tracks(key))
        rows = [(Path(f), dict(id=uid(), name=Path(f).stem, mute=muted)) for f in files]
        self._import(key, rows)

    def session_name(self, manifest):
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        name = str(data.get("name", "")).strip()
        if not name.strip("? "):
            name = "Studio session"
        if self.db.execute("SELECT 1 FROM projects WHERE name=?", (name,)).fetchone():
            name += " " + manifest.stem[:6]
        return name

    def legacy(self, manifest):
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        key = data["id"]
        if self.db.execute("SELECT 1 FROM projects WHERE id=?", (key,)).fetchone():
            return key
        rows = []
        for t in data["tracks"]:
            if not re.fullmatch("[a-f0-9]{32}", t["id"]):
                raise ValueError("Invalid legacy track ID")
            t["pan"] = t.get("pan", 0) / 100
            rows.append((manifest.parent / "Audio" / (t["id"]+".wav"), t))
        self._import(key, rows, self.session_name(manifest))
        return key

    def save_split(self, key, parent, folder, metadata):
        source = next(r for r in self.tracks(key) if r["id"] == parent)
        rows = [(folder / f"{i}.wav", dict(id=uid(), name=stem.replace("-", " ").capitalize(),
                 gain=source["gain_db"], pan=source["pan"], solo=source["solo"],
                 parent=parent, via=metadata["model"], role=stem))
                for i,stem in enumerate(metadata["stems"])]
        self._import(key, rows, metadata=metadata)
        return [t["id"] for _,t in rows]

    def save_pitch(self, key, files, semitones):
        parents = {r["id"]: r for r in self.tracks(key)}
        rows = []
        for parent, path in files.items():
            source = parents[parent]
            suffix = f" ({semitones:+d} st)"
            rows.append((path, dict(id=uid(), parent=parent, via="Signalsmith Stretch",
                name=source["name"][:100-len(suffix)]+suffix, gain=source["gain_db"],
                pan=source["pan"], mute=source["mute"], solo=source["solo"],
                instrument=source["instrument"], role="shifted")))
        self._import(key, rows, metadata=dict(kind="pitch_shift", semitones=semitones))
        return [t["id"] for _, t in rows]

    def _import(self, key, rows, new_name=None, metadata=None):
        staged = [(self._publish(path, key), t) for path, t in rows]
        with self.db:
            if new_name:
                self.db.execute("INSERT INTO projects VALUES (?,?,?,NULL)", (key, new_name, time_ns()))
            self.touch(key)
            if metadata:
                children = {}
                for _, t in rows:
                    children.setdefault(t["parent"], []).append(t["id"])
                order = []
                for current in self.tracks(key):
                    order.append(current["id"])
                    order.extend(children.get(current["id"], []))
            pos = self.db.execute("SELECT coalesce(max(position),-1)+1 FROM tracks WHERE project_id=? AND removed_at IS NULL",
                                  (key,)).fetchone()[0]
            groups = {}
            for asset, t in staged:
                self.db.execute("INSERT INTO assets VALUES (?,?,?,?,?,?) ON CONFLICT(digest) DO NOTHING", asset)
                self.db.execute("INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                                (t["id"], key, asset[0], t["name"], pos, t.get("gain", 0),
                                 t.get("pan", 0), t.get("mute", False), t.get("solo", False)))
                pos += 1
                if t.get("instrument"):
                    self.db.execute("INSERT INTO track_instruments VALUES (?,?)", (t["id"], t["instrument"]))
                parent = t.get("parent")
                groups.setdefault((parent, t.get("via") if parent else None), []).append(t)
            if metadata:
                self._positions(key, order)
            for (parent, model), outputs in groups.items():
                op = uid()
                if metadata:
                    self.db.execute("UPDATE tracks SET mute=1,solo=0 WHERE project_id=? AND id=?",
                                    (key, parent))
                kind = metadata.get("kind", "separate") if metadata else ("external_split" if parent else "import")
                self.db.execute("""INSERT INTO operations
                    (id,project_id,kind,model,model_version,settings,created_at) VALUES (?,?,?,?,?,?,?)""",
                    (op, key, kind, model, (metadata or {}).get("sha256"), json.dumps(metadata or {}), time_ns()))
                if parent:
                    self.db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'in',0,'source')",
                                    (key, op, parent))
                for i, t in enumerate(outputs):
                    self.db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'out',?,?)",
                                    (key, op, t["id"], i, t.get("role", t["name"])))


def commit_edit(lib, key, rows, assets, inputs, kind, settings, input_roles, output_roles,
                merged=None, name=None):
    # New IDs keep cached waveforms and analysis attached to the correct audio.
    db, op = lib.db, uid()
    replacements = {tid: uid() for tid in assets}
    with db:
        lib.touch(key)
        db.execute("INSERT INTO operations(id,project_id,kind,settings,created_at) VALUES (?,?,?,?,?)",
                   (op, key, kind, json.dumps(settings), time_ns()))
        for i, tid in enumerate(inputs):
            role = input_roles[i]
            db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'in',?,?)", (key, op, tid, i, role))
        for i, (old, new) in enumerate(replacements.items()):
            db.execute("INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?)", assets[old])
            db.execute("UPDATE tracks SET removed_at=?,position=1000000000+rowid WHERE id=?", (time_ns(), old))
            db.execute("""INSERT INTO tracks SELECT ?,project_id,?,name,?,gain_db,pan,mute,solo,NULL
                          FROM tracks WHERE id=?""", (new, assets[old][0], rows[old]["position"], old))
            for table, column in (("track_colors", "color"), ("track_instruments", "instrument")):
                db.execute(f"INSERT INTO {table} SELECT ?,{column} FROM {table} WHERE track_id=?", (new, old))
            role = output_roles[i]
            db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'out',?,?)", (key, op, new, i, role))
        for tid, row in rows.items():
            group = row["group_id"]
            if tid in replacements or group in replacements:
                db.execute("INSERT OR REPLACE INTO track_groups VALUES (?,?,?)",
                           (replacements.get(tid, tid), key, replacements.get(group, group)))
        if merged:
            tid = uid()
            group = rows[inputs[0]]["group_id"]
            if any(rows[k]["group_id"] != group for k in inputs):
                group = None
            pos = max(r["position"] for r in rows.values()) + 1
            db.execute("INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?)", merged)
            db.execute("INSERT INTO tracks VALUES (?,?,?,?,?,0,0,?,0,NULL)",
                       (tid, key, merged[0], name, pos, int(settings["mode"] == "copy")))
            db.execute("INSERT INTO track_groups VALUES (?,?,?)", (tid, key, group))
            db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'out',?,'result')",
                       (key, op, tid, len(replacements)))
            return tid
    return replacements
