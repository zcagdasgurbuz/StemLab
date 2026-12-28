"""Portable launcher self-test. Uses temporary data and never opens the user's library."""
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import desktop
import guitarpro
import numpy as np
import soundfile as sf
from model_manager import diagnostics
from pitch import PitchJob
from render import export


def check():
    if any(not Path(p).resolve().is_relative_to(ROOT) for p in sys.path):
        raise RuntimeError(f"Unexpected Python path: {sys.path}")
    checks = diagnostics()
    print("ONNX providers", checks)
    if checks.get("cpu") != "Ready":
        raise RuntimeError("CPU inference failed")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        os.environ["STEMLAB_LIBRARY"] = str(folder / "library")
        import av
        from project_io import extract_audio
        clip = folder / "sample.m4a"
        with av.open(str(clip), "w", format="mp4") as media:
            stream = media.add_stream("aac", rate=44100)
            frame = av.AudioFrame.from_ndarray(np.zeros((2, 4096), dtype="float32"),
                                              format="fltp", layout="stereo")
            frame.sample_rate = 44100
            media.mux(stream.encode(frame))
            media.mux(stream.encode(None))
        extract_audio(clip, folder / "decoded.wav")
        if sf.info(folder / "decoded.wav").frames < 4096:
            raise RuntimeError("M4A audio import failed")
        source = folder / "sample.wav"
        sf.write(source, np.zeros((44100, 2), dtype="float32"), 44100)
        shifted = folder / "shifted.wav"
        PitchJob().render(source, shifted, 1, False)
        if sf.info(shifted).frames != 44100:
            raise RuntimeError("Pitch worker changed duration")
        lib = desktop.Library(folder / "library")
        try:
            key = lib.make("Test", files=[source])
            api = desktop.Bridge(lib)
            session = api.project("open", key)
            api.analyze_track(key, session["tracks"][0]["id"], ["notes"], {}, False)
            for fmt, depth in [("WAV", "FLOAT"), ("MP3", "192"), ("FLAC", "PCM_16")]:
                output, = export(folder, api._mixer.tracks, session["settings"], "individual", depth, True, "", fmt)
                if not sf.info(output).frames:
                    raise RuntimeError(f"Empty {fmt} export")
            score = folder / "check.gp5"
            desktop.gp5.save(score, dict(tempo=120, num=4, den=4, capo=0, tuning=[64,59,55,50,45,40],
                                         notes=[dict(string=6, fret=0, midi=40, tick=0, end=4)]))
            if guitarpro.parse(str(score)).tempo != 120:
                raise RuntimeError("GP5 check failed")
        finally:
            lib.close()
        import separator_catalog
        if not separator_catalog.setup_tools()["uv"]:
            raise RuntimeError("Missing optional model installer")
        print("Audio, pitch, analysis and GP5 checks passed", flush=True)
        passed = []
        def inspect_window():
            window = desktop.webview.windows[0]
            try:
                for _ in range(150):
                    if window.evaluate_js("document.querySelectorAll('.track canvas').length===1"):
                        if not window.evaluate_js("""
                            (() => {
                              const bar = document.getElementById('messageBar')
                              const list = document.getElementById('messages')
                              const clear = document.getElementById('clearMessages')
                              const retry = document.getElementById('retry')
                              clear.click()
                              notifyUser('Exported ' + 'a'.repeat(300))
                              notifyUser('Analysis finished')
                              notifyUser('Analysis finished')
                              if (list.children.length !== 2 || !clear.offsetHeight ||
                                  !list.firstChild.textContent.startsWith('Analysis') ||
                                  list.scrollWidth > list.clientWidth ||
                                  Math.abs(bar.getBoundingClientRect().bottom - innerHeight) > 1) return false
                              list.querySelector('button').click()
                              if (list.children.length !== 1 || clear.offsetHeight) return false
                              for (let i = 0; i < 12; i++) notifyUser('Test ' + i)
                              if (list.scrollHeight <= list.clientHeight || list.scrollTop) return false
                              retry.hidden = false
                              clear.click()
                              if (list.children.length || !retry.offsetHeight) return false
                              retry.hidden = true
                              return !bar.offsetHeight
                            })()
                        """):
                            raise RuntimeError("Message bar check failed")
                        passed.append(True)
                        return
                    time.sleep(.1)
            finally:
                window.run_js("window.pywebview.api.finish_close()")
        desktop.main(inspect_window)
        if not passed:
            raise RuntimeError("WebView2 failed to load the test project's mixer")
        print("WebView2 mixer and desktop bridge passed")


if __name__ == "__main__":
    check()
