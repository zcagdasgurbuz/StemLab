"""Filesystem primitives for portable StemLab projects."""
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

import soundfile as sf


def uid():
    return uuid4().hex


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def lock(path):
    if linked(path):
        raise ValueError("Cannot lock a link.")
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError as exc:
        handle.close()
        raise RuntimeError(f"Already open in another session: {path.parent}") from exc


def write(path, data):
    """Flush on the destination volume before the atomic rename."""
    tmp = path.with_name("." + uid() + ".tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def encode(data):
    return (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def blob(folder, kind, digest):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid project asset identifier.")
    sub = folder / kind
    path = sub / (digest + (".json" if kind in ("analysis", "cache") else ""))
    if linked(sub) or linked(path):
        raise ValueError("Linked project files are not supported.")
    return path


def checksum(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def extract_audio(source, target):
    """Stream the first local MP4 audio track into a portable mixer asset."""
    try:
        import av
    except ImportError as exc:
        raise ValueError("MP4 support requires PyAV. Update the StemLab installation.") from exc
    from mixer import RATE
    try:
        with source.open("rb") as file, av.open(file, format="mov") as media:
            if not media.streams.audio:
                raise ValueError(f"{source.name} has no audio track.")
            stream = media.streams.audio[0]
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
            with sf.SoundFile(target, "x", RATE, 2, format="WAV", subtype="PCM_24") as out:
                for frame in media.decode(stream):
                    for chunk in resampler.resample(frame):
                        out.write(chunk.to_ndarray().T)
                for chunk in resampler.resample(None):
                    out.write(chunk.to_ndarray().T)
                if not out.tell():
                    raise ValueError(f"{source.name} has an empty audio track.")
    except av.FFmpegError as exc:
        raise ValueError(f"Cannot decode audio from {source.name}. Check the file or try a WAV copy.") from exc


def publish(folder, source, expected=None):
    """Never link assets across projects. Deduplicate inside one folder only."""
    if expected is None and source.suffix.lower() in {".mp4", ".m4a"}:
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            audio = Path(scratch) / "audio.wav"
            extract_audio(source, audio)
            return publish(folder, audio)
    digest = expected or checksum(source)
    target = blob(folder, "audio", digest)
    if not target.exists():
        tmp = folder / ("." + uid() + ".tmp")
        try:
            with source.open("rb") as src, tmp.open("xb") as dest:
                shutil.copyfileobj(src, dest, 1024 * 1024)
                dest.flush()
                os.fsync(dest.fileno())
            if checksum(tmp) != digest:
                raise ValueError(f"Audio verification failed for {source.name}.")
            info = sf.info(tmp)
            if info.channels not in (1, 2) or info.frames <= 0:
                raise ValueError("Choose nonempty mono or stereo audio.")
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
    elif checksum(target) != digest:
        raise ValueError("Stored audio failed verification.")
    return digest


def report(folder, result):
    data = encode(result)
    digest = sha256(data).hexdigest()
    path = blob(folder, "analysis", digest)
    if not path.exists() or checksum(path) != digest:
        write(path, data)
    return digest


def ordered(rows):
    children = {}
    for row in rows:
        children.setdefault(row["group_id"], []).append(row)
    pending = list(reversed(children.pop(None, [])))
    result = []
    while pending:
        row = pending.pop()
        result.append(row)
        pending.extend(reversed(children.pop(row["id"], [])))
    if children or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Invalid track grouping or duplicate track.")
    return result


class UnsupportedVersion(ValueError):
    pass


def validate(doc):
    if doc["version"] != 2:
        raise UnsupportedVersion("This project needs a different version of StemLab.")
    if not re.fullmatch("[a-f0-9]{32}", doc["id"]) or not isinstance(doc["tracks"], list):
        raise ValueError("Invalid project ID or track list.")
    if not isinstance(doc["name"], str) or not doc["name"].strip() or not -60 <= doc["master"] <= 6:
        raise ValueError("Invalid project name or master level.")
    for r in doc["tracks"]:
        if not (re.fullmatch("[a-f0-9]{32}", r["id"]) and re.fullmatch("[a-f0-9]{64}", r["digest"])
                and isinstance(r["name"], str) and -60 <= r["gain_db"] <= 6 and -1 <= r["pan"] <= 1
                and r["mute"] in (0, 1) and r["solo"] in (0, 1)):
            raise ValueError("Invalid track metadata.")
        if r.get("color") and not re.fullmatch("#[0-9a-fA-F]{6}", r["color"]):
            raise ValueError("Invalid track color.")
    if ordered(doc["tracks"]) != doc["tracks"]:
        raise ValueError("Keep each group together.")
    return doc


def read(folder, warnings=None):
    path = folder / "project.json"
    if linked(path):
        raise ValueError("Project manifest cannot be a link.")
    data = doc = None
    try:
        data = path.read_bytes()
        doc = json.loads(data)
        return validate(doc), data
    except UnsupportedVersion:
        raise
    except (FileNotFoundError, ValueError, KeyError, TypeError) as exc:
        backup = folder / "project.previous.json"
        if not backup.is_file() or linked(backup):
            raise ValueError(f"Missing or damaged project in {folder}") from exc
        restored = backup.read_bytes()
        previous = validate(json.loads(restored))
        if isinstance(doc, dict) and doc.get("id") and doc["id"] != previous["id"]:
            raise ValueError("Backup belongs to a different project. Both files were kept.") from exc
        doc = previous
        message = f"Restored the previous save of {doc['name']}. Recent edits may be missing."
        if data is not None:
            damaged = folder / ("project-" + uid() + ".broken")
            write(damaged, data)
            message += f" Original kept as {damaged.name}."
        write(path, restored)
        if warnings is not None:
            warnings.append(message)
        return doc, restored


def destination(parent, name, unique=False):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if not name or re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.I):
        raise ValueError("Choose a valid Windows folder name.")
    folder = parent / (name + ".stemlab")
    index = 2
    while folder.exists():
        if not unique:
            raise ValueError("Folder already exists. Choose a different name or location.")
        folder = parent / f"{name} ({index}).stemlab"
        index += 1
    return folder


@contextmanager
def building(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        folder = Path(temp) / "project"
        for sub in ("audio", "analysis", "cache"):
            (folder / sub).mkdir(parents=True)
        yield folder
        if target.exists():
            raise FileExistsError(target)
        folder.rename(target)
