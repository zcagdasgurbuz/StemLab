"""Read INTERSECT manifests and optional local manifests without modifying either."""
import json
import os
from pathlib import Path
import re

INTERSECT = Path(os.environ.get("APPDATA", ".")) / "INTERSECT"


def parse_model(record, folder, source):
    key = record["model_id"]
    runtime = record["runtime"]
    artifact = record["artifacts"]
    name = artifact["release_asset_name"]
    if not isinstance(key, str) or not key or not re.fullmatch(r"[\w .()-]+\.onnx", name):
        raise ValueError("Invalid model ID or ONNX filename")
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        return None
    if not re.fullmatch("[0-9a-f]{64}", artifact["sha256"]["onnx"]):
        raise ValueError("Missing ONNX SHA-256")
    if (runtime["engine"] != "onnxruntime" or runtime["kind"] != "waveform"
            or runtime["channels"] != 2 or runtime["sample_rate_hz"] != 44100
            or runtime.get("recommended_overlap_ratio", .5) != .5):
        raise ValueError("Unsupported audio format or preprocessing")
    chunk = runtime["chunk_size_samples"]
    stems = [s if isinstance(s, str) else s["name"] for s in runtime["stems"]]
    if (type(chunk) is not int or not 0 < chunk <= 1048576 or chunk % 2
            or not 1 <= len(stems) <= 128 or len(stems) != len(set(stems))
            or chunk * len(stems) > 32 * 1024**2
            or not all(isinstance(s, str) and s for s in stems)
            or not all(isinstance(runtime[k], str) and runtime[k] for k in ("input_name", "output_name"))):
        raise ValueError("Invalid waveform configuration")
    return dict(id=key, name=str(record.get("name") or key), source=source,
                stems=stems, size=path.stat().st_size, path=path, record=record)


def discover(local, shared=None):
    shared = shared or INTERSECT / "models"
    found, warnings = {}, []
    for folder, source in [(shared, "INTERSECT"), (local, "Local")]:
        for manifest in sorted(folder.glob("*.json"), reverse=True):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8-sig"))
                records = data.get("models", [data])
                if not isinstance(records, list):
                    raise ValueError("Expected a list of models")
            except (OSError, ValueError, AttributeError) as exc:
                warnings.append(f"{manifest.name}: {exc}")
                continue
            for record in records:
                try:
                    item = parse_model(record, folder, source)
                    if item:
                        found.setdefault(item["id"], item)
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    warnings.append(f"{manifest.name}: {exc}")
    return found, warnings


def runtime_path():
    folder = INTERSECT / "ort" / "win-x64-directml"
    versions = [p for p in folder.glob("*/lib/onnxruntime.dll")
                if re.fullmatch(r"\d+(\.\d+)+", p.parents[1].name)]
    if not versions:
        raise RuntimeError("Install the Windows DirectML runtime bundle in INTERSECT.")
    return max(versions, key=lambda p: tuple(map(int, p.parents[1].name.split("."))))
