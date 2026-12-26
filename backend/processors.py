"""Local processing contracts shared by the catalog and worker."""
from pathlib import Path

WPE_ID = "stemlab.wpe"
BUILTIN = dict(
    id=WPE_ID, name="Reduce reverb · WPE", source="Built in", size=0,
    path=Path(__file__).resolve(), stems=["dry"], category="Restoration",
    description="Reduces late room reflections. Try an isolated voice or instrument. High strength may shorten sustained notes.",
    tags=["de-reverb", "dereverb", "room", "cleanup"], architecture="Weighted prediction error",
    devices=["local"], license="", record=dict(runtime=dict(engine="wpe", kind="waveform",
        chunk_size_samples=196608, channels=2, sample_rate_hz=44100)),
    parameters=["strength", "delay"], defaults=["dry"])


def describe(record, stems):
    rt = record["runtime"]
    info = record.get("processing", {})
    if not isinstance(info, dict):
        raise ValueError("Invalid processing metadata")
    category = info.get("category", "Separation")
    tags = info.get("tags", [])
    architecture = "MDX spectrogram" if rt["kind"] == "mdx" else "Waveform ONNX"
    devices = info.get("devices", ["cpu", "dml", "cuda"])
    parameters = info.get("parameters", [])
    defaults = info.get("defaults", stems if len(stems) <= 6 else [])
    if not isinstance(category, str) or not category.strip():
        raise ValueError("Expected a category name")
    for values in (tags, parameters, defaults, devices):
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise ValueError("Expected lists of processing options")
    # Old manifests sometimes list the retired external runtime alongside native providers.
    devices = [device for device in devices if device != "shared"]
    if not devices or not set(devices) <= {"cpu", "dml", "cuda"}:
        raise ValueError("Unsupported ONNX device")
    if not set(defaults) <= set(stems):
        raise ValueError("Unknown default output")
    if parameters and (parameters != ["strength"] or len(stems) != 1):
        raise ValueError("Only single-output models support strength")
    return dict(category=category, tags=tags, parameters=parameters, defaults=defaults,
                description=str(info.get("description", "")),
                architecture=str(info.get("architecture", architecture)),
                devices=devices, license=str(record.get("license", "")))


def options(item, values):
    accepted = item.get("parameters", [])
    if not isinstance(values, dict) or not set(values) <= set(accepted):
        raise ValueError("Unknown processing option")
    result = {}
    for key in accepted:
        default = 3 if key == "delay" else (25 if item["id"] == WPE_ID else 100)
        value = values.get(key, default)
        low, high = (2, 8) if key == "delay" else (0, 100)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Invalid {key}")
        result[key] = value
    return result


def shapes(rt, count):
    n, channels = rt["chunk_size_samples"], rt["channels"]
    if rt.get("kind") == "mdx":
        fft, hop, bins = rt["fft_size"], rt["hop_length"], rt["frequency_bins"]
        if (channels != 2 or count not in (1, 2) or
                any(type(x) is not int for x in (fft, hop, bins)) or
                not 8 <= fft <= min(16384, n) or fft % 2 or
                not 1 <= hop <= fft//2 or n % hop or not 4 <= bins <= fft//2+1 or
                bins*(n//hop+1) > 4*1024**2 or "output_layout" in rt):
            raise ValueError("Invalid MDX spectrogram dimensions")
        scale = rt.get("compensation", 1)
        if type(scale) not in (int, float) or not 0 < scale <= 4:
            raise ValueError("Invalid MDX compensation")
        dims = (1, 4, bins, n//hop+1)
        return dims, dims
    layout = rt.get("output_layout", "stems")
    if layout == "stems":
        return (1, channels, n), (1, count, channels, n)
    if count == 1 and layout == "audio":
        return (1, channels, n), (1, channels, n)
    if count == 1 and channels == 1 and layout == "mono":
        return (1, n), (1, n)
    raise ValueError("Incompatible output layout, channels or stem count")


def mdx(run, rt, count):
    """Centered complex stereo STFT to primary waveform and optional residual."""
    import numpy as np
    from scipy.fft import rfft, irfft

    dims, _ = shapes(rt, count)
    fft, hop = rt["fft_size"], rt["hop_length"]
    bins, frames = dims[-2:]
    window = np.hanning(fft+1)[:-1].astype("float32")
    n = rt["chunk_size_samples"]
    normal = np.zeros(n+fft, dtype="float32")
    for start in range(0, n+1, hop):
        normal[start:start+fft] += window**2

    def infer(chunk):
        padded = np.pad(chunk.T, ((0, 0), (fft//2, fft//2)), mode="reflect")
        slices = np.lib.stride_tricks.sliding_window_view(padded, fft, axis=1)[:, ::hop, :]
        spectrum = rfft(slices*window)[:, :, :bins].transpose(0, 2, 1)
        packed = np.stack((spectrum.real, spectrum.imag), axis=1).reshape(dims)
        packed[:, :, :3] = 0
        predicted = run(np.ascontiguousarray(packed))
        if predicted.shape != dims:
            raise ValueError("Unexpected MDX output")
        pairs = predicted.reshape(2, 2, bins, frames)
        wave = irfft((pairs[:, 0]+1j*pairs[:, 1]).transpose(0, 2, 1), n=fft)*window
        out = np.zeros((2, n+fft), dtype="float32")
        for j, start in enumerate(range(0, n+1, hop)):
            out[:, start:start+fft] += wave[:, j]
        valid = slice(fft//2, fft//2+n)
        primary = out[:, valid]/normal[valid]*rt.get("compensation", 1)
        return primary[None] if count == 1 else np.stack([primary, chunk.T-primary])
    return infer


def adapt(run, rt, count):
    if rt.get("kind") == "mdx":
        return mdx(run, rt, count)
    return waveform(run, rt, count)


def waveform(run, rt, count):
    import numpy as np
    ins, outs = shapes(rt, count)

    def infer(chunk):
        channels = rt["channels"]
        parts = []
        for offset in range(0, 2, channels):
            x = np.ascontiguousarray(chunk[:, offset:offset+channels].T.reshape(ins))
            y = run(x)
            if y.shape != outs:
                raise ValueError("Invalid model output shape")
            # The shared runtime reuses its output buffer on the next call.
            parts.append(y.reshape(count, channels, len(chunk)).copy() if channels == 1 else y[0])
        return np.concatenate(parts, axis=1) if channels == 1 else parts[0].reshape(count, 2, len(chunk))
    return infer


def wpe(chunk, delay):
    """Estimate late reflections with a regularized, delayed stereo predictor."""
    import numpy as np
    from scipy.signal import stft, istft

    n, hop, taps = 2048, 512, 6
    _, _, spectrum = stft(chunk.T, nperseg=n, noverlap=n-hop)
    # Frequency, time, stereo. Bound memory by solving small frequency batches.
    data = spectrum.transpose(1, 2, 0)
    dry = data.copy()
    start = delay + taps - 1
    for i in range(0, len(data), 64):
        band = data[i:i+64]
        target = band[:, start:]
        history = np.concatenate([band[:, start-lag:-lag] for lag in range(delay, delay+taps)], axis=2)
        estimate = target
        floor = np.maximum(np.mean(abs(target)**2, axis=(1, 2), keepdims=True)*.01, 1e-14)
        for _ in range(2):
            power = np.maximum(np.mean(abs(estimate)**2, axis=2, keepdims=True), floor)
            weighted = (history.conj()/power).transpose(0, 2, 1)
            covariance = weighted @ history
            diag = np.arange(taps*2)
            covariance[:, diag, diag] += .001 * np.trace(covariance, axis1=1, axis2=2).real[:, None] + 1e-5
            filters = np.linalg.solve(covariance, weighted @ target)
            estimate = target - history @ filters
        # Keep a poor prediction from amplifying quiet bins.
        ratio = np.minimum(1., abs(estimate)/np.maximum(abs(target), 1e-12))
        # Preserve attacks whose energy is rising above the delayed context.
        past = np.mean(abs(history)**2, axis=2, keepdims=True)
        onset = np.clip((abs(target)**2/(past+floor)-1)/3, 0., 1.)
        dry[i:i+64, start:] = target * (ratio + (1.-ratio)*onset)
    _, out = istft(dry.transpose(2, 0, 1), nperseg=n, noverlap=n-hop)
    return out[None, :, :len(chunk)]
