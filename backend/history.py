"""In-memory project history. Only mutable mixer metadata goes on the stack."""
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from time import time_ns


@dataclass(frozen=True)
class Entry:
    track: str
    name: str
    color: str | None
    group: str | None
    gain: float
    pan: float
    mute: bool
    solo: bool
    row: dict | None = None


def snapshot(lib, key, live=None):
    rows = lib.tracks(key)
    if live is None:
        live = [dict(gain=r["gain_db"], pan=r["pan"], mute=r["mute"], solo=r["solo"])
                for r in rows]
    return tuple(Entry(r["id"], r["name"], r["color"], r["group_id"], **s, row={k:v for k,v in r.items() if k not in ("position","parent_name","is_source")} if hasattr(lib, "restore") else None)
                 for r, s in zip(rows, live, strict=True))


def restore(lib, key, entries, master_db):
    if hasattr(lib, "restore"):
        return lib.restore(key, entries, master_db)
    # Immutable asset and operation rows survive removal. Reactivate the same IDs.
    db = lib.db
    with db:
        lib.touch(key)
        lib.write_master(key, master_db)
        db.execute("""UPDATE tracks SET position=1000000000+rowid,removed_at=?
                      WHERE project_id=? AND removed_at IS NULL""", (time_ns(), key))
        for i, item in enumerate(entries):
            if not db.execute("""UPDATE tracks SET position=?,name=?,gain_db=?,pan=?,mute=?,solo=?,
                    removed_at=NULL WHERE project_id=? AND id=?""",
                    (i, item.name, item.gain, item.pan, item.mute, item.solo, key, item.track)).rowcount:
                raise ValueError("Track history is unavailable.")
            db.execute("INSERT OR REPLACE INTO track_groups VALUES (?,?,?)",
                       (item.track, key, item.group))
            if item.color:
                db.execute("INSERT OR REPLACE INTO track_colors VALUES (?,?)", (item.track, item.color))
            else:
                db.execute("DELETE FROM track_colors WHERE track_id=?", (item.track,))
        if snapshot(lib, key) != entries:
            raise ValueError("Could not restore track layout.")


class History:
    def __init__(self):
        self.undo = deque(maxlen=100)
        self.redo = deque(maxlen=100)
        self.gesture = None

    def labels(self):
        return {name: stack[-1][0] if stack else "" for name, stack in
                (("undo", self.undo), ("redo", self.redo))}

    @contextmanager
    def record(self, lib, key, label, live=None, gesture=None, master_db=None):
        if gesture is not None and gesture == self.gesture:
            yield
            return
        before = snapshot(lib, key, live)
        master = lib.master_gain(key) if master_db is None else master_db
        yield
        if live is None and before == snapshot(lib, key) and master == lib.master_gain(key):
            return
        self.undo.append((label, before, master))
        self.redo.clear()
        self.gesture = gesture

    def step(self, lib, key, direction):
        if direction not in ("undo", "redo"):
            raise ValueError("Unknown history action.")
        src, dest = (self.undo, self.redo) if direction == "undo" else (self.redo, self.undo)
        if not src:
            return None
        current = snapshot(lib, key)
        master = lib.master_gain(key)
        label, target, target_master = src[-1]
        restore(lib, key, target, target_master)
        src.pop()
        dest.append((label, current, master))
        self.gesture = None
        return label
