"""Own the worker lifetime separately from playback and SQLite."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Lock, Thread

from model_registry import discover, runtime_path


def devices():
    choices = {}
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
    except (ImportError, OSError):
        providers = []
    for name, key, label in [
        ("DmlExecutionProvider", "dml", "GPU · DirectML"),
        ("CUDAExecutionProvider", "cuda", "GPU · CUDA"),
        ("CPUExecutionProvider", "cpu", "CPU"),
    ]:
        if name in providers:
            choices[key] = label
    try:
        if "dml" not in choices:
            runtime_path()
            choices["shared"] = "GPU · DirectML (INTERSECT bundle)"
    except RuntimeError:
        pass
    return choices


def gpu_memory():
    tool = shutil.which("nvidia-smi")
    if tool:
        try:
            line = subprocess.check_output(
                [tool, "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
                timeout=3, creationflags=subprocess.CREATE_NO_WINDOW, text=True,
                stderr=subprocess.DEVNULL).splitlines()[0]
            name, used, total = line.rsplit(",", 2)
            return dict(name=name, used=int(used), total=int(total))
        except (OSError, subprocess.SubprocessError, IndexError, ValueError):
            pass
    return None


class ModelManager:
    def __init__(self, root):
        self.local = root / "models"
        self.local.mkdir(exist_ok=True)
        self.lock = Lock()
        self.worker = None
        self.state = {"status": "Unloaded"}
        self.choices = None
        self.closed = False

    def catalog(self):
        items, warnings = discover(self.local)
        self.choices = devices()
        return dict(models=[{k:v for k,v in item.items() if k not in ("path", "record")}
                            for item in items.values()], warnings=warnings,
                    devices=self.choices, folder=str(self.local))

    def start(self, key, device):
        with self.lock:
            if self.closed or self.worker:
                raise RuntimeError("Unload the current model first.")
            if device not in (self.choices or {}) or key not in discover(self.local)[0]:
                raise ValueError("Refresh the model list and choose a valid model and device.")
            worker = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(Path(__file__).with_name("model_worker.py")),
                 str(self.local), key, device], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf8",
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.worker = worker
            self.state = dict(status="Loading", key=key, device=device)
            Thread(target=self._observe, args=(worker,), daemon=True).start()

    def _observe(self, worker):
        error = None
        try:
            result = json.loads(worker.stdout.readline())
            if result.get("ready"):
                with self.lock:
                    if self.worker is worker:
                        self.state["status"] = "Loaded"
            else:
                error = result.get("error")
        except (OSError, ValueError):
            error = "Model worker failed to initialize."
        code = worker.wait()
        with self.lock:
            if self.worker is worker:
                self.worker = None
                self.state = dict(status="Error", error=error or f"Model worker exited ({code})")

    def status(self):
        with self.lock:
            return self.state.copy()

    def stop(self, closing=False):
        with self.lock:
            self.closed |= closing
            worker = self.worker
            if worker:
                worker.stdin.close()
                try:
                    worker.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait(timeout=5)
            self.worker = None
            self.state = dict(status="Unloaded")
