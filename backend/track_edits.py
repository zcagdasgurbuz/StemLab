"""Transactional mixer edits. Group membership is independent of audio provenance."""
import json
import re
from time import time_ns
from storage import uid


def edit_tracks(lib, key, ids, action, name="", color=None, audio=None, levels=True):
    rows = {r["id"]: r for r in lib.tracks(key)}
    if not ids or len(set(ids)) != len(ids) or not set(ids) <= rows.keys():
        raise ValueError("Select tracks in the current project.")
    first = rows[ids[0]]
    name = name.strip()
    if action in ("edit", "merge") and not 1 <= len(name) <= 100:
        raise ValueError("Choose a name between 1 and 100 characters.")
    if action in ("edit", "duplicate") and len(ids) != 1:
        raise ValueError("Choose one track.")
    if hasattr(lib, "edit"):
        return lib.edit(key, ids, action, name, color, audio, levels)
    if action == "merge" and len(ids) >= 2:
        asset = lib._publish(audio, key)
    db = lib.db
    with db:
        lib.touch(key)
        if action == "edit":
            db.execute("UPDATE tracks SET name=? WHERE id=?", (name, ids[0]))
            if color is None:
                db.execute("DELETE FROM track_colors WHERE track_id=?", (ids[0],))
            elif re.fullmatch("#[0-9a-fA-F]{6}", color):
                db.execute("INSERT OR REPLACE INTO track_colors VALUES (?,?)", (ids[0], color))
            else:
                raise ValueError("Invalid track color.")
            return ids[0]

        if action == "remove":
            removed = set(ids)
            remaining = [k for k in rows if k not in removed]
            for k in remaining:
                parent = rows[k]["group_id"]
                if parent in removed:
                    while parent in removed:
                        parent = rows[parent]["group_id"]
                    db.execute("INSERT OR REPLACE INTO track_groups VALUES (?,?,?)", (k, key, parent))
            # Keep tombstones outside the active and temporary reorder ranges.
            db.executemany("UPDATE tracks SET removed_at=?,position=1000000000+rowid WHERE id=?",
                           [(time_ns(), k) for k in ids])
            lib._positions(key, remaining)
            return remaining[min(list(rows).index(ids[0]), len(remaining)-1)] if remaining else None

        if action == "merge" and len(ids) >= 2:
            db.execute("INSERT INTO assets VALUES (?,?,?,?,?,?) ON CONFLICT(digest) DO NOTHING", asset)
            digest, gain, pan = asset[0], 0, 0
        elif action == "duplicate":
            name = first["name"][:95] + " copy"
            digest, gain, pan = first["digest"], first["gain_db"], first["pan"]
        else:
            raise ValueError("Choose at least two tracks to merge.")

        tid, op = uid(), uid()
        group = first["group_id"] if all(rows[k]["group_id"] == first["group_id"] for k in ids) else None
        pos = max(r["position"] for r in rows.values()) + 1
        db.execute("INSERT INTO tracks VALUES (?,?,?,?,?,?,?,1,0,NULL)",
                   (tid, key, digest, name, pos, gain, pan))
        db.execute("INSERT INTO track_groups VALUES (?,?,?)", (tid, key, group))
        controls = [dict(gain=rows[k]["gain_db"], pan=rows[k]["pan"]) for k in ids] if levels else []
        db.execute("""INSERT INTO operations(id,project_id,kind,settings,created_at)
                   VALUES (?,?,?,?,?)""", (op, key, action, json.dumps(dict(controls=controls)), time_ns()))
        db.executemany("INSERT INTO operation_tracks VALUES (?,?,?,'in',?,'input')",
                       [(key, op, k, i) for i, k in enumerate(ids)])
        db.execute("INSERT INTO operation_tracks VALUES (?,?,?,'out',0,'result')", (key, op, tid))
        if action == "duplicate":
            order = list(rows)
            order.insert(order.index(ids[0])+1, tid)
            lib._positions(key, order)
        return tid
