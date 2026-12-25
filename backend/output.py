"""Prefer a low-latency shared Windows stream on the user's default endpoint."""
import sounddevice as sd
from mixer import RATE


BUFFER_SIZES = (512, 1024, 2048)
DEFAULT_BUFFER = 1024


def start_output(callback, frames=DEFAULT_BUFFER):
    if frames not in BUFFER_SIZES:
        raise ValueError("Unsupported output buffer size")
    options = dict(samplerate=RATE, channels=2, dtype="float32", callback=callback)
    default = sd.query_devices(kind="output")
    for device in sd.query_devices():
        if (device["name"] == default["name"] and device["max_output_channels"] >= 2
                and sd.query_hostapis(device["hostapi"])["name"] == "Windows WASAPI"):
            try:
                return _start(**options, device=device["index"], latency="low", blocksize=frames)
            except sd.PortAudioError:
                break
    return _start(**options, blocksize=frames)


def _start(**kwargs):
    stream = sd.OutputStream(**kwargs)
    try:
        stream.start()
    except Exception:
        stream.close()
        raise
    return stream
