"""StemLab desktop entry point. Only expose mixer commands to the local page."""
import json
import os
import sys
from pathlib import Path
from threading import Lock, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from output import BUFFER_SIZES, DEFAULT_BUFFER, start_output
import webview
from mixer import Mixer, RATE, Track
from storage import Library
from model_manager import ModelManager, gpu_memory
from model_registry import DOWNLOADS


class Bridge:
    def __init__(self, library):
        self._library = library
        self._models = ModelManager(library.root)
        self._key = None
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
        self._commands = Lock()
        self._window = None

    def _preferences(self, closed, frames):
        if (closed, frames) != (self._closed, self._frames):
            tmp = self._prefs.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(closed=closed, buffer=frames)), encoding="utf8")
            tmp.replace(self._prefs)
            self._closed, self._frames = closed, frames

    def _sessions(self):
        # Only expose local, previously saved sessions. Copy media on first open.
        result = {}
        for path in (ROOT / "Projects").glob("*.json"):
            if len(path.stem) != 32 or not all(c in "0123456789abcdef" for c in path.stem):
                continue
            if self._library.db.execute("SELECT 1 FROM projects WHERE id=?", (path.stem,)).fetchone():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if data["id"] == path.stem and data["tracks"]:
                    result[path.stem] = path
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return result

    def _load(self, key):
        lib = self._library
        projects = lib.projects()
        if key and key not in {p["id"] for p in projects}:
            raise ValueError("Unknown project")
        rows = lib.tracks(key)
        tracks, settings, offline = [], [], []
        for r in rows:
            try:
                track = Track.read(lib.path(r["digest"]), r["name"])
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
        self._mixer.load(tracks, settings)
        self._key, self._ids = key, [r["id"] for r in rows]
        projects = lib.projects()
        projects.extend(dict(id=k, name=lib.session_name(path)) for k,path in self._sessions().items())
        return dict(project=key, projects=projects, buffer=self._frames, offline=offline,
                    length=self._mixer.length, rate=RATE, settings=settings,
                    tracks=[dict(id=k, name=t.name, frames=len(t.samples), peaks=t.peaks)
                            for k,t in zip(self._ids, tracks)])

    def startup(self):
        with self._commands:
            projects = self._library.projects()
            return self._load(projects[0]["id"] if projects and not self._closed else None)

    def project(self, action, value):
        with self._commands:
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
                if not self._key:
                    raise ValueError("Create a project first.")
                self._library.add(self._key, files)
                return self._load(self._key)

    def mix(self, settings):
        self._mixer.mix(settings)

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
        links = {r["model_id"]:r["artifacts"]["release_asset_url"] for r in DOWNLOADS}
        links.update(runtime="https://onnxruntime.ai/docs/install/",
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

    def model_load(self, key, device):
        self._models.start(key, device)

    def model_unload(self):
        self._models.stop()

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

    def transport(self, playing, frame):
        with self._commands:
            if playing and self._stream is None:
                self._stream = start_output(self._mixer.render, self._frames)
            self._mixer.transport(playing, frame)
            return self.status()

    def status(self):
        state = self._mixer.status()
        stream = self._stream
        state["latency"] = round(1000*stream.latency) if stream else None
        return state


def main():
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
        webview.start(gui="edgechromium", storage_path=str(root / "WebView"))
    finally:
        if api._stream:
            api._stream.close()
        api._models.stop(closing=True)
        library.close()


if __name__ == "__main__":
    main()
