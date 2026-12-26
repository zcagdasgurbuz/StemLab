"""Storage accounting and explicit collection under the desktop command lock."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import stat
import re

from separator_catalog import CACHE, FOLDER


def linked(path):
    return path.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(path)


def folder_size(root):
    if linked(root):
        return 0
    total = 0
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not linked(Path(base) / d)]
        for name in files:
            path = Path(base) / name
            try:
                if not linked(path):
                    total += path.stat().st_size
            except FileNotFoundError:
                continue  # A cache entry expired or a download completed.
    return total


def objects(lib):
    root = lib.root / "objects"
    if not root.exists() or linked(root):
        return
    for bucket in root.iterdir():
        if not re.fullmatch("[a-f0-9]{2}", bucket.name) or linked(bucket) or not bucket.is_dir():
            continue
        for path in bucket.iterdir():
            if (re.fullmatch("[a-f0-9]{64}", path.name) and path == lib.path(path.name)
                    and not linked(path) and path.is_file()):
                yield path


def abandoned_imports(lib):
    # _publish uses a random 32-hex filename. Worker scratch directories
    # and unrelated files are deliberately outside this cleanup policy.
    if linked(lib.staging):
        return
    for path in lib.staging.iterdir():
        if re.fullmatch("[a-f0-9]{32}", path.name) and not linked(path) and path.is_file():
            yield path


def identity(path):
    info = path.stat()
    return f"{info.st_dev}-{info.st_ino}-{info.st_mtime_ns}-{info.st_size}"


def inventory(lib):
    # Every persisted track, including tombstones, protects its audio.
    # Undo and redo only reactivate existing rows.
    rows = lib.db.execute("SELECT project_id, digest, name, removed_at FROM tracks")
    projects = {key: dict(id=key, name=name, trash=deleted is not None, size=0, shared=0, tracks=0, removed=0)
                for key, name, deleted in lib.db.execute("SELECT id,name,archived_at FROM projects ORDER BY name")}
    owners = defaultdict(set)
    labels = defaultdict(set)
    uses = defaultdict(int)
    active = set()
    for key, digest, name, removed in rows:
        labels[digest].add(name)
        owners[digest].add(key)
        if removed is None:
            projects[key]["tracks"] += 1
            uses[digest] += 1
            if not projects[key]["trash"]:
                active.add(digest)
        else:
            projects[key]["removed"] += 1

    assets = []
    for path in objects(lib):
        digest = path.name
        size = path.stat().st_size
        keys = owners[digest]
        for key in keys:
            projects[key]["size"] += size
            if len(keys) > 1:
                projects[key]["shared"] += size
        # Assign each physical copy to its highest-priority use.
        if digest in active:
            status = "Active"
        elif uses[digest]:
            status = "Trash only"
        else:
            status = "Removed tracks" if keys else "Unused"
        assets.append(dict(digest=digest, size=size, names=sorted(labels[digest]),
                           projects=sorted(projects[k]["name"] for k in keys), owners=sorted(keys),
                           status=status, copies=uses[digest], stamp=identity(path)))
    assets.sort(key=lambda a: (-a["size"], a["digest"]))
    staging = [dict(digest=p.name, size=p.stat().st_size, stamp=identity(p),
                    names=["Abandoned import"]) for p in abandoned_imports(lib)]
    return dict(assets=assets, staging=staging, projects=list(projects.values()),
                audio=sum(a["size"] for a in assets),
                saved=sum(a["size"] * max(0, a["copies"]-1) for a in assets),
                missing=len(set(owners) - {a["digest"] for a in assets}))


def report(lib):
    result = inventory(lib)
    result["models"] = folder_size(lib.root / "models") + folder_size(FOLDER) + folder_size(CACHE / "analysis-models")
    result["cache"] = sum(folder_size(p) for p in (lib.root / "WebView", lib.staging, CACHE / "uv"))
    return result


def cleanup(lib, preview):
    # Never accept a file path. Rebuild the complete candidate set before deleting anything.
    usage = inventory(lib)
    candidates = [a for a in usage["assets"] if a["status"] == "Unused"] + usage["staging"]
    current = {a["digest"]: a["stamp"] for a in candidates}
    if not current or current != preview:
        raise ValueError("Storage changed. Refresh and review unused audio again.")
    return remove_verified(lib, candidates)


def trash_plan(lib, key):
    """Compute the union for Empty Trash, counting shared files only once."""
    usage = inventory(lib)
    projects = [p for p in usage["projects"] if p["trash"] and (key is None or p["id"] == key)]
    if not projects:
        raise ValueError("Project is no longer in Trash. Refresh Storage.")
    selected = {p["id"] for p in projects}
    files = [a for a in usage["assets"] if a["owners"] and set(a["owners"]) <= selected]
    return dict(projects=projects, files={a["digest"]: a["stamp"] for a in files},
                size=sum(a["size"] for a in files)), files


def purge_trash(lib, key, preview):
    # Commit references first. Interrupted file removal leaves collectible orphans.
    db = lib.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        plan, candidates = trash_plan(lib, key)
        if preview != plan:
            raise ValueError("Trash changed. Review the deletion again.")
        for project in plan["projects"]:
            args = (project["id"],)
            db.execute("DELETE FROM track_colors WHERE track_id IN (SELECT id FROM tracks WHERE project_id=?)", args)
            for table in ("track_groups", "operation_tracks", "operations", "tracks"):
                db.execute(f"DELETE FROM {table} WHERE project_id=?", args)
            db.execute("DELETE FROM projects WHERE id=? AND archived_at IS NOT NULL", args)
            db.execute("INSERT OR IGNORE INTO deleted_imports VALUES (?)", args)
        db.executemany("DELETE FROM assets WHERE digest=?", [(a["digest"],) for a in candidates])
    return remove_verified(lib, candidates)


def remove_verified(lib, candidates):
    removed = failed = 0
    for item in candidates:
        digest, size = item["digest"], item["size"]
        staged = len(digest) == 32
        path = lib.staging / digest if staged else lib.path(digest)
        try:
            if any(linked(p) for p in (path.parent.parent, path.parent, path)):
                raise ValueError("Unexpected link")
            if not stat.S_ISREG(path.lstat().st_mode) or identity(path) != item["stamp"]:
                raise ValueError("File changed")
            with path.open("rb") as stream:
                if not staged and hashlib.file_digest(stream, "sha256").hexdigest() != lib.checksum(digest):
                    raise ValueError("Unexpected content")
            path.unlink()
            if not staged:
                with lib.db:
                    lib.db.execute("DELETE FROM object_checksums WHERE digest=?", (digest,))
            removed += size
        except (OSError, ValueError):
            failed += 1

    return dict(removed=removed, failed=failed)
