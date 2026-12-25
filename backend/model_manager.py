"""Own the worker lifetime separately from playback and SQLite."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Lock, Thread

from model_registry import discover, DOWNLOADS, INTERSECT


LABELS = {"dml": "GPU · DirectML", "cuda": "GPU · CUDA", "cpu": "CPU",
          "shared": "GPU · DirectML (INTERSECT bundle)"}


def diagnostics():
    try:
        output = subprocess.check_output(
            [sys.executable, "-X", "utf8", str(Path(__file__).with_name("runtime_probe.py"))],
            timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL, text=True, encoding="utf8")
        return json.loads(output.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"cpu": "Runtime check failed. Check installation, then refresh.",
                "dml": "Not verified", "cuda": "Not verified"}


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

        self.config = root / "model-folders.json"
        try:
            paths = json.loads(self.config.read_text(encoding="utf8"))
            self.extra = [Path(p) for p in paths if isinstance(p,str) and Path(p).is_absolute()]
        except (OSError, ValueError, TypeError):
            self.extra = []
        self.checks = {}

    def folder(self, path=None, remove=None):
        with self.lock:
            if self.worker:
                raise RuntimeError("Unload the model before changing folders.")
            folders = self.extra.copy()
            if remove is not None:
                if remove not in range(len(folders)):
                    raise ValueError("Folder not found")
                folders.pop(remove)
            elif path:
                selected = Path(path).resolve()
                if not selected.is_dir():
                    raise ValueError("Folder unavailable")
                if selected not in [self.local, INTERSECT / "models", *folders]:
                    folders.append(selected)
            tmp = self.config.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(map(str,folders))),encoding="utf8")
            tmp.replace(self.config)
            self.extra = folders

    def catalog(self):
        items, warnings = discover(self.local, extra=self.extra)
        if not self.worker or not self.checks:
            self.checks = diagnostics()
        self.choices = {k:v for k,v in LABELS.items() if self.checks.get(k)=="Ready"}
        models = [dict(id=m["id"], name=m["name"], source=m["source"], stems=m["stems"],
                       size=m["size"], location=str(m["path"])) for m in items.values()]
        downloads = [dict(id=r["model_id"], name=r["name"], file=r["artifacts"]["release_asset_name"],
                          size=r["artifacts"]["release_asset_bytes"]) for r in DOWNLOADS]
        shared = INTERSECT / "models"
        return dict(models=models, warnings=warnings, devices=self.choices,
                    checks=[dict(name=LABELS[k], result=v) for k,v in self.checks.items()],
                    folder=str(self.local), extra=list(map(str,self.extra)),
                    shared=str(shared) if shared.is_dir() else None, downloads=downloads)

    def start(self, key, device):
        with self.lock:
            if self.closed or self.worker:
                raise RuntimeError("Unload the current model first.")
            item = discover(self.local, extra=self.extra)[0].get(key)
            if device not in (self.choices or {}) or not item:
                raise ValueError("Refresh the model list and choose a valid model and device.")
            worker = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(Path(__file__).with_name("model_worker.py")),
                 str(item["path"].parent), key, device], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
