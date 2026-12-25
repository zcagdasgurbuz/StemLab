"""Pinned optional neural analysis dependencies. Only explicit setup accesses the network."""
from pathlib import Path
import hashlib
import zipfile

CACHE = Path(__file__).resolve().parents[1] / "Cache"
PYTHON = CACHE / "separator-env" / "Scripts" / "python.exe"
MODELS = CACHE / "analysis-models"
PACKAGES = CACHE / "analysis-packages"
COMMIT = "aa6e3a8d7b017f082fd2aaff9329d5c26af49c03"
CHORD = MODELS / ("ChordMini-" + COMMIT)
WEIGHTS = CHORD / "checkpoints/2e1d_model_best.pth"
BEAT = MODELS / "final0.ckpt"
BEAT_SHA = "8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331"
CHORD_SHA = "ecc3de5e7b5b4affdd8e903106e11c24440631e5f43cf22d2a5975b3f160229a"
ENGINE = "beat-this-1.1.0-final0+chordmini-" + COMMIT[:10] + "-v1"


def ready():
    return all(p.is_file() for p in (PYTHON, BEAT, WEIGHTS, PACKAGES / "beat_this/inference.py",
                                     CHORD / "src/models/chord_net.py"))


def verify(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Invalid {path.name}. Run analysis setup again.")


def fetch(path, url, digest):
    import shutil
    from urllib.request import urlopen
    if path.exists():
        try:
            verify(path, digest)
            return
        except ValueError:
            pass
    tmp = path.with_suffix(".part")
    try:
        print("Downloading", path.name, flush=True)
        with urlopen(url, timeout=120) as response, tmp.open("wb") as f:
            shutil.copyfileobj(response, f)
        verify(tmp, digest)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def setup():
    if not PYTHON.exists():
        raise RuntimeError("Run Setup-Separator.ps1 first.")
    MODELS.mkdir(parents=True, exist_ok=True)
    wheel = PACKAGES / "beat-this.whl"
    PACKAGES.mkdir(exist_ok=True)
    fetch(wheel, "https://files.pythonhosted.org/packages/ce/0e/e23cbbe6e3efcd54e84dec22b6d88954655036a993cc3843ab741bc24de4/beat_this-1.1.0-py3-none-any.whl",
          "3f2b2d1e027c6dac380bf80c71555e3c28a4036a7f1af20129a945915a72a645")
    with zipfile.ZipFile(wheel) as z:
        z.extractall(PACKAGES)
    fetch(BEAT, "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt", BEAT_SHA)
    archive = MODELS / "cm.zip"
    fetch(archive, "https://codeload.github.com/ptnghia-j/ChordMini/zip/" + COMMIT,
          "e164737fd7b0b07158c50fa0da299f5bc0f69188e06b2e3eb607f2735c1cd6f2")
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name.endswith((".py", "/LICENSE", "/2e1d_model_best.pth")):
                z.extract(name, MODELS)
    verify(WEIGHTS, CHORD_SHA)
    archive.unlink()
    print("Analysis models ready.")


if __name__ == "__main__":
    setup()
