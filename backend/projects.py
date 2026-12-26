"""Project folders own all audio and edits. The app index is only a list of shortcuts."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from time import time_ns

from project_io import (blob, building, checksum, destination, encode, linked, lock, ordered,
                        publish, read, report, uid, validate, write)


def track(name, digest, **changes):
    row = dict(id=uid(), name=name, digest=digest, gain_db=0, pan=0, mute=False, solo=False,
               color=None, instrument=None, group_id=None, source=None, kind="import")
    row.update(changes)
    return row


def identifier(folder):
    return sha256(os.path.normcase(str(folder.resolve())).encode()).hexdigest()


class Library:
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.default_home = Path(home) if home else self.root / "Projects"
        self.home = self.default_home
        try:
            prefs = json.loads((self.root / "preferences.json").read_bytes())
            custom = prefs.get("project_folder") if isinstance(prefs, dict) else None
            if isinstance(custom, str) and Path(custom).is_absolute():
                self.home = Path(custom)
        except (OSError, ValueError):
            pass
        self.staging = self.root / "staging"
        self.staging.mkdir(parents=True, exist_ok=True)
        self.guard = lock(self.root / "writer.lock")
        self.index = self.root / "recent-projects.json"
        self.active = self.handle = self.doc = self.raw = None
        self.warnings = []
        try:
            self.entries = json.loads(self.index.read_bytes()) if self.index.exists() else {}
            if not isinstance(self.entries, dict):
                raise ValueError("Invalid project shortcuts.")
        except (ValueError, UnicodeError):
            self.index.rename(self.root / ("recent-projects-" + uid() + ".broken"))
            self.entries = {}
        if self.home.is_dir():
            for p in self.home.glob("*.stemlab"):
                if not linked(p) and identifier(p) not in self.entries and (p / "project.json").is_file():
                    try:
                        self.register(p, json.loads((p / "project.json").read_bytes()), recent=False)
                    except (OSError, ValueError, KeyError, TypeError):
                        self.warnings.append(f"Could not read {p.name}.")

    def close(self):
        self.activate(None)
        self.guard.close()

    def folder(self, key):
        return Path(self.entries[key]["path"])

    def register(self, folder, doc, recent=True, archived=False, hidden=False):
        folder = folder.resolve()
        key = identifier(folder)
        size = sum(p.stat().st_size for p in (blob(folder, "audio", d) for d in
                   {r["digest"] for r in doc["tracks"]}) if p.is_file())
        for old, entry in list(self.entries.items()):
            if old != key and entry.get("projectId") == doc["id"] and not Path(entry["path"]).exists():
                del self.entries[old]
        self.entries[key] = dict(id=key, projectId=doc["id"], name=doc["name"], path=str(folder), audioBytes=size,
                                 hiddenRecent=hidden, archived=archived,
                                 updated=time_ns() if recent else (folder / "project.json").stat().st_mtime_ns)
        self.sync()
        return key

    def sync(self):
        write(self.index, encode(self.entries))

    def projects(self, archived=False):
        return sorted((dict(p) for p in self.entries.values() if p["archived"] == archived),
                      key=lambda p: p["updated"], reverse=True)

    def trash(self):
        return self.projects(True)

    def set_recent(self, key, visible):
        self.entries[key]["hiddenRecent"] = not visible
        self.sync()

    def set_deleted(self, key, deleted):
        self.entries[key]["archived"] = deleted
        self.sync()

    def activate(self, key):
        if key == self.active:
            return
        handle = doc = raw = None
        if key:
            folder = self.folder(key)
            if not folder.is_dir():
                raise ValueError("Folder not found. Use Open folder to locate the project.")
            handle = lock(folder / ".writer.lock")
            try:
                doc, raw = read(folder, self.warnings)
                self.register(folder, doc, hidden=self.entries[key]["hiddenRecent"])
            except Exception:
                handle.close()
                raise
        if self.handle:
            self.handle.close()
        self.active, self.handle, self.doc, self.raw = key, handle, doc, raw

    @contextmanager
    def access(self, key, edit=False):
        if not key or self.entries[key]["archived"]:
            raise ValueError("Project unavailable.")
        folder = self.folder(key)
        current = self.active == key
        guard = None if current else lock(folder / ".writer.lock")
        try:
            doc, raw = (self.doc, self.raw) if current else read(folder, self.warnings)
            draft = deepcopy(doc) if edit else doc
            yield draft
            if edit:
                data = encode(validate(draft))
                if data != raw:
                    path = folder / "project.json"
                    if path.read_bytes() != raw:
                        raise ValueError("Project changed on disk. Reopen before saving.")
                    write(folder / "project.previous.json", raw)
                    write(path, data)
                    if current:
                        self.doc, self.raw = draft, data
                    if [r["digest"] for r in doc["tracks"]] != [r["digest"] for r in draft["tracks"]]:
                        self.register(folder, draft, hidden=self.entries[key]["hiddenRecent"])
        finally:
            if guard:
                guard.close()

    def make(self, name, parent=None, files=(), template=None, source=None, unique=False, register=True):
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Choose a name between 1 and 100 characters.")
        target = destination(Path(parent or self.home), name, unique)
        doc = deepcopy(template) if template else dict(version=2, tracks=[], master=0)
        doc.pop("migratedFrom", None)
        doc.update(name=name, id=uid())
        with building(target) as folder:
            if source:
                for digest in {r["digest"] for r in doc["tracks"]}:
                    publish(folder, blob(source, "audio", digest), digest)
                for r in doc["tracks"]:
                    if a := r.get("analysis"):
                        path = blob(source, "analysis", a["result"])
                        if checksum(path) != a["result"]:
                            raise ValueError("Analysis file failed verification.")
                        write(blob(folder, "analysis", a["result"]), path.read_bytes())
            for path in files:
                doc["tracks"].append(track(path.stem, publish(folder, path)))
            write(folder / "project.json", encode(validate(doc)))
        return self.register(target, doc) if register else target

    def create(self, name, parent=None):
        return self.make(name, parent)

    def duplicate_project(self, source, name, parent=None):
        with self.access(source) as doc:
            return self.make(name, parent or self.folder(source).parent, template=doc, source=self.folder(source))

    def open_folder(self, folder):
        folder = Path(folder).resolve()
        if (folder / "project.json").exists() or (folder / "project.previous.json").exists():
            key = identifier(folder)
            if self.active == key:
                self.set_recent(key, True)
                return key
            with lock(folder / ".writer.lock"):
                doc, _ = read(folder, self.warnings)
                return self.register(folder, doc)
        from migration import import_folder
        return import_folder(self, folder)

    def path(self, digest, key=None):
        return blob(self.folder(key or self.active), "audio", digest)

    def _publish(self, path, key):
        return (publish(self.folder(key), Path(path)),)

    def tracks(self, key):
        if not key:
            return []
        with self.access(key) as doc:
            names = {r["id"]: r["name"] for r in doc["tracks"]}
            parents = {r.get("source") for r in doc["tracks"]}
            return [dict(r, position=i, parent_name=names.get(r.get("source")), is_source=r["id"] in parents)
                    for i, r in enumerate(doc["tracks"])]

    def master_gain(self, key):
        if not key:
            return 0
        with self.access(key) as doc:
            return doc["master"]

    def save(self, key, ids, settings, master_db=None):
        with self.access(key, True) as doc:
            if ids != [r["id"] for r in doc["tracks"]]:
                raise ValueError("Track list changed. Reopen the project.")
            for r, s in zip(doc["tracks"], settings, strict=True):
                r.update(gain_db=s["gain"], pan=s["pan"], mute=s["mute"], solo=s["solo"])
            if master_db is not None:
                doc["master"] = master_db

    def set_track_height(self, key, tid, height):
        if height is not None and (type(height) is not int or not 74 <= height <= 480):
            raise ValueError("Invalid track height.")
        with self.access(key, True) as doc:
            row = next((r for r in doc["tracks"] if r["id"] == tid), None)
            if row is None:
                raise ValueError("Track no longer exists.")
            if height is None:
                row.pop("height", None)
            else:
                row["height"] = height

    def reorder(self, key, ids, moved=None, group=None):
        with self.access(key, True) as doc:
            rows = {r["id"]: r for r in doc["tracks"]}
            if len(ids) != len(rows) or set(ids) != set(rows):
                raise ValueError("Track list changed.")
            if moved is not None:
                rows[moved]["group_id"] = group
            doc["tracks"] = [rows[k] for k in ids]

    def set_instrument(self, tid, instrument):
        with self.access(self.active, True) as doc:
            next(r for r in doc["tracks"] if r["id"] == tid)["instrument"] = instrument or None

    def add(self, key, files):
        with self.access(key, True) as doc:
            muted = bool(doc["tracks"])
            for file in files:
                path = Path(file)
                doc["tracks"].append(track(path.stem, publish(self.folder(key), path), mute=muted))

    def children(self, key, inputs, kind, metadata):
        ids = []
        with self.access(key, True) as doc:
            rows = {r["id"]: r for r in doc["tracks"]}
            additions = {}
            for parent, path, name in inputs:
                r = rows[parent]
                shift = kind == "pitch_shift"
                child = track(name, publish(self.folder(key), path), group_id=parent, source=parent,
                              kind=kind, gain_db=r["gain_db"], pan=r["pan"], solo=r["solo"],
                              mute=r["mute"] if shift else False, instrument=r["instrument"] if shift else None,
                              settings=metadata)
                ids.append(child["id"])
                additions.setdefault(parent, []).append(child)
            result = []
            for r in rows.values():
                result.append(r)
                if r["id"] in additions:
                    r.update(mute=True, solo=False)
                    result.extend(additions[r["id"]])
            doc["tracks"] = result
        return ids

    def save_split(self, key, parent, folder, metadata):
        inputs = [(parent, folder / f"{i}.wav", stem.replace("-", " ").capitalize())
                  for i, stem in enumerate(metadata["stems"])]
        return self.children(key, inputs, "separate", metadata)

    def save_pitch(self, key, files, semitones):
        names = {r["id"]: r["name"] for r in self.tracks(key)}
        suffix = f" ({semitones:+d} st)"
        inputs = [(tid, path, names[tid][:100-len(suffix)] + suffix) for tid, path in files.items()]
        return self.children(key, inputs, "pitch_shift", dict(semitones=semitones))

    def edit(self, key, ids, action, name, color, audio, levels):
        with self.access(key, True) as doc:
            rows = {r["id"]: r for r in doc["tracks"]}
            first = rows[ids[0]]
            if action == "edit":
                first.update(name=name, color=color or None)
                return first["id"]
            if action == "remove":
                remaining = [r for k, r in rows.items() if k not in ids]
                for row in remaining:
                    while row["group_id"] in ids:
                        row["group_id"] = rows[row["group_id"]]["group_id"]
                doc["tracks"] = remaining
                return remaining[min(list(rows).index(ids[0]), len(remaining)-1)]["id"] if remaining else None
            if action == "duplicate":
                new = dict(first, id=uid(), name=first["name"][:95]+" copy", mute=True, solo=False,
                           source=None, kind="duplicate", inputs=ids)
                doc["tracks"].insert(list(rows).index(ids[0])+1, new)
            elif action == "merge" and len(ids) >= 2:
                group = first["group_id"]
                if any(rows[k]["group_id"] != group for k in ids):
                    group = None
                new = track(name, publish(self.folder(key), audio), kind="merge", group_id=group,
                            mute=True, inputs=ids, levels=levels)
                doc["tracks"] = ordered(doc["tracks"] + [new])
            else:
                raise ValueError("Choose at least two tracks to merge.")
            return new["id"]

    def replace_audio(self, key, assets, inputs, kind, settings, merged, name):
        replacements = {tid: uid() for tid in assets}
        with self.access(key, True) as doc:
            rows = {r["id"]: r for r in doc["tracks"]}
            for tid, r in rows.items():
                if tid in assets:
                    r.update(id=replacements[tid], digest=assets[tid][0], kind=kind, settings=settings, inputs=inputs)
                    r.pop("analysis", None)
                for field in ("group_id", "source"):
                    if r.get(field) in replacements:
                        r[field] = replacements[r[field]]
            if merged:
                groups = {rows[k]["group_id"] for k in inputs}
                new = track(name, merged[0], kind=kind, inputs=inputs, settings=settings,
                            mute=settings["mode"]=="copy", group_id=groups.pop() if len(groups)==1 else None)
                doc["tracks"] = ordered(doc["tracks"] + [new])
                return new["id"]
        return replacements

    def restore(self, key, entries, master):
        with self.access(key, True) as doc:
            current = {r["id"]: r for r in doc["tracks"]}
            doc["tracks"] = [dict(current.get(e.track, e.row), name=e.name, color=e.color, group_id=e.group,
                                  gain_db=e.gain, pan=e.pan, mute=e.mute, solo=e.solo) for e in entries]
            doc["master"] = master

    def analysis_rows(self, key):
        if not key:
            return
        with self.access(key) as doc:
            for row in doc["tracks"]:
                a = row.get("analysis")
                if not a:
                    continue
                try:
                    path = blob(self.folder(key), "analysis", a["result"])
                    raw = path.read_bytes()
                    if sha256(raw).hexdigest() != a["result"]:
                        raise ValueError("Analysis checksum mismatch.")
                    params = json.loads(a["config"])
                    if not (isinstance(params, dict) and "version" in params and
                            isinstance(params.get("tasks"), list) and isinstance(json.loads(a["overrides"]), dict)):
                        raise ValueError("Invalid analysis settings.")
                    record = (row["id"], a["config"], a["overrides"], a["reference"], raw,
                              a["timing_mode"], row.get("kind") == "import")
                except (OSError, ValueError, KeyError, TypeError):
                    message = f"Could not read analysis for {row['name']} in {doc['name']}. Run Analyze again."
                    if message not in self.warnings:
                        self.warnings.append(message)
                    continue
                yield record

    def cache_file(self, key, digest, config):
        token = sha256((digest+config).encode()).hexdigest()
        return blob(self.folder(key), "cache", token)

    def save_analysis(self, key, tid, digest, config, overrides, reference, independent, result, cached):
        with self.access(key, True) as doc:
            row = next((r for r in doc["tracks"] if r["id"] == tid and r["digest"] == digest), None)
            if not row:
                raise ValueError("Analysis source removed. Results were not saved.")
            cache = self.cache_file(key, digest, config)
            if not isinstance(result, dict):
                raise ValueError("Invalid analysis result.")
            token = report(self.folder(key), result)
            if not cached:
                write(cache, encode(result))
            for r in doc["tracks"]:
                a = r.get("analysis")
                if not isinstance(a, dict):
                    continue
                if reference and a.get("reference"):
                    a.update(reference=False, timing_mode="inherit")
                if r["digest"] == digest and a.get("config") == config:
                    a["result"] = token
            mode = "project" if reference else "independent" if independent else "inherit"
            row["analysis"] = dict(config=config, overrides=json.dumps(overrides), reference=reference,
                                   timing_mode=mode, result=token)
