"""Per-asset analysis cache and project-specific display choices."""
import json
import math
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_models
import transcription
from rhythm import regularize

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
    if "timing_mode" not in {row[1] for row in db.execute("PRAGMA table_info(track_analysis)")}:
        db.execute("ALTER TABLE track_analysis ADD COLUMN timing_mode TEXT")


def view(db, key):
    rows = db.execute("""SELECT t.id, a.config, a.overrides, a.reference, c.result, a.timing_mode,
        EXISTS(SELECT 1 FROM operation_tracks o JOIN operations op ON op.id=o.operation_id
               WHERE o.track_id=t.id AND o.direction='out' AND op.kind='import')
        FROM tracks t JOIN track_analysis a ON t.id=a.track_id
        JOIN analysis_cache c ON c.digest=t.digest AND c.config=a.config
        WHERE t.project_id=? AND t.removed_at IS NULL ORDER BY t.rowid""", (key,))
    data = {}
    candidates = []
    for tid, config, overrides, reference, result, mode, imported in rows:
        params = json.loads(config)
        if params["version"] == VERSION:
            data[tid] = dict(neural="engine" in params, tasks=params["tasks"], instrument=params.get("instrument"),
                             variant=transcription.variant(params.get("transcriber")),
                             overrides=json.loads(overrides), reference=False,
                             independent=mode == "independent", result=json.loads(result))
            entry = data[tid]
            if not {"bpm", "offset", "meter"}.intersection(entry["overrides"]):
                entry["result"] = regularize(entry["result"])
            if entry["independent"] or not (entry["overrides"].get("bpm") or entry["result"].get("bpm")):
                continue
            # Legacy references were also display selections. Prefer the original
            # import unless the user explicitly chose a timing source.
            if mode == "project":
                candidates.append((0, tid))
            elif imported:
                candidates.append((1, tid))
            elif reference:
                candidates.append((2, tid))
    if candidates:
        source = min(candidates, key=lambda item: item[0])[1]
        data[source]["reference"] = True
    return data


def run(bridge, key, track, tasks, overrides, reference, neural=False, force=False, independent=False, instrument=None, variant="large"):
    if reference and independent:
        raise ValueError("A project timing source cannot use independent timing.")
    validate(tasks, overrides)
    params = dict(version=VERSION, tasks=sorted(set(tasks)), tuning=overrides.get("tuning"))
    python = sys.executable
    if neural and set(tasks) & {"tempo", "harmony"}:
        if not analysis_models.ready():
            raise ValueError("Install the analysis models or select the built-in engine.")
        params["engine"] = analysis_models.ENGINE
        python = str(analysis_models.PYTHON)
    if instrument is not None:
        if instrument not in transcription.INSTRUMENTS or "notes" not in tasks:
            raise ValueError("Choose a supported transcription instrument and enable notes.")
        transcription.validate_engine(variant, instrument)
        params.update(transcriber=transcription.ENGINES[variant], instrument=instrument)
        python = str(analysis_models.PYTHON)
    config = json.dumps(params)
    lib = bridge._library

    def save(output):
        # The mixer may have switched projects while inference was running.
        if not lib.db.execute("""SELECT 1 FROM tracks t JOIN projects p ON p.id=t.project_id
                WHERE t.id=? AND t.project_id=? AND t.digest=? AND t.removed_at IS NULL
                AND p.archived_at IS NULL""", (track, key, digest)).fetchone():
            raise ValueError("Analysis source removed. Results were not saved.")
        with lib.db:
            if output is not None:
                # Only replace the shared estimate after successful inference.
                lib.db.execute("""INSERT INTO analysis_cache VALUES (?,?,?)
                    ON CONFLICT(digest,config) DO UPDATE SET result=excluded.result""",
                    (digest, config, output))
            if reference:
                lib.db.execute("""UPDATE track_analysis SET reference=0, timing_mode='inherit' WHERE reference=1 AND track_id IN
                    (SELECT id FROM tracks WHERE project_id=?)""", (key,))
            mode = "project" if reference else "independent" if independent else "inherit"
            lib.db.execute("""INSERT OR REPLACE INTO track_analysis
                (track_id,config,overrides,reference,timing_mode) VALUES (?,?,?,?,?)""",
                (track, config, json.dumps(overrides), int(bool(reference)), mode))
        return dict(data=view(lib.db, key), cached=output is None)

    with bridge._commands:
        if bridge._analysis_worker or key != bridge._key or track not in bridge._ids:
            raise ValueError("Analysis in progress or selection changed.")
        digest = lib.db.execute("SELECT digest FROM tracks WHERE id=?", (track,)).fetchone()[0]
        cached = not force and lib.db.execute(
            "SELECT 1 FROM analysis_cache WHERE digest=? AND config=?", (digest, config)).fetchone()
        if cached:
            return save(None)
        if instrument and (problem := transcription.problem(variant)):
            raise ValueError(problem)
        worker = bridge._analysis_worker = subprocess.Popen(
            [python, "-X", "utf8", str(Path(__file__).resolve()), str(lib.path(digest)), config],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    # Keep the worker registered through commit, but never lock mixer commands
    # while waiting for audio processing.
    try:
        output, errors = worker.communicate()
        if worker.returncode:
            raise ValueError(errors.strip().splitlines()[-1] if errors.strip() else "Analysis cancelled.")
        json.loads(output)
        with bridge._commands:
            return save(output)
    finally:
        with bridge._commands:
            bridge._analysis_worker = None


if __name__ == "__main__":
    from contextlib import redirect_stdout
    from mixer import Track, RATE
    from music_features import analyze
    settings = json.loads(sys.argv[2])
    samples = Track.read(sys.argv[1]).samples
    with redirect_stdout(sys.stderr):
        instrument = settings.get("instrument")
        if instrument:
            settings["tasks"].remove("notes")
        if "engine" in settings:
            import neural_analysis
            result = neural_analysis.run(samples, settings)
        elif settings["tasks"]:
            result = analyze(samples, settings["tasks"], settings["tuning"])
        else:
            result = {}
        if instrument:
            result.update(transcription.run(samples, RATE, instrument, transcription.variant(settings["transcriber"])))
    print(json.dumps(result, allow_nan=False))
