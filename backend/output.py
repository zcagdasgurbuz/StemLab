"""Shared stereo playback with a persistent endpoint preference."""
import sounddevice as sd
from mixer import RATE


BUFFER_SIZES = (512, 1024, 2048)
DEFAULT_BUFFER = 1024


def _endpoints():
    # PortAudio indices can change between launches. Resolve by host and name.
    devices = sd.query_devices()
    for host in ("Windows WASAPI", "Windows DirectSound", "MME"):
        for api in sd.query_hostapis():
            if api["name"] != host:
                continue
            outputs = {}
            default = ""
            for index in api["devices"]:
                device = devices[index]
                if device["max_output_channels"] < 2:
                    continue
                name = device["name"]
                label = name
                n = 1
                while label in outputs:
                    n += 1
                    label = f"{name} ({n})"
                outputs[label] = index
                if index == api["default_output_device"]:
                    default = label
            if outputs:
                return outputs, default, host
    return {}, "", ""


def output_choices():
    outputs, default, _ = _endpoints()
    return dict(names=sorted(outputs, key=str.casefold), default=default)


def _route(name):
    outputs, default, host = _endpoints()
    if name and name not in outputs:
        raise ValueError("Saved output unavailable. Choose another device in Settings or reconnect and restart StemLab.")
    if not name and not default:
        return {}
    route = dict(device=outputs[name or default])
    if host == "Windows WASAPI":
        route["extra_settings"] = sd.WasapiSettings(auto_convert=True)
    return route


def check_output(name):
    if not isinstance(name, str):
        raise ValueError("Invalid output device.")
    if name:
        sd.check_output_settings(**_route(name), samplerate=RATE, channels=2, dtype="float32")


def start_output(callback, frames=DEFAULT_BUFFER, name=""):
    if frames not in BUFFER_SIZES:
        raise ValueError("Unsupported output buffer size")
    options = dict(samplerate=RATE, channels=2, dtype="float32", callback=callback, blocksize=frames)
    try:
        return _start(**options, **_route(name), latency="low")
    except sd.PortAudioError as exc:
        if name:
            raise ValueError(f"Cannot open {name}. Check the output device in Settings. {exc}") from exc
        return _start(**options)


def _start(**kwargs):
    stream = sd.OutputStream(**kwargs)
    try:
        stream.start()
    except Exception:
        stream.close()
        raise
    return stream
