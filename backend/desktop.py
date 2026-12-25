"""StemLab desktop entry point. Only expose mixer commands to the local page."""
import json
import sys
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from output import BUFFER_SIZES, DEFAULT_BUFFER, start_output
import webview
from mixer import Mixer, RATE, Track


class Bridge:
    def __init__(self):
        self._mixer = Mixer()
        self._stream = None
        self._frames = DEFAULT_BUFFER
        self._commands = Lock()
        self._window = None

    def _load(self, files):
        tracks = [Track.read(path, name) for path, name, _ in files]
        settings = [dict(gain=0, pan=0, solo=False, mute=mute)
                    for _, _, mute in files]
        self._mixer.load(tracks, settings)
        return dict(length=self._mixer.length, rate=RATE, settings=settings,
                    tracks=[dict(name=t.name, frames=len(t.samples), peaks=t.peaks) for t in tracks])

    def startup(self):
        # Read only the local prototype's normalized WAVs. Never rewrite its session.
        folder = ROOT / "Projects"
        for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            files = [(folder / "Audio" / (t["id"]+".wav"), t["name"], t["mute"])
                     for t in data["tracks"] if len(t["id"]) == 32 and t["id"].isalnum()]
            if files and all(f.is_file() for f, _, _ in files):
                return self._load(files)
        return None

    def choose(self):
        files = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True,
            file_types=("Audio (*.wav;*.flac;*.mp3;*.ogg;*.aiff)",))
        if files:
            return self._load([(path, None, False) for path in files])

    def mix(self, settings):
        self._mixer.mix(settings)

    def set_buffer(self, frames):
        if frames not in BUFFER_SIZES:
            raise ValueError("Unsupported buffer")
        with self._commands:
            if self._mixer.playing:
                raise ValueError("Pause before changing the output buffer.")
            if self._stream:
                self._stream.close()
                self._stream = None
            self._frames = frames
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
    api = Bridge()
    ui = ROOT / "frontend"
    html = (ui / "index.html").read_text(encoding="utf8")
    for key, name in [("STYLE", "style.css"), ("SCRIPT", "mixer.js")]:
        html = html.replace("<!--"+key+"-->", (ui / name).read_text(encoding="utf8"))
    window = webview.create_window("StemLab", html=html, js_api=api,
                                   width=1310, height=830, min_size=(900, 610),
                                   background_color="#101317")
    api._window = window
    try:
        webview.start(gui="edgechromium", storage_path=str(ROOT / "Cache" / "WebView"))
    finally:
        if api._stream:
            api._stream.close()


if __name__ == "__main__":
    main()
