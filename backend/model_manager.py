"""Own the worker lifetime separately from playback and SQLite."""
import json
import hashlib
from processors import BUILTIN, WPE_ID, options
from pathlib import Path
import shutil
import subprocess
import sys
from threading import RLock, Thread, Timer, current_thread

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
        self.lock = RLock()
        self._timer = None
        self._minutes = 10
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

    def set_idle(self, minutes):
        with self.lock:
            self._minutes = minutes
            self._arm_idle()

    def _arm_idle(self):
        # All transitions run under the same lock as submit and stop.
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._minutes and self.state["status"] == "Loaded":
            self._timer = Timer(60 * self._minutes, self._expire)
            self._timer.daemon = True
            self._timer.start()

    def _expire(self):
        with self.lock:
            if self._timer is current_thread() and self.state["status"] == "Loaded":
                self.stop()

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
        models = []
        devices = dict(self.choices)
        devices["local"] = "CPU · Built-in processing"
        for m in [*items.values(), BUILTIN]:
            rt = m["record"]["runtime"]
            info = {k: m[k] for k in ("id", "name", "source", "stems", "size", "category",
                                      "description", "architecture", "defaults", "tags", "license")}
            builtin = m["id"] == WPE_ID
            models.append(dict(**info, location="" if builtin else str(m["path"]),
                               devices=[d for d in devices if d in m["devices"]],
                               params=options(m, {}), engine=rt["engine"], channels=rt["channels"],
                               rate=rt["sample_rate_hz"]))
        missing = [r["name"] for r in DOWNLOADS if r["model_id"] not in items]
        shared = INTERSECT / "models"
        return dict(models=models, warnings=warnings, devices=devices,
                    checks=[dict(name=LABELS[k], result=v) for k,v in self.checks.items()],
                    folder=str(self.local), extra=list(map(str,self.extra)),
                    shared=str(shared) if shared.is_dir() else None, missing=missing)

    def start(self, key, device):
        with self.lock:
            if self.closed or self.worker:
                raise RuntimeError("Unload the current model first.")
            builtin = key == WPE_ID
            item = BUILTIN if builtin else discover(self.local, extra=self.extra)[0].get(key)
            if not item or device not in item["devices"] or (not builtin and device not in (self.choices or {})):
                raise ValueError("Refresh the model list and choose a valid model and device.")
            worker = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(Path(__file__).with_name("model_worker.py")),
                 str(item["path"].parent), key, device], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf8",
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.worker = worker
            self.item = item
            self.state = dict(status="Loading", key=key, device=device)
            Thread(target=self._observe, args=(worker,), daemon=True).start()

    def _observe(self, worker):
        error = None
        try:
            for line in worker.stdout:
                result = json.loads(line)
                with self.lock:
                    if self.worker is not worker:
                        return
                    if "error" in result:
                        error = result["error"]
                    elif result.get("ready"):
                        self.state["status"] = "Loaded"
                        self._arm_idle()
                    elif "done" in result:
                        self.state.update(result)
                    elif "frames" in result:
                        self.state.update(status="Complete", frames=result["frames"])
        except (OSError, ValueError):
            error = "Invalid model worker response."
            worker.kill()
        code = worker.wait()
        with self.lock:
            if self.worker is worker:
                self.worker = None
                self.state = dict(status="Error", error=error or f"Model worker exited ({code})")
                self._arm_idle()

    def submit(self, source, destination, names, params=None):
        with self.lock:
            if self.state["status"] != "Loaded":
                raise ValueError("Load a model before separating.")
            if not isinstance(names, list) or not names or len(set(names)) != len(names) or not set(names) <= set(self.item["stems"]):
                raise ValueError("Choose valid output stems.")
            values = options(self.item, {} if params is None else params)
            record = self.item["record"]
            digest = (hashlib.sha256(BUILTIN["path"].read_bytes()).hexdigest()
                      if self.item["id"] == WPE_ID else record["artifacts"]["sha256"]["onnx"])
            job = dict(source=str(source), destination=str(destination), names=names, params=values)
            self.worker.stdin.write(json.dumps(job)+"\n")
            self.worker.stdin.flush()
            self.state.update(status="Separating", done=0, total=0)
            self._arm_idle()
            return dict(model=self.item["id"], device=self.state["device"],
                        sha256=digest, params=values, engine=record["runtime"]["engine"],
                        category=self.item.get("category", "Separation"),
                        chunk=self.item["record"]["runtime"]["chunk_size_samples"],
                        overlap=.5, stems=names)

    def reset_job(self):
        with self.lock:
            if self.state["status"] == "Complete":
                self.state = dict(status="Loaded", key=self.state["key"], device=self.state["device"])
                self._arm_idle()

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
            self._arm_idle()
