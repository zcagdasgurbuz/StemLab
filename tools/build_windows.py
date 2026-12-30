"""Build a self-contained Windows x64 archive from a clean uv-managed CPython."""
from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
UV = ROOT / "Cache/separator-packages/bin/uv.exe"
DIST = ROOT / "dist"
VERSION = (ROOT / "tools/VERSION").read_text(encoding="ascii").strip()
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:\.[a-zA-Z0-9]+)*)?", VERSION):
    raise ValueError("Invalid release version in tools/VERSION")
NAME = f"StemLab-{VERSION}-windows-x64"


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def runtime(app, offline):
    base = Path(sys.base_prefix)
    if sys.platform != "win32" or sys.version_info[:3] != (3, 12, 16) or base.name != "cpython-3.12.16-windows-x86_64-none":
        raise RuntimeError("Use uv-managed Windows x64 Python 3.12.16. See docs/windows.md.")
    if digest(UV) != "6f6a56ca3972fb9cee588969bb47ae8578c8a19e484eb3cb6bea3aeaca8f4646":
        raise RuntimeError("Expected uv 0.14.0 for Windows x64.")
    rt = app / "runtime"
    for name in ("python.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        copy(base / name, rt / name)
    shutil.copytree(base / "DLLs", rt / "DLLs", ignore=shutil.ignore_patterns(
        "*test*.pyd", "_tkinter.pyd", "tk86t.dll", "tcl86t.dll"))
    shutil.copytree(base / "Lib", rt / "Lib", ignore=shutil.ignore_patterns(
        "site-packages", "__pycache__", "*.pyc", "test", "tests", "ensurepip", "idlelib",
        "tkinter", "turtledemo", "sitecustomize.py", "usercustomize.py"))
    (rt / "python312._pth").write_text("DLLs\nLib\nLib/site-packages\n", encoding="ascii")
    env = dict(os.environ, UV_CACHE_DIR=str(ROOT / "Cache/uv"), UV_SYSTEM_CERTS="true")
    subprocess.run([UV, "pip", "install", "--no-config", "--require-hashes", "--link-mode", "copy",
                    "--python", sys.executable, "--target", rt / "Lib/site-packages",
                    "-r", ROOT / "tools/windows.lock", *(["--offline"] if offline else [])],
                   env=env, check=True)
    # The optional setup scripts use this exact path. Never copy the cache directory.
    copy(UV, app / UV.relative_to(ROOT))
    for license in ("LICENSE-APACHE", "LICENSE-MIT"):
        copy(UV.parents[1] / "uv-0.14.0.dist-info/licenses" / license, rt / ("uv-" + license))


def assemble(app, offline):
    subprocess.run([os.environ["COMSPEC"], "/d", "/c", "StemLab.cmd --build-only"], cwd=ROOT,
                   env=dict(os.environ, STEMLAB_NO_PAUSE="1"), check=True)
    for name in ("analysis.py analysis_models.py desktop.py gp5.py history.py migration.py mixer.py "
                 "model_manager.py model_registry.py model_worker.py music_features.py neural_analysis.py "
                 "onnx_engine.py onnx_models.json output.py pitch.py processors.py project_folders.py "
                 "project_io.py projects.py render.py rhythm.py runtime_probe.py schema.sql section_moves.py "
                 "separation.py separator_catalog.py separator_models.json separator_worker.py specialists.py "
                 "storage.py storage_usage.py taskbar.py track_edits.py transcription.py").split():
        copy(ROOT / "backend" / name, app / "backend" / name)
    for name in ("frontend/mixer.js", "frontend/index.html", "frontend/style.css", "frontend/StemLab.ico",
                 "Setup-Separator.ps1", "Setup-Specialists.ps1", "Setup-MuScriptor.ps1",
                 "LICENSE", "ACKNOWLEDGMENTS.md", "requirements.txt", "docs/user-guide.md", "docs/models.md"):
        copy(ROOT / name, app / name)
    copy(ROOT / "tools/portable_check.py", app / "backend/portable_check.py")
    copy(ROOT / "tools/windows.lock", app / "runtime/windows.lock")
    instructions = (ROOT / "tools/START-HERE.txt").read_text(encoding="utf8")
    (app / "START-HERE.txt").write_text(instructions.replace("@VERSION@", VERSION), encoding="utf8")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler, "/nologo", "/target:winexe", "/define:PORTABLE", "/optimize+",
                    "/reference:System.Windows.Forms.dll", f"/win32icon:{app / 'frontend/StemLab.ico'}",
                    f"/out:{app / 'StemLab.exe'}", ROOT / "backend/Launcher.cs"], check=True)
    runtime(app, offline)


def verify(app):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("PYTHON", "UV_", "STEMLAB_", "VIRTUAL_ENV"))}
    env["PATH"] = str(Path(env["WINDIR"]) / "System32")
    env["TEMP"] = env["TMP"] = str(app.parent)
    if subprocess.run([app / "StemLab.exe", "--self-test"], cwd=app.parent, env=env, timeout=120).returncode:
        raise RuntimeError((app / "Cache/launcher.log").read_text(encoding="utf8", errors="replace"))
    print((app / "Cache/launcher.log").read_text(encoding="utf8", errors="replace"))


def main():
    parser = ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        app = Path(tmp) / "StemLab"
        assemble(app, args.offline)
        archive = Path(tmp) / (NAME + ".zip")
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as bundle:
            for path in sorted(app.rglob("*")):
                if not path.is_file() or "__pycache__" in path.relative_to(app).parts or path.suffix == ".pyc":
                    continue
                rel = path.relative_to(app).as_posix()
                if rel.startswith(("runtime/Lib/site-packages/bin/", "runtime/Lib/site-packages/onnxruntime/datasets/")):
                    continue
                if "tests" in path.relative_to(app).parts and ".dist-info/" not in rel:
                    continue
                if path.suffix.lower() in {".wav", ".mp4", ".m4a", ".mp3", ".flac", ".onnx", ".safetensors", ".db"}:
                    raise RuntimeError(f"Unexpected asset in package: {path.name}")
                bundle.write(path, path.relative_to(app.parent))
        with tempfile.TemporaryDirectory(prefix="StemLab check ", dir=ROOT.parent) as outside:
            with ZipFile(archive) as bundle:
                bundle.extractall(outside)
            verify(Path(outside) / "StemLab")
        target = archive.replace(DIST / archive.name)
        checksum = digest(target)
        target.with_suffix(".zip.sha256").write_text(f"{checksum}  {target.name}\n", encoding="ascii", newline="\n")
        print(target, target.stat().st_size, checksum)


if __name__ == "__main__":
    main()
