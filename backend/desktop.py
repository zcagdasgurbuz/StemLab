"""StemLab desktop entry point. Only expose mixer commands to the local page."""
import json
from collections import defaultdict
import os
import sys
import tempfile
from pathlib import Path
from threading import Lock, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from output import BUFFER_SIZES, DEFAULT_BUFFER, start_output
import webview
from mixer import Mixer, RATE, Track
from storage import Library
import storage_usage
import analysis
import gp5
from history import History
from track_edits import edit_tracks
from render import render, export
from model_manager import ModelManager, gpu_memory


IDLE_OPTIONS = (0, 1, 5, 10, 15, 30, 60)


class Bridge:
    def __init__(self, library):
        self._library = library
        analysis.init(library.db)
        self._analysis_worker = None
        self._histories = defaultdict(History)
        self._models = ModelManager(library.root)
        self._key = None
        self._job = None
        self._ids = []
        self._allow_close = False
        self._mixer = Mixer()
        self._stream = None
        self._prefs = library.root / "preferences.json"
        try:
            prefs = json.loads(self._prefs.read_text(encoding="utf8"))
        except (OSError, ValueError):
            prefs = {}
        if not isinstance(prefs, dict):
            prefs = {}
        self._closed = bool(prefs.get("closed"))
        self._frames = prefs.get("buffer")
        if self._frames not in BUFFER_SIZES:
            self._frames = DEFAULT_BUFFER
        self._minutes = prefs.get("idle_minutes")
        if type(self._minutes) is not int or self._minutes not in IDLE_OPTIONS:
            self._minutes = 10
        self._models.set_idle(self._minutes)
        self._commands = Lock()
        self._window = None

    def set_idle(self, minutes):
        if type(minutes) is not int or minutes not in IDLE_OPTIONS:
            raise ValueError("Invalid idle timeout.")
        with self._commands:
            self._preferences(self._closed, self._frames, minutes)
            self._models.set_idle(minutes)

    def _preferences(self, closed, frames, minutes=None):
        if minutes is None:
            minutes = self._minutes
        if (closed, frames, minutes) != (self._closed, self._frames, self._minutes):
            tmp = self._prefs.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(closed=closed, buffer=frames, idle_minutes=minutes)), encoding="utf8")
            tmp.replace(self._prefs)
            self._closed, self._frames, self._minutes = closed, frames, minutes

    def _sessions(self):
        # Only expose local, previously saved sessions. Copy media on first open.
        result = {}
        for path in (ROOT / "Projects").glob("*.json"):
            if len(path.stem) != 32 or not all(c in "0123456789abcdef" for c in path.stem):
                continue
            if self._library.db.execute("SELECT 1 FROM projects WHERE id=? UNION ALL SELECT 1 FROM deleted_imports WHERE id=?",
                                        (path.stem, path.stem)).fetchone():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if data["id"] == path.stem and data["tracks"]:
                    result[path.stem] = path
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return result

    def _lists(self):
        projects = self._library.projects()
        projects.extend(dict(id=k, name=self._library.session_name(path), legacy=True)
                        for k, path in self._sessions().items())
        return dict(projects=projects, trash=self._library.trash())

    def _load(self, key, editing=False):
        lib = self._library
        projects = lib.projects()
        if key and key not in {p["id"] for p in projects}:
            raise ValueError("Unknown project")
        rows = lib.tracks(key)
        tracks, settings, offline = [], [], []
        cached = {}
        if editing:
            by_id = dict(zip(self._ids, self._mixer.tracks))
            cached = {r["digest"]: by_id[r["id"]] for r in rows
                      if r["id"] in by_id and len(by_id[r["id"]].samples)}
        for r in rows:
            try:
                old = cached.get(r["digest"])
                track = Track(r["name"], old.samples, old.peaks) if old else Track.read(
                    lib.path(r["digest"]), r["name"])
            except (OSError, RuntimeError, ValueError):
                import numpy as np
                track = Track(r["name"]+" (offline)", np.empty((0, 2), dtype="float32"), [0])
                offline.append(r["name"])
            tracks.append(track)
            settings.append(dict(gain=r["gain_db"], pan=r["pan"], solo=bool(r["solo"]), mute=bool(r["mute"])))
        if key:
            with lib.db:
                lib.touch(key)
        self._preferences(key is None, self._frames)
        if key is None and self._stream:
            self._mixer.transport(False)
            self._stream.stop()
            self._stream.close()
            self._stream = None
            self._mixer = Mixer()
        self._mixer.load(tracks, settings, preserve=editing)
        self._key, self._ids = key, [r["id"] for r in rows]
        return dict(project=key, analysis=analysis.view(lib.db, key), **self._lists(), buffer=self._frames, idle=self._minutes, offline=offline,
                    length=self._mixer.length, rate=RATE, settings=settings,
                    tracks=[dict(id=k, name=t.name, instrument=r["instrument"], color=r["color"], kind=r["kind"], parent=r["parent_name"], group=r["group_id"], source=bool(r["is_source"]), frames=len(t.samples), peaks=t.peaks)
                            for k,t,r in zip(self._ids, tracks, rows)])

    def startup(self):
        with self._commands:
            projects = self._library.projects()
            return self._load(projects[0]["id"] if projects and not self._closed else None)

    def project(self, action, value):
        with self._commands:
            self._idle()
            if action in ("trash", "restore"):
                self._library.set_deleted(value, action == "trash")
                if value == self._key:
                    return self._load(None)
                return self._lists()
            if action == "new":
                return self._load(self._library.create(value))
            if action == "close":
                return self._load(None)
            if action == "open":
                path = self._sessions().get(value)
                return self._load(self._library.legacy(path) if path else value)
            raise ValueError("Invalid project action")

    def choose(self):
        files = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True,
            file_types=("Audio (*.wav;*.flac;*.mp3;*.ogg;*.aiff)",))
        if files:
            with self._commands:
                self._idle()
                if not self._key:
                    raise ValueError("Create a project first.")
                with self._histories[self._key].record(self._library, self._key, "add tracks"):
                    self._library.add(self._key, files)
                return self._load(self._key)

    def _selection(self, key, ids):
        if not key or key != self._key or not ids or len(set(ids)) != len(ids):
            raise ValueError("Select tracks in the current project.")
        indices = [self._ids.index(k) for k in ids]
        return ([self._mixer.tracks[i] for i in indices],
                [self._mixer.settings[i] for i in indices])

    def set_instrument(self, key, track, instrument):
        if instrument == "auto" or instrument not in (*analysis.transcription.INSTRUMENTS, "harmonica", ""):
            raise ValueError("Invalid instrument.")
        with self._commands:
            self._selection(key, [track])
            self._library.set_instrument(track, instrument)

    def track_edit(self, key, ids, action, name, color, levels):
        with self._commands:
            self._idle()
            tracks, controls = self._selection(key, ids)
            with tempfile.TemporaryDirectory(dir=self._library.staging) as folder:
                path = Path(folder) / "merge.wav"
                if action == "merge":
                    render(path, tracks, controls, levels=levels)
                label = {"edit": "rename or color", "merge": "merge", "remove": "removal",
                         "duplicate": "duplicate"}[action]
                with self._histories[key].record(self._library, key, label):
                    selected = edit_tracks(self._library, key, ids, action, name, color, path, levels)
            return dict(session=self._load(key, editing=True), selected=selected)

    def export_tab(self, score):
        selection = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename="Score.gp5" if "parts" in score else "Guitar.gp5",
            file_types=("Guitar Pro 5 (*.gp5)",))
        if not selection:
            return None
        return gp5.save(selection if isinstance(selection, str) else selection[0], score)

    def export_audio(self, key, ids, mode, fmt, subtype, levels, name, peak_mode=None, target_db=-1):
        with self._commands:
            tracks, settings = self._selection(key, self._ids if mode == "mix" else ids)
            pref = self._library.root / "export-folder.txt"
            try:
                last = Path(pref.read_text(encoding="utf8"))
            except OSError:
                last = None
            folders = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                directory=str(last) if last and last.is_dir() else "")
            if not folders:
                return None
            folder = Path(folders[0])
            paths = export(folder, tracks, settings, mode, subtype, levels, name, fmt, peak_mode, target_db)
            try:
                pref.write_text(str(folder), encoding="utf8")
            except OSError:
                pass
            return paths

    def reorder(self, key, ids, moved, group):
        with self._commands:
            if key != self._key or not key:
                raise ValueError("Project changed.")
            indices = [self._ids.index(tid) for tid in ids]
            with self._histories[key].record(self._library, key, "move tracks"):
                self._library.reorder(key, ids, moved, group)
            self._mixer.reorder(indices)
            self._ids = ids

    def mix(self, settings, gesture):
        with self._commands:
            key = self._key
            if key and self._mixer.settings != settings:
                with self._histories[key].record(self._library, key, "mixer change",
                                                 self._mixer.settings, gesture):
                    self._mixer.mix(settings)

    def history_step(self, key, direction):
        with self._commands:
            self._idle()
            if not key or key != self._key:
                raise ValueError("Project changed.")
            label = self._histories[key].step(self._library, key, direction)
            if label:
                return dict(label=label, session=self._load(key, editing=True))

    def save(self, key, ids, settings):
        with self._commands:
            if key != self._key or ids != self._ids:
                raise ValueError("Project changed. Save cancelled.")
            self._library.save(key, ids, settings)

    def _closing(self):
        # WinForms must return to its event loop before JavaScript can flush edits.
        if self._allow_close or self._key is None:
            return True
        Thread(target=self._window.run_js, args=("window.requestClose()",), daemon=True).start()
        return False

    def finish_close(self):
        self._allow_close = True
        self._window.destroy()

    def analysis_available(self):
        return analysis.analysis_models.ready()

    def transcription_status(self):
        return analysis.transcription.status()

    def analyze_track(self, key, track, tasks, overrides, reference, neural=False, force=False, independent=False, instrument=None, variant="large"):
        return analysis.run(self, key, track, tasks, overrides, reference, neural, force, independent, instrument, variant)

    def analysis_cancel(self):
        with self._commands:
            if self._analysis_worker:
                self._analysis_worker.kill()

    def storage_report(self):
        with self._commands:
            self._idle()
            return storage_usage.report(self._library)

    def trash_preview(self, key):
        with self._commands:
            self._idle()
            return storage_usage.trash_plan(self._library, key)[0]

    def trash_delete(self, key, preview):
        with self._commands:
            self._idle()
            result = storage_usage.purge_trash(self._library, key, preview)
            for project in preview["projects"]:
                self._histories.pop(project["id"], None)
            return dict(**result, lists=self._lists())

    def storage_cleanup(self, preview):
        with self._commands:
            self._idle()
            return storage_usage.cleanup(self._library, preview)

    def model_catalog(self):
        return self._models.catalog()

    def model_folder(self, index):
        if index is None:
            selection = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if selection:
                self._models.folder(path=selection[0])
        else:
            self._models.folder(remove=index)

    def model_link(self, key):
        links = dict(catalog="https://github.com/tucktuckg00se/intersect-stem-models/releases",
                     runtime="https://onnxruntime.ai/docs/install/",
                     cuda="https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html",
                     python="https://www.python.org/downloads/windows/")
        if key == "folder":
            os.startfile(str(self._models.local))
        elif key in links:
            import webbrowser
            if not webbrowser.open(links[key]):
                raise RuntimeError("Could not launch the default browser.")
        else:
            raise ValueError("Unknown setup link")

    def model_install(self, key):
        self._models.install(key)

    def model_load(self, key, device):
        self._models.start(key, device)

    def model_unload(self):
        with self._commands:
            self._idle()
            self._models.stop()

    def _idle(self):
        if self._job:
            raise ValueError("Finish or cancel separation first.")

    def split_start(self, track_id, names, params):
        with self._commands:
            self._idle()
            index = self._ids.index(track_id)
            source = self._mixer.tracks[index]
            if not len(source.samples):
                raise ValueError("Source audio is offline.")
            row = self._library.tracks(self._key)[index]
            tmp = tempfile.TemporaryDirectory(dir=self._library.staging)
            try:
                metadata = self._models.submit(self._library.path(row["digest"]), tmp.name, names, params)
                self._job = (track_id, tmp, metadata)
            except Exception:
                tmp.cleanup()
                raise

    def _cleanup(self):
        if self._job:
            _, tmp, _ = self._job
            self._job = None
            tmp.cleanup()

    def split_cancel(self):
        with self._commands:
            if self._job:
                self._models.stop()
                self._cleanup()

    def split_finish(self):
        with self._commands:
            if not self._job or self._models.status()["status"] != "Complete":
                raise ValueError("Separation has not completed.")
            parent, tmp, metadata = self._job
            folder = Path(tmp.name)
            try:
                tracks = [Track.read(folder / f"{i}.wav", stem.replace("-", " ").capitalize())
                          for i, stem in enumerate(metadata["stems"])]
                length = len(self._mixer.tracks[self._ids.index(parent)].samples)
                if any(len(t.samples) != length for t in tracks):
                    raise ValueError("Separated audio is out of sync.")
                with self._histories[self._key].record(self._library, self._key, "processing"):
                    ids = self._library.save_split(self._key, parent, folder, metadata)
                index = self._ids.index(parent)
                name = self._mixer.tracks[index].name
                self._ids[index+1:index+1] = ids
                settings = self._mixer.replace_source(index, tracks)
                return dict(settings=settings, tracks=[
                    dict(id=k, name=t.name, parent=name, group=parent, frames=length, peaks=t.peaks)
                    for k, t in zip(ids, tracks)])
            finally:
                self._models.reset_job()
                self._cleanup()

    def model_status(self):
        return self._models.status()

    def model_memory(self):
        return gpu_memory()

    def set_buffer(self, frames):
        if frames not in BUFFER_SIZES:
            raise ValueError("Unsupported buffer")
        with self._commands:
            if self._mixer.playing:
                raise ValueError("Pause before changing the output buffer.")
            if self._stream:
                self._stream.close()
                self._stream = None
            self._preferences(self._closed, frames)
            self._mixer.underruns = 0

    def transport(self, playing, frame, count_in=None):
        with self._commands:
            if playing and self._stream is None:
                self._stream = start_output(self._mixer.render, self._frames)
            self._mixer.transport(playing, frame, count_in)
            return self.status()

    def status(self):
        state = self._mixer.status()
        state.update(self._histories[self._key].labels())
        stream = self._stream
        state["latency"] = round(1000*stream.latency) if stream else None
        return state


def main():
    if sys.platform == "win32":
        # Keep the desktop window separate from other Python apps on the taskbar.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StemLab.Desktop")
    root = Path(os.environ.get("STEMLAB_LIBRARY") or Path(os.environ["LOCALAPPDATA"]) / "StemLab")
    library = Library(root)
    api = Bridge(library)
    ui = ROOT / "frontend"
    html = (ui / "index.html").read_text(encoding="utf8")
    for key, name in [("STYLE", "style.css"), ("SCRIPT", "mixer.js")]:
        html = html.replace("<!--"+key+"-->", (ui / name).read_text(encoding="utf8"))
    window = webview.create_window("StemLab", html=html, js_api=api,
                                   width=1310, height=830, min_size=(900, 610),
                                   background_color="#101317")
    api._window = window
    window.events.closing += api._closing
    try:
        webview.start(gui="edgechromium", storage_path=str(root / "WebView"),
                      icon=str(ui / "StemLab.ico"))
    finally:
        if api._stream:
            api._stream.close()
        api.analysis_cancel()
        api._models.stop(closing=True)
        api._cleanup()
        library.close()


if __name__ == "__main__":
    main()
