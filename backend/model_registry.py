"""Read INTERSECT manifests and optional local manifests without modifying either."""
import json
import os
from pathlib import Path
import re
from processors import WPE_ID, describe, shapes

INTERSECT = Path(os.environ.get("APPDATA", ".")) / "INTERSECT"


def parse_model(record, folder, source):
    key = record["model_id"]
    runtime = record["runtime"]
    artifact = record["artifacts"]
    name = artifact["release_asset_name"]
    if not isinstance(key, str) or not key or key.startswith("sep.") or key == WPE_ID or not re.fullmatch(r"[\w .()-]+\.onnx", name):
        raise ValueError("Invalid model ID or ONNX filename")
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        return None
    if not re.fullmatch("[0-9a-f]{64}", artifact["sha256"]["onnx"]):
        raise ValueError("Missing ONNX SHA-256")
    if (runtime["engine"] != "onnxruntime" or runtime["kind"] not in ("waveform", "mdx")
            or type(runtime["channels"]) is not int or runtime["channels"] not in (1, 2) or runtime["sample_rate_hz"] != 44100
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
    shapes(runtime, len(stems))
    return dict(**describe(record, stems), id=key, name=str(record.get("name") or key), source=source,
                stems=stems, size=path.stat().st_size, path=path, record=record)


DOWNLOADS = json.loads(Path(__file__).with_name("downloads.json").read_text(encoding="utf8"))


def discover(local, shared=None, extra=()):
    shared = shared or INTERSECT / "models"
    found, warnings = {}, []
    folders = [(shared, "INTERSECT"), (local, "Local")]
    folders.extend((folder, folder.name) for folder in extra)
    for folder, source in folders:
        if not folder.is_dir():
            if folder in extra:
                warnings.append(f"Folder unavailable: {folder}")
            continue
        known = {r["artifacts"]["release_asset_name"] for r in DOWNLOADS}
        for item in DOWNLOADS:
            model = parse_model(item, folder, source)
            if model:
                found.setdefault(model["id"], model)
        for manifest in sorted(folder.glob("*.json"), reverse=True):
            try:
                if manifest.stat().st_size > 2_000_000:
                    continue
                data = json.loads(manifest.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict) or not ("models" in data or "model_id" in data):
                    continue
                records = data.get("models", [data])
                if not isinstance(records, list):
                    raise ValueError("Expected a list of models")
            except (OSError, ValueError, AttributeError) as exc:
                warnings.append(f"{manifest.name}: {exc}")
                continue
            for record in records:
                try:
                    if not isinstance(record, dict) or not isinstance(record.get("runtime"), dict):
                        raise ValueError("Expected a model with a runtime")
                    if isinstance(record,dict) and isinstance(record.get("artifacts"),dict):
                        filename = record["artifacts"].get("release_asset_name")
                        if isinstance(filename,str):
                            known.add(filename)
                    item = parse_model(record, folder, source)
                    if item:
                        found.setdefault(item["id"], item)
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    warnings.append(f"{manifest.name}: {exc}")
        for path in folder.glob("*.onnx"):
            if path.name not in known:
                warnings.append(f"{path.name} needs a matching JSON manifest.")
    return found, warnings


def runtime_path():
    folder = INTERSECT / "ort" / "win-x64-directml"
    versions = [p for p in folder.glob("*/lib/onnxruntime.dll")
                if re.fullmatch(r"\d+(\.\d+)+", p.parents[1].name)]
    if not versions:
        raise RuntimeError("Install the Windows DirectML runtime bundle in INTERSECT.")
    return max(versions, key=lambda p: tuple(map(int, p.parents[1].name.split("."))))
