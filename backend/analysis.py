"""Per-asset analysis cache and project-specific display choices."""
import json
import math
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_models

VERSION = 1
TASKS = {"tempo", "harmony", "notes"}
KEYS = {f"{root} {mode}" for root in "C C# D D# E F F# G G# A A# B".split()
        for mode in ("major", "minor")}


def validate(tasks, overrides):
    if not isinstance(tasks, list) or not tasks or not set(tasks) <= TASKS:
        raise ValueError("Choose at least one analysis.")
    limits = {"bpm": (20, 400), "offset": (0, 3600), "tuning": (400, 480)}
    for key, value in overrides.items():
        if key == "key" and value in KEYS:
            continue
        if key == "meter" and value in ("2/4", "3/4", "4/4", "5/4", "6/8", "7/8", "12/8"):
            continue
        if key in limits and type(value) in (float, int) and math.isfinite(value):
            if limits[key][0] <= value <= limits[key][1]:
                continue
        raise ValueError(f"Invalid setting for {key}.")


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS analysis_cache(
        digest TEXT REFERENCES assets ON DELETE CASCADE, config TEXT, result TEXT NOT NULL,
        PRIMARY KEY(digest,config))""")
    db.execute("""CREATE TABLE IF NOT EXISTS track_analysis(
        track_id TEXT PRIMARY KEY REFERENCES tracks ON DELETE CASCADE,
        config TEXT NOT NULL, overrides TEXT NOT NULL, reference INTEGER NOT NULL)""")


def view(db, key):
    rows = db.execute("""SELECT t.id, a.config, a.overrides, a.reference, c.result
        FROM tracks t JOIN track_analysis a ON t.id=a.track_id
        JOIN analysis_cache c ON c.digest=t.digest AND c.config=a.config
        WHERE t.project_id=? AND t.removed_at IS NULL""", (key,))
    data = {}
    for tid, config, overrides, reference, result in rows:
        params = json.loads(config)
        if params["version"] == VERSION:
            data[tid] = dict(neural="engine" in params, tasks=params["tasks"],
                             overrides=json.loads(overrides), reference=bool(reference), result=json.loads(result))
    return data


def run(bridge, key, track, tasks, overrides, reference, neural=False, force=False):
    validate(tasks, overrides)
    params = dict(version=VERSION, tasks=sorted(set(tasks)), tuning=overrides.get("tuning"))
    python = sys.executable
    if neural and set(tasks) & {"tempo", "harmony"}:
        if not analysis_models.ready():
            raise ValueError("Install the analysis models or select the built-in engine.")
        params["engine"] = analysis_models.ENGINE
        python = str(analysis_models.PYTHON)
    config = json.dumps(params)
    lib = bridge._library
    with bridge._commands:
        if bridge._analysis_worker or key != bridge._key or track not in bridge._ids:
            raise ValueError("Analysis in progress or selection changed.")
        digest = lib.db.execute("SELECT digest FROM tracks WHERE id=?", (track,)).fetchone()[0]
        cached = not force and lib.db.execute(
            "SELECT 1 FROM analysis_cache WHERE digest=? AND config=?", (digest, config)).fetchone()
        if not cached:
            worker = bridge._analysis_worker = subprocess.Popen(
                [python, "-X", "utf8", str(Path(__file__).resolve()), str(lib.path(digest)), config],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not cached:
        try:
            output, errors = worker.communicate()
            if worker.returncode:
                raise ValueError(errors.strip().splitlines()[-1] if errors.strip() else "Analysis cancelled.")
            json.loads(output)
        finally:
            with bridge._commands:
                bridge._analysis_worker = None
    with bridge._commands:
        if key != bridge._key or track not in bridge._ids:
            raise ValueError("Track changed. Run analysis again.")
        with lib.db:
            if not cached:
                # Only replace the shared estimate after successful inference.
                lib.db.execute("""INSERT INTO analysis_cache VALUES (?,?,?)
                    ON CONFLICT(digest,config) DO UPDATE SET result=excluded.result""",
                    (digest, config, output))
            if reference:
                lib.db.execute("""UPDATE track_analysis SET reference=0 WHERE track_id IN
                    (SELECT id FROM tracks WHERE project_id=?)""", (key,))
            lib.db.execute("INSERT OR REPLACE INTO track_analysis VALUES (?,?,?,?)",
                           (track, config, json.dumps(overrides), int(bool(reference))))
        return dict(data=view(lib.db, key), cached=bool(cached))


if __name__ == "__main__":
    from mixer import Track
    from music_features import analyze
    settings = json.loads(sys.argv[2])
    samples = Track.read(sys.argv[1]).samples
    if "engine" in settings:
        import neural_analysis
        result = neural_analysis.run(samples, settings)
    else:
        result = analyze(samples, settings["tasks"], settings["tuning"])
    print(json.dumps(result, allow_nan=False))
