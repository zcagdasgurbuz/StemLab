"""StemLab desktop entry point. Only expose mixer commands to the local page."""
import json
import logging
import time
from collections import defaultdict
import os
import sys
import tempfile
from pathlib import Path
from threading import Event, Lock, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from output import BUFFER_SIZES, DEFAULT_BUFFER, start_output, check_output, output_choices
import webview
from mixer import Mixer, RATE, Track
from projects import Library
import migration
import analysis
import gp5
from history import History
from track_edits import edit_tracks
from section_moves import move_sections, merge_sections, section_input, align_section_outputs
from pitch import PitchJob
from render import render, export, filename
from project_io import linked
from model_manager import ModelManager, gpu_memory


IDLE_OPTIONS = (0, 1, 5, 10, 15, 30, 60)


def _release_split_folder(tmp):
    # A Windows worker's file handles can outlive its launcher briefly.
    def attempt():
        try:
            tmp.cleanup()
            return True
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 33):
                raise
            return False

    def retry():
        for delay in (0.05, 0.15, 0.5, 1, 2, 5, 10):
            time.sleep(delay)
            if attempt():
                return
        logging.warning("Separation folder still locked after cleanup retries: %s", tmp.name)

    if not attempt():
        # Only retry this job's private folder, without blocking the next job.
        Thread(target=retry, daemon=True).start()


class Bridge:
    def __init__(self, library):
        self._library = library
        self._location = None
        self._analysis_worker = None
        self._analysis_cancelled = False
        self._histories = defaultdict(History)
        self._models = ModelManager(library.root)
        self._key = None
        self._job = None
        self._pitch = None
        self._ids = []
        self._allow_close = False
        self._mixer = Mixer()
        self._stream = None
        self._silent = Event()
        self._prefs = library.root / "preferences.json"
        try:
            prefs = json.loads(self._prefs.read_text(encoding="utf8"))
        except (OSError, ValueError):
            prefs = {}
        if not isinstance(prefs, dict):
            prefs = {}
        self._output = prefs.get("output") if isinstance(prefs.get("output"), str) else ""
        self._compact = prefs.get("compact") is True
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

    def set_sidebar(self, compact):
        with self._commands:
            self._preferences(self._closed, self._frames, compact=bool(compact))

    def _preferences(self, closed, frames, minutes=None, *, output=None, compact=None, home=None):
        lib = self._library
        home = lib.home if home is None else home
        output = self._output if output is None else output
        compact = self._compact if compact is None else compact
        if minutes is None:
            minutes = self._minutes
        if home != lib.home or (closed, frames, minutes, output, compact) != (
                self._closed, self._frames, self._minutes, self._output, self._compact):
            tmp = self._prefs.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(closed=closed, buffer=frames, idle_minutes=minutes,
                                           output=output, compact=compact,
                                           project_folder=str(home) if home != lib.default_home else None)), encoding="utf8")
            tmp.replace(self._prefs)
            lib.home = home
            self._output, self._compact = output, compact
            self._closed, self._frames, self._minutes = closed, frames, minutes

    def _export_settings(self):
        documents = Path.home() / "Documents"
        default = documents if documents.is_dir() else Path.home()
        try:
            saved = Path((self._library.root / "export-folder.txt").read_text(encoding="utf8"))
            if saved.is_absolute() and saved.is_dir():
                return dict(exportHome=str(saved), customExport=True)
        except (OSError, ValueError):
            pass
        return dict(exportHome=str(default), customExport=False)

    def set_export_folder(self, reset=False):
        pref = self._library.root / "export-folder.txt"
        if not reset:
            paths = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                directory=self._export_settings()["exportHome"])
            if not paths:
                return None
            folder = Path(paths if isinstance(paths, str) else paths[0]).resolve(strict=True)
            try:
                with tempfile.TemporaryFile(dir=folder):
                    pass
            except OSError as exc:
                raise ValueError("Choose a folder where you can create files.") from exc
        with self._commands:
            if reset:
                pref.unlink(missing_ok=True)
            else:
                tmp = pref.with_suffix(".tmp")
                tmp.write_text(str(folder), encoding="utf8")
                tmp.replace(pref)
            return self._export_settings()

    def _lists(self):
        lib = self._library
        return dict(projects=lib.projects(), trash=lib.trash(), home=str(lib.home), customHome=lib.home != lib.default_home,
                    warning=" ".join(lib.warnings), **self._export_settings())

    def set_project_folder(self, reset=False):
        home = self._library.default_home
        if not reset:
            paths = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if not paths:
                return None
            home = Path(paths if isinstance(paths, str) else paths[0]).resolve(strict=True)
            if any(p.suffix.lower() == ".stemlab" for p in (home, *home.parents)):
                raise ValueError("Choose a parent folder outside a StemLab project.")
            try:
                with tempfile.TemporaryFile(dir=home):
                    pass
            except OSError as exc:
                raise ValueError("Choose a folder where you can create files.") from exc
        with self._commands:
            self._preferences(self._closed, self._frames, home=home)
            return dict(home=str(home), customHome=home != self._library.default_home)

    def project_location(self):
        paths = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if paths:
            self._location = Path(paths if isinstance(paths, str) else paths[0])
            return str(self._location)

    def show_folder(self, key):
        folder = self._library.folder(key)
        if not folder.is_dir():
            raise ValueError("Folder not found. Locate the project with Open folder.")
        os.startfile(str(folder))

    def hide_recent(self, key):
        with self._commands:
            self._library.set_recent(key, False)

    def _load(self, key, editing=False):
        lib = self._library
        projects = lib.projects()
        if key and key not in {p["id"] for p in projects}:
            raise ValueError("Unknown project")
        lib.activate(key)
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
        self._preferences(key is None, self._frames)
        if key is None and self._stream:
            self._mixer.transport(False)
            self._release_output()
            self._mixer = Mixer()
        self._mixer.load(tracks, settings, preserve=editing, master_db=lib.master_gain(key))
        self._key, self._ids = key, [r["id"] for r in rows]
        return dict(project=key, masterDb=self._mixer.master_db, analysis=analysis.summarize(lib.analysis_rows(key)), **self._lists(), buffer=self._frames, idle=self._minutes, offline=offline,
                    compact=self._compact, length=self._mixer.length, rate=RATE, settings=settings,
                    tracks=[dict(id=k, name=t.name, height=r.get("height"), instrument=r["instrument"], color=r["color"], kind=r["kind"], parent=r["parent_name"], group=r["group_id"], source=bool(r["is_source"]), frames=len(t.samples), peaks=t.peaks)
                            for k,t,r in zip(self._ids, tracks, rows)])

    def startup(self):
        with self._commands:
            lib = self._library
            try:
                migration.migrate(lib)
                projects = lib.projects()
                if projects and not self._closed:
                    return self._load(projects[0]["id"])
            except Exception as exc:
                lib.warnings.append(str(exc))
            return self._load(None)

    def project(self, action, value):
        with self._commands:
            self._idle()
            if action in ("trash", "restore"):
                self._library.set_deleted(value, action == "trash")
                if value == self._key:
                    return self._load(None)
                return self._lists()
            if action in ("duplicate", "new"):
                parent = self._location if value.get("custom") else self._library.home
                if not parent:
                    raise ValueError("Choose a folder first.")
                if action == "duplicate":
                    return self._load(self._library.duplicate_project(value["source"], value["name"], parent))
                return self._load(self._library.create(value["name"], parent))
            if action == "close":
                return self._load(None)
            if action == "open":
                self._library.set_recent(value, True)
                return self._load(value)
            raise ValueError("Invalid project action")

    def project_folder(self, export_key=None):
        options = dict(directory=self._export_settings()["exportHome"]) if export_key is not None else {}
        folders = self._window.create_file_dialog(webview.FileDialog.FOLDER, **options)
        if not folders:
            return None
        folder = Path(folders if isinstance(folders, str) else folders[0])
        with self._commands:
            self._idle()
            if export_key is not None:
                if self._key != export_key:
                    raise ValueError("Project changed. Choose Export again.")
                lib = self._library
                with lib.access(export_key) as doc:
                    return str(lib.make(doc["name"], folder, template=doc, source=lib.folder(export_key),
                                        unique=True, register=False))
            return self._load(self._library.open_folder(folder))

    def choose(self):
        files = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True,
            file_types=("Audio and MP4 (*.wav;*.flac;*.mp3;*.ogg;*.aif;*.aiff;*.mp4;*.m4a)",))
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

    def pitch_shift(self, key, ids, semitones, in_place=False):
        with self._commands:
            self._idle()
            tracks, _ = self._selection(key, ids)
            job = self._pitch = PitchJob()
            try:
                with self._histories[key].record(self._library, key, "pitch shift"):
                    outputs = job.run(self._library, key, ids, [len(t.samples) for t in tracks],
                                      semitones, in_place)
                if outputs:
                    return dict(session=self._load(key, editing=True), outputs=outputs)
            finally:
                self._pitch = None

    def pitch_status(self):
        job = self._pitch
        return job.status if job else ""

    def pitch_cancel(self):
        job = self._pitch
        if job:
            job.cancel.set()

    def move_sections(self, key, source, sections):
        with self._commands:
            self._idle()
            self._selection(key, [source])
            tracks = dict(zip(self._ids, self._mixer.tracks, strict=True))
            with self._histories[key].record(self._library, key, "move sections"):
                selected = move_sections(self._library, key, tracks, source, sections)
            return dict(session=self._load(key, editing=True), selected=selected)

    def merge_sections(self, key, sections, name, mode):
        with self._commands:
            self._idle()
            if not key or key != self._key:
                raise ValueError("Project changed.")
            tracks = dict(zip(self._ids, self._mixer.tracks, strict=True))
            with self._histories[key].record(self._library, key, "merge sections"):
                selected = merge_sections(self._library, key, tracks, sections, name, mode)
            return dict(session=self._load(key, editing=True), selected=selected)

    def export_tab(self, score):
        selection = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename="Score.gp5" if "parts" in score else "Guitar.gp5",
            file_types=("Guitar Pro 5 (*.gp5)",), directory=self._export_settings()["exportHome"])
        if not selection:
            return None
        return gp5.save(selection if isinstance(selection, str) else selection[0], score)

    def export_audio(self, key, ids, mode, fmt, subtype, levels, name, peak_mode=None, target_db=-1, project_subfolder=False):
        with self._commands:
            tracks, settings = self._selection(key, self._ids if mode == "mix" else ids)
            folders = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                directory=self._export_settings()["exportHome"])
            if not folders:
                return None
            folder = Path(folders if isinstance(folders, str) else folders[0])
            if project_subfolder:
                with self._library.access(key) as doc:
                    folder = folder / filename(doc["name"])
                if linked(folder) or (folder.exists() and not folder.is_dir()):
                    raise ValueError("The project subfolder is a link or file. Choose another location.")
                folder.mkdir(exist_ok=True)
            paths = export(folder, tracks, settings, mode, subtype, levels, name, fmt, peak_mode, target_db,
                           master_db=self._mixer.master_db)
            return paths

    def set_track_height(self, key, tid, height):
        with self._commands:
            if not key or key != self._key:
                raise ValueError("Project changed.")
            self._library.set_track_height(key, tid, height)

    def reorder(self, key, ids, moved, group):
        with self._commands:
            if key != self._key or not key:
                raise ValueError("Project changed.")
            indices = [self._ids.index(tid) for tid in ids]
            with self._histories[key].record(self._library, key, "move tracks"):
                self._library.reorder(key, ids, moved, group)
            self._mixer.reorder(indices)
            self._ids = ids

    def mix(self, settings, gesture, master_db):
        with self._commands:
            key = self._key
            if key and (self._mixer.settings != settings or self._mixer.master_db != master_db):
                with self._histories[key].record(self._library, key, "mixer change",
                                                 self._mixer.settings, gesture, self._mixer.master_db):
                    self._mixer.mix(settings, master_db)

    def history_step(self, key, direction):
        with self._commands:
            self._idle()
            if not key or key != self._key:
                raise ValueError("Project changed.")
            label = self._histories[key].step(self._library, key, direction)
            if label:
                return dict(label=label, session=self._load(key, editing=True))

    def save(self, key, ids, settings, master_db):
        with self._commands:
            if key != self._key or ids != self._ids:
                raise ValueError("Project changed. Save cancelled.")
            self._library.save(key, ids, settings, master_db)

    def _closing(self):
        # WinForms must return to its event loop before JavaScript can flush edits.
        if self._allow_close or (self._key is None and self._analysis_worker is None):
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
                self._analysis_cancelled = True
                self._analysis_worker.kill()

    def storage_report(self):
        from storage_usage import folder_size, CACHE, FOLDER
        with self._commands:
            self._idle()
            lib = self._library
            projects = []
            for item in lib.projects() + lib.trash():
                folder = lib.folder(item["id"])
                projects.append(dict(item, size=folder_size(folder) if folder.is_dir() else None))
            models = folder_size(lib.root / "models") + folder_size(FOLDER) + folder_size(CACHE / "analysis-models")
            cache = sum(folder_size(p) for p in (lib.root / "WebView", lib.staging, CACHE / "uv"))
            return dict(projects=projects, models=models, cache=cache)

    def model_setup(self, device):
        return self._models.setup_runtime(device)

    def model_catalog(self, refresh=False):
        return self._models.catalog(refresh)

    def model_folder(self, index):
        if index is None:
            selection = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if selection:
                self._models.folder(path=selection[0])
        else:
            self._models.folder(remove=index)

    def model_link(self, key):
        links = dict(large="https://huggingface.co/MuScriptor/muscriptor-large",
                     medium="https://huggingface.co/MuScriptor/muscriptor-medium",
                     uv="https://docs.astral.sh/uv/getting-started/installation/",
                     roformer="https://huggingface.co/Blakus/bs_roformer_sw_6stem",
                     mega="https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21",
                     runtime="https://onnxruntime.ai/docs/install/",
                     cuda="https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html",
                     python="https://www.python.org/downloads/windows/")
        if key == "setup-log" and (ROOT / "Cache/separator-setup.log").is_file():
            os.startfile(str(ROOT / "Cache/separator-setup.log"))
        elif key == "folder":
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

    def split_start(self, track_id, names, params, section=None):
        with self._commands:
            self._idle()
            index = self._ids.index(track_id)
            source = self._mixer.tracks[index]
            if not len(source.samples):
                raise ValueError("Source audio is offline.")
            row = self._library.tracks(self._key)[index]
            tmp = tempfile.TemporaryDirectory(dir=self._library.staging)
            try:
                path = self._library.path(row["digest"])
                if section is not None:
                    path = section_input(Path(tmp.name), source.samples, section)
                metadata = self._models.submit(path, tmp.name, names, params)
                if section is not None:
                    metadata["section"] = section
                self._job = (track_id, tmp, metadata)
            except Exception:
                _release_split_folder(tmp)
                raise

    def _cleanup(self):
        if self._job:
            _, tmp, _ = self._job
            self._job = None
            _release_split_folder(tmp)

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
                source = self._mixer.tracks[self._ids.index(parent)].samples
                if "section" in metadata:
                    align_section_outputs(folder, source, metadata)
                tracks = [Track.read(folder / f"{i}.wav", stem.replace("-", " ").capitalize())
                          for i, stem in enumerate(metadata["stems"])]
                length = len(source)
                if any(len(t.samples) != length for t in tracks):
                    raise ValueError("Separated audio is out of sync.")
                with self._histories[self._key].record(self._library, self._key, "processing"):
                    ids = self._library.save_split(self._key, parent, folder, metadata)
                index = self._ids.index(parent)
                name = self._mixer.tracks[index].name
                self._ids[index+1:index+1] = ids
                settings = self._mixer.replace_source(index, tracks)
                return dict(settings=settings, projects=self._lists()["projects"], tracks=[
                    dict(id=k, name=t.name, parent=name, group=parent, frames=length, peaks=t.peaks)
                    for k, t in zip(ids, tracks)])
            finally:
                self._models.reset_job()
                self._cleanup()

    def model_status(self):
        return self._models.status()

    def model_memory(self):
        return gpu_memory()

    def audio_outputs(self):
        with self._commands:
            return dict(**output_choices(), selected=self._output)

    def set_output(self, name):
        with self._commands:
            if self._mixer.playing:
                raise ValueError("Pause before changing the output device.")
            check_output(name)
            self._reset_output()
            self._preferences(self._closed, self._frames, output=name)

    def _render_output(self, *args):
        self._mixer.render(*args)
        if not self._mixer.playing and self._mixer.previous is None:
            self._silent.set()

    def _release_output(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            # Allow the mixer to render its pause fade before draining PortAudio.
            # A disconnected device may never call back.
            self._silent.clear()
            self._silent.wait(0.04 + 2 * self._frames / RATE)
            try:
                stream.stop()
            finally:
                stream.close()

    def _reset_output(self):
        self._release_output()
        self._mixer.underruns = 0

    def set_buffer(self, frames):
        if frames not in BUFFER_SIZES:
            raise ValueError("Unsupported buffer")
        with self._commands:
            if self._mixer.playing:
                raise ValueError("Pause before changing the output buffer.")
            self._reset_output()
            self._preferences(self._closed, frames)

    def section_peaks(self, track_id, start, end):
        with self._commands:
            samples = self._mixer.tracks[self._ids.index(track_id)].samples
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(samples):
            raise ValueError("Invalid waveform section.")
        return Track.envelope(samples[start:end], 2400)

    def preview_section(self, track_id, start, end):
        with self._commands:
            if self._stream is None:
                self._stream = start_output(self._render_output, self._frames, self._output)
            try:
                self._mixer.preview_section(self._ids.index(track_id), start, end)
            except Exception:
                if not self._mixer.playing:
                    self._release_output()
                raise
            return self._status()

    def transport(self, playing, frame, count_in=None):
        with self._commands:
            if playing and self._stream is None:
                self._stream = start_output(self._render_output, self._frames, self._output)
            try:
                self._mixer.transport(playing, frame, count_in)
            except Exception:
                if not self._mixer.playing:
                    self._release_output()
                raise
            return self._status()

    def status(self):
        with self._commands:
            return self._status()

    def _status(self):
        state = self._mixer.status()
        if not state["playing"] and self._stream is not None:
            self._release_output()
        state.update(self._histories[self._key].labels())
        stream = self._stream
        state["latency"] = round(1000*stream.latency) if stream else None
        return state


def main(check=None):
    if sys.platform == "win32":
        # Keep the desktop window separate from other Python apps on the taskbar.
        import ctypes
        import taskbar
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(taskbar.APP_ID)
    root = Path(os.environ.get("STEMLAB_LIBRARY") or Path(os.environ["LOCALAPPDATA"]) / "StemLab")
    home = None if os.environ.get("STEMLAB_LIBRARY") else Path.home() / "Documents" / "StemLab"
    library = Library(root, home)
    api = Bridge(library)
    ui = ROOT / "frontend"
    html = (ui / "index.html").read_text(encoding="utf8")
    for key, name in [("STYLE", "style.css"), ("SCRIPT", "mixer.js")]:
        html = html.replace("<!--"+key+"-->", (ui / name).read_text(encoding="utf8"))
    window = webview.create_window("StemLab", html=html, js_api=api,
                                   width=1310, height=830, hidden=check is not None, min_size=(900, 610),
                                   background_color="#101317")
    if sys.platform == "win32":
        taskbar.configure(window, ROOT, testing=check is not None)
    api._window = window
    window.events.closing += api._closing
    try:
        webview.start(check, gui="edgechromium", storage_path=str(root / "WebView"),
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
