"""Own the worker lifetime separately from playback."""
import json
import hashlib
import separator_catalog as sep
from processors import BUILTIN, WPE_ID, options
from pathlib import Path
import shutil
import subprocess
import sys
from threading import RLock, Thread, Timer, current_thread

from model_registry import discover, KNOWN_MODELS, APP_MODELS


LABELS = {"cuda": "GPU · CUDA", "dml": "GPU · DirectML", "cpu": "CPU"}


def cuda_check():
    try:
        result = subprocess.run(sep.cuda_command("runtime_probe.py"), capture_output=True,
                                timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        checks = json.loads(result.stdout.splitlines()[-1])
        status = checks.get("cuda") or "CUDA check failed"
        if result.returncode and status == "Ready":
            return "CUDA check failed"
        return status
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, AttributeError):
        return "CUDA check failed. Check the NVIDIA driver and repair ONNX CUDA."


def diagnostics():
    try:
        output = subprocess.check_output(
            [sys.executable, "-X", "utf8", str(Path(__file__).with_name("runtime_probe.py"))],
            timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL, text=True, encoding="utf8")
        checks = json.loads(output.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        checks = {"cpu": "Runtime check failed. Check installation, then refresh.",
                "dml": "Not verified", "cuda": "Not verified"}
    if sep.cuda_installed():
        checks["cuda"] = cuda_check()
    return checks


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
        self.app_models = APP_MODELS if APP_MODELS.is_dir() and APP_MODELS != self.local else None
        self.lock = RLock()
        self._timer = None
        self._minutes = 10
        self.worker = None
        self.state = {"status": "Unloaded"}
        self.choices = None
        self.separator_devices = None
        self.damaged = set()
        self.closed = False
        self.setting_up = False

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
                if selected not in [self.local, self.app_models, *folders]:
                    folders.append(selected)
            tmp = self.config.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(map(str,folders))),encoding="utf8")
            tmp.replace(self.config)
            self.extra = folders

    def setup_runtime(self, device):
        with self.lock:
            if self.closed or self.worker or self.setting_up:
                raise RuntimeError("Finish the current model operation first.")
            if device == "onnx-cuda":
                if "torch-gpu" not in (self.separator_devices or {}):
                    raise RuntimeError("Set up the NVIDIA separator before installing ONNX CUDA.")
            elif self.separator_devices:
                raise RuntimeError("The separator is already available.")
            self.setting_up = True
        try:
            sep.setup_runtime(device)
            if device == "onnx-cuda":
                result = cuda_check()
                if result != "Ready":
                    raise RuntimeError(result)
                return "ONNX CUDA is ready for local models."
            self.separator_devices = sep.probe()
            if not self.separator_devices:
                raise RuntimeError("Installation finished but the separator check failed. See Cache/separator-setup.log.")
            if device == "cuda" and "torch-gpu" not in self.separator_devices:
                return "CPU is ready. CUDA was unavailable. Check the NVIDIA driver and refresh."
            return "Setup complete. Choose a model in Browse."
        finally:
            with self.lock:
                self.setting_up = False

    def _discover(self):
        folders = [self.app_models, *self.extra] if self.app_models else self.extra
        return discover(self.local, extra=folders)

    def _separator_entry(self, key):
        ready = "cuda" in (self.choices or {}) and sep.cuda_installed()
        return sep.entry(key, self.separator_devices or {}, onnx_cuda=ready)

    def catalog(self, refresh=False):
        items, warnings = self._discover()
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
        if (refresh or not self.separator_devices) and not self.worker and not self.setting_up:
            self.separator_devices = sep.probe()
        self.separator_devices = self.separator_devices or {}
        devices.update(self.separator_devices)
        available = []
        for key in sep.MODELS:
            item = self._separator_entry(key)
            if key in self.damaged:
                item["size"] = 0
            if item["size"]:
                models.append(item)
            available.append(item)
        missing = [r["name"] for r in KNOWN_MODELS if r["model_id"] not in items]
        return dict(tools=sep.setup_tools(), models=models, available=available, separatorFolder=str(sep.FOLDER), warnings=warnings, devices=devices,
                    checks=[dict(name=LABELS[k], result=v) for k,v in self.checks.items()],
                    folder=str(self.local), extra=list(map(str,self.extra)),
                    appFolder=str(self.app_models) if self.app_models else None, missing=missing)

    def install(self, key):
        with self.lock:
            if self.closed or self.worker or self.setting_up:
                raise RuntimeError("Unload the current model first.")
            if key not in sep.MODELS or not self.separator_devices:
                raise ValueError("Check the separator installation and refresh.")
            self._launch(sep.command(key, "install"), key, None, "Downloading")

    def _launch(self, command, key, device, status):
        self.worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf8", creationflags=subprocess.CREATE_NO_WINDOW)
        self.state = dict(status=status, key=key, device=device)
        Thread(target=self._observe, args=(self.worker,), daemon=True).start()

    def start(self, key, device):
        with self.lock:
            if self.closed or self.worker or self.setting_up:
                raise RuntimeError("Unload the current model first.")
            if key in sep.MODELS:
                item = self._separator_entry(key)
                if not item["size"] or device not in item["devices"]:
                    raise ValueError("Refresh and choose an installed model and device.")
                self.item = item
                self._launch(sep.command(key, device), key, device, "Loading")
                return
            builtin = key == WPE_ID
            item = BUILTIN if builtin else self._discover()[0].get(key)
            if not item or device not in item["devices"] or (not builtin and device not in (self.choices or {})):
                raise ValueError("Refresh the model list and choose a valid model and device.")
            self.item = item
            command = (sep.cuda_command("model_worker.py") if device == "cuda" and sep.cuda_installed()
                       else [sys.executable, "-X", "utf8", str(Path(__file__).with_name("model_worker.py"))])
            self._launch([*command, str(item["path"].parent), key, device], key, device, "Loading")

    def _clean_download(self, worker):
        # The process has exited. Never touch completed files or another PID's partials.
        if self.state["status"] == "Downloading":
            for name in sep.MODELS[self.state["key"]]["files"]:
                try:
                    sep.partial(sep.FOLDER / name, worker.pid).unlink(missing_ok=True)
                except OSError:
                    # A locked temporary file must not leave the model manager busy.
                    continue

    def _observe(self, worker):
        installed = False
        error = None
        try:
            for line in worker.stdout:
                result = json.loads(line)
                if not isinstance(result, dict) or not result.keys() & {"error", "installed", "ready", "done", "frames"}:
                    raise ValueError("Unexpected worker message.")
                with self.lock:
                    if self.worker is not worker:
                        return
                    if "error" in result:
                        error = str(result["error"])
                    elif result.get("installed"):
                        installed = True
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
                self._clean_download(worker)
                self.worker = None
                if installed and not code:
                    self.damaged.discard(self.state["key"])
                    self.state = dict(status="Installed", key=self.state["key"])
                else:
                    if error and "out of memory" in error.lower() and self.state.get("device") in ("torch-gpu", "cuda", "dml"):
                        error = "GPU memory exhausted. Close other GPU apps or load the model on CPU. " + error
                    if error and "Checksum mismatch" in error and self.state.get("key") in sep.MODELS:
                        self.damaged.add(self.state["key"])
                        error += " Refresh and open Browse."
                    error = error or f"Model worker exited ({code})"
                    if self.state["status"] == "Downloading":
                        error = "Download interrupted. Retry in Browse to reuse verified files. " + error
                    self.state = dict(status="Error", error=error)
                self._arm_idle()

    def submit(self, source, destination, names, params=None):
        with self.lock:
            if self.state["status"] != "Loaded":
                raise ValueError("Load a model before separating.")
            if not isinstance(names, list) or not names or len(set(names)) != len(names) or not set(names) <= set(self.item["stems"]):
                raise ValueError("Choose valid output stems.")
            values = options(self.item, {} if params is None else params)
            if self.item["id"] in sep.MODELS:
                metadata = dict(engine="audio-separator", files=self.item["files"],
                                sha256=next(v for k,v in self.item["files"].items() if not k.endswith(".yaml")))
            else:
                record = self.item["record"]
                digest = (hashlib.sha256(BUILTIN["path"].read_bytes()).hexdigest()
                          if self.item["id"] == WPE_ID else record["artifacts"]["sha256"]["onnx"])
                metadata = dict(sha256=digest, engine=record["runtime"]["engine"],
                                chunk=record["runtime"]["chunk_size_samples"], overlap=.5)
            job = dict(source=str(source), destination=str(destination), names=names, params=values)
            self.worker.stdin.write(json.dumps(job)+"\n")
            self.worker.stdin.flush()
            self.state.update(status="Separating", done=0, total=0)
            self._arm_idle()
            return dict(model=self.item["id"], device=self.state["device"],
                        params=values, category=self.item.get("category", "Separation"),
                        stems=names, **metadata)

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
                try:
                    worker.stdin.close()
                except BrokenPipeError:
                    pass  # Already exited while cancellation was pending.
                try:
                    worker.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait(timeout=5)
                self._clean_download(worker)
            self.worker = None
            self.state = dict(status="Unloaded")
            self._arm_idle()
