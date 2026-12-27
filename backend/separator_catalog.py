"""Pinned public models. Reading the catalog never imports Torch or accesses the network."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil

CACHE = Path(__file__).resolve().parents[1] / "Cache"
PYTHON = CACHE / "separator-env" / "Scripts" / "python.exe"
FOLDER = CACHE / "separator-models"
WORKER = Path(__file__).with_name("separator_worker.py")
MODELS = json.loads(Path(__file__).with_name("separator_models.json").read_text())
MIRROR = "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
DATA = "https://raw.githubusercontent.com/TRvlvr/application_data/main/"


def command(key, action):
    if action == "cuda":
        return [*cuda_command(WORKER.name), key, action]
    return [str(PYTHON), "-X", "utf8", str(WORKER), key, action]


def probe():
    if not PYTHON.is_file():
        return {}
    try:
        output = subprocess.check_output(command("-", "probe"), text=True, timeout=45,
                                         creationflags=subprocess.CREATE_NO_WINDOW,
                                         stderr=subprocess.DEVNULL)
        return json.loads(output)["devices"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}


def setup_tools():
    return dict(uv=(CACHE / "separator-packages/bin/uv.exe").is_file() or bool(shutil.which("uv")),
                powershell=bool(shutil.which("powershell.exe")),
                script=(CACHE.parent / "Setup-Separator.ps1").is_file(),
                environment=PYTHON.is_file(), nvidia=bool(shutil.which("nvidia-smi")))


def cuda_installed():
    return PYTHON.is_file() and (CACHE / "onnx-cuda/onnxruntime/capi/onnxruntime_providers_cuda.dll").is_file()


def cuda_command(script):
    return [str(PYTHON), "-I", "-X", "utf8", str(Path(__file__).with_name(script)), "--onnx-cuda"]


def install_cuda():
    # Keep both the desktop DirectML package and audio-separator's CPU package intact.
    uv = CACHE / "separator-packages/bin/uv.exe"
    if not uv.is_file():
        uv = shutil.which("uv")
    if not uv or not PYTHON.is_file():
        raise RuntimeError("Install uv and the NVIDIA separator first.")
    wheel = "onnxruntime-gpu==1.32.0 --hash=sha256:d8bc5d7668872889d605c1e7253581e021db7dea41a142ad2ab78d6d96f3f289"
    log = CACHE / "separator-setup.log"
    env = dict(os.environ, UV_CACHE_DIR=str(CACHE / "uv"), UV_SYSTEM_CERTS="true", UV_HTTP_TIMEOUT="180")
    with log.open("wb") as stream:
        result = subprocess.run([str(uv), "pip", "install", "--no-config", "--python", str(PYTHON),
                                 "--only-binary", ":all:", "--no-deps", "--require-hashes", "--reinstall",
                                 "--target", str(CACHE / "onnx-cuda"), "-r", "-"],
                                input=wheel.encode("ascii"), env=env, stdout=stream, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(f"ONNX CUDA installation failed. Check {log} for details.")


def setup_runtime(device):
    if device == "onnx-cuda":
        return install_cuda()
    if device not in ("cpu", "cuda"):
        raise ValueError("Choose CPU, CUDA or ONNX CUDA.")
    tools = setup_tools()
    if not all(tools[k] for k in ("uv", "powershell", "script")):
        raise RuntimeError("Setup needs uv, Windows PowerShell and Setup-Separator.ps1.")
    CACHE.mkdir(exist_ok=True)
    log = CACHE / "separator-setup.log"
    with log.open("wb") as stream:
        result = subprocess.run([shutil.which("powershell.exe"), "-NoProfile", "-NonInteractive",
                                 "-File", str(CACHE.parent / "Setup-Separator.ps1"), "-Device", device],
                                cwd=CACHE.parent, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(f"Installation failed. Check {log} for details.")


def entry(key, devices, onnx_cuda=False):
    spec = MODELS[key]
    paths = [FOLDER / name for name in spec["files"]]
    allowed = list(devices)
    if spec["architecture"] == "MDX-Net":
        allowed = ["torch-cpu"] if "torch-cpu" in devices else []
        if onnx_cuda and "torch-gpu" in devices:
            allowed.insert(0, "cuda")
    return dict(**spec, id=key, source="audio-separator", engine="audio-separator",
                location=str(paths[0]), devices=allowed, params={}, channels=2, rate=44100,
                defaults=spec["stems"][:1] if spec["category"] == "Restoration" else spec["stems"],
                tags=["denoise", "cleanup"] if key in ("sep.noise", "sep.lite") else [],
                license="", size=sum(p.stat().st_size for p in paths) if all(p.is_file() for p in paths) else 0)


def verify(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Checksum mismatch for {path.name}. Reinstall the model.")


def partial(path, pid):
    return path.with_suffix(f"{path.suffix}.{pid}.part")


def install(spec, report):
    from urllib.request import urlopen
    FOLDER.mkdir(parents=True, exist_ok=True)
    for index, (name, digest) in enumerate(spec["files"].items(), 1):
        path = FOLDER / name
        if path.is_file():
            try:
                verify(path, digest)
                continue
            except ValueError:
                pass
        url = DATA + path.stem + "/model_data_new.json" if name.endswith(".json") else MIRROR + name
        tmp = partial(path, os.getpid())
        report(done=0, total=0, file=index, count=len(spec["files"]))
        try:
            with urlopen(url, timeout=90) as response, tmp.open("wb") as out:
                total = int(response.headers.get("Content-Length", 0))
                while block := response.read(1024 * 1024):
                    out.write(block)
                    report(done=out.tell(), total=total, file=index, count=len(spec["files"]))
            verify(tmp, digest)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
