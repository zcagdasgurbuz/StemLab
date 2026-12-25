"""Prefer a low-latency shared Windows stream on the user's default endpoint."""
import sounddevice as sd
from mixer import RATE


def start_output(callback):
    options = dict(samplerate=RATE, channels=2, dtype="float32", callback=callback)
    default = sd.query_devices(kind="output")
    for device in sd.query_devices():
        if (device["name"] == default["name"] and device["max_output_channels"] >= 2
                and sd.query_hostapis(device["hostapi"])["name"] == "Windows WASAPI"):
            try:
                return _start(**options, device=device["index"], latency="low", blocksize=512)
            except sd.PortAudioError:
                break
    return _start(**options, blocksize=1024)


def _start(**kwargs):
    stream = sd.OutputStream(**kwargs)
    try:
        stream.start()
    except Exception:
        stream.close()
        raise
    return stream
