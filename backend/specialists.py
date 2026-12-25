"""Optional, local single-stem transcription. Heavy imports stay in the worker."""
import sys
import zipfile

import analysis_models as models

ROOT = models.CACHE / "specialists"
SOME_REV = "e523eef70777c1370199363de03eb37d66dce76e"
ADTOF_REV = "85c192e78f716ea0b111cc8a5ee4a8f6a3a4f8a9"
SOME = ROOT / ("SOME-" + SOME_REV)
ADTOF = ROOT / ("ADTOF-pytorch-" + ADTOF_REV) / "src"
SINGER = ROOT / "0119_continuous256_5spk"
CHECKPOINT = SINGER / "model_ckpt_steps_100000_simplified.ckpt"
PITCH = ROOT / "model.pt"
DRUMS = ADTOF / "adtof_pytorch/data/adtof_frame_rnn_pytorch_weights.pth"
PACKAGES = ROOT / "packages"

REGISTRY = {
    "some": dict(label="SOME + RMVPE", instrument="voice", engine="some-0119-" + SOME_REV[:10] + "-rmvpe230917-v1",
                 files={CHECKPOINT: "aa710fce920b4dae281b0e6cc2acba83345d82ee62d51f7bafeb29636f28f97c",
                        SINGER / "config.yaml": "3719983d1fbc95d804c38fd08fb956a18a467417b52e295c57ccc35f30910910",
                        PITCH: "19dc1809cf4cdb0a18db93441816bc327e14e5644b72eeaae5220560c6736fe2"}),
    "adtof": dict(label="ADTOF", instrument="drums", engine="adtof-" + ADTOF_REV[:10] + "-v1",
                  files={DRUMS: "1bc986e596ec47ba0b44916f87cd4a39f0b2bec23596df3fb5d0e87749217320"}),
}


def problem(key):
    required = [models.PYTHON, PACKAGES / "mido/__init__.py", *REGISTRY[key]["files"]]
    if key == "some":
        required.append(SOME / "inference/me_infer.py")
    else:
        required.extend([ADTOF / "adtof_pytorch/__init__.py", PACKAGES / "pretty_midi/__init__.py"])
    if not all(path.is_file() for path in required):
        return "Run Setup-Specialists.ps1 in the StemLab folder."
    return ""


def verify(key):
    for path, digest in REGISTRY[key]["files"].items():
        try:
            models.verify(path, digest)
        except ValueError:
            raise ValueError(f"Invalid {path.name}. Run Setup-Specialists.ps1 again.") from None


def setup():
    archives = {
        "some.zip": (f"https://codeload.github.com/openvpi/SOME/zip/{SOME_REV}",
                     "0c2a4720f04d802dab0d7b2ba7ed291ee191d74fcde1f8eee07f48e6d0f8b51f"),
        "singer.zip": ("https://github.com/openvpi/SOME/releases/download/v1.0.0-baseline/0119_continuous128_5spk.zip",
                       "bc91b1afc3ae350bd70d36ec418c471baa65c94fbeeaa09d6e178cbcfca886ec"),
        "rmvpe.zip": ("https://github.com/yxlllc/RMVPE/releases/download/230917/rmvpe.zip",
                      "54ae40d9c066d998b94574f6ef0deea19ed1565bd655b3f0d9b1ad612fb5309c"),
        "adtof.zip": (f"https://codeload.github.com/xavriley/ADTOF-pytorch/zip/{ADTOF_REV}",
                      "8611dfd5710620e9eb3c0612b7a6a4ec41d64ac911baadd60fca5653579abbcb"),
    }
    ROOT.mkdir(exist_ok=True, parents=True)
    for name, (url, digest) in archives.items():
        archive = ROOT / name
        models.fetch(archive, url, digest)
        with zipfile.ZipFile(archive) as z:
            for member in z.namelist():
                if name == "adtof.zip" and "/src/adtof_pytorch/" not in member:
                    continue
                if member.endswith((".py", ".pth", ".pt", ".ckpt", ".yaml", "LICENSE")):
                    z.extract(member, ROOT)
    # The pinned upstream imports training and Praat helpers even though
    # neither is used by this inference path.
    for module, unused in (("utils/__init__.py", "from utils.training_utils import get_latest_checkpoint_path"),
                           ("inference/me_infer.py", "from utils.binarizer_utils import get_pitch_parselmouth")):
        path = SOME / module
        path.write_text(path.read_text(encoding="utf8").replace(unused, ""), encoding="utf8")
    for key in REGISTRY:
        verify(key)
        if issue := problem(key):
            raise RuntimeError(issue)
        print(REGISTRY[key]["label"], "ready")


def detect_drums(audio, rate, device):
    import adtof_pytorch as ad
    from adtof_pytorch.audio import create_adtof_processor
    import torch

    processor = create_adtof_processor(sample_rate=rate)
    model = ad.create_frame_rnn_model(processor.get_n_bins())
    ad.load_pytorch_weights(model, str(DRUMS), strict=True)
    model.eval().to(device)
    features = processor.apply_filterbank(processor.compute_stft(audio))
    x = torch.from_numpy(features.T.copy()).float()[None, :, :, None].to(device)
    peaks = ad.PeakPicker(fps=100).pick(model(x).cpu().numpy(), labels=ad.LABELS_5)[0]
    # Drum hits are onsets. The short interval is for drawing and seeking.
    return [(t, t + .1, pitch) for pitch, times in peaks.items() for t in times]


def refine_pitch(estimate, frequencies):
    import numpy as np

    voiced = frequencies[frequencies > 0]
    if len(voiced) >= max(3, len(frequencies) * .5):
        pitch = 69 + 12 * np.log2(np.median(voiced) / 440)
        # Keep SOME on uncertain transitions and octave disagreements.
        if abs(pitch - estimate) <= 1.5:
            return round(float(pitch))
    return round(float(estimate))


def detect_voice(audio, rate, device):
    from inference import MIDIExtractionInference
    from modules.rmvpe import RMVPE
    from utils.slicer2 import Slicer
    import yaml

    config = yaml.safe_load((SINGER / "config.yaml").read_text(encoding="utf8"))
    if config["audio_sample_rate"] != rate:
        raise ValueError("Unexpected SOME sample rate.")
    singer = MIDIExtractionInference(config, CHECKPOINT, device=device)
    pitch = RMVPE(PITCH, device=device)
    events = []
    for segment in Slicer(sr=rate, max_sil_kept=1000).slice(audio):
        wave = segment["waveform"]
        # Bound attention memory on stems that have no silent gaps.
        for i in range(0, len(wave), 20 * rate):
            chunk = wave[i:i+20 * rate]
            if len(chunk) < rate // 20 or not chunk.any():
                continue
            data = singer.postprocess(singer.forward_model(singer.preprocess(chunk)))
            f0 = pitch.infer_from_audio(chunk, sample_rate=rate)
            offset = segment["offset"] + i / rate
            start = 0.
            for value, duration, rest in zip(data["note_midi"], data["note_dur"], data["note_rest"]):
                end = start + float(duration)
                if not rest:
                    hz = f0[round(start * 100):round(end * 100)]
                    events.append((offset + start, offset + min(end, len(chunk)/rate), refine_pitch(value, hz)))
                start = end
    return events


def run(samples, rate, key):
    verify(key)
    sys.path[:0] = [str(PACKAGES), str(SOME if key == "some" else ADTOF)]
    import numpy as np
    import torch
    from music_features import NAMES

    device = "cuda" if torch.cuda.is_available() else "cpu"
    audio = samples.mean(axis=1, dtype=np.float32)
    instrument = REGISTRY[key]["instrument"]
    notes = []
    if len(audio) >= rate // 10 and np.max(np.abs(audio)) > 1e-6:
        with torch.inference_mode():
            detect = detect_voice if key == "some" else detect_drums
            for a, b, midi in detect(audio, rate, device):
                b = min(b, len(audio)/rate)
                if 0 <= a < b and 0 <= midi <= 127:
                    label = NAMES[midi % 12] + str(midi // 12 - 1)
                    notes.append([float(a), float(b), label, instrument, int(midi)])
    return dict(notes=sorted(notes), noteDevice=device)


if __name__ == "__main__":
    setup()
