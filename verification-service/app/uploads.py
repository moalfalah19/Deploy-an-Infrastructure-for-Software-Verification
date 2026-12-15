"""Saving uploaded spec files safely into a job folder.

Clients can upload either individual files (Spec.tla, Spec.cfg, ...) or a
single .zip of their spec folder. Uploads are untrusted, so file names are
checked and zip files are extracted carefully (no "../" paths, no symlinks,
size limit).
"""

import io
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import UploadFile

ALLOWED_SUFFIXES = {".tla", ".cfg"}
MAX_FILES = 200


class UploadError(ValueError):
    """The upload is invalid; the message is shown to the client."""


async def save_uploads(files: list[UploadFile], dest: Path, max_bytes: int) -> None:
    dest.mkdir(parents=True, exist_ok=True)

    if len(files) == 1 and (files[0].filename or "").lower().endswith(".zip"):
        data = await _read_limited(files[0], max_bytes)
        _extract_zip(data, dest, max_bytes)
        return

    if len(files) > MAX_FILES:
        raise UploadError(f"Too many files (max {MAX_FILES})")
    total = 0
    for upload in files:
        name = _safe_name(upload.filename or "")
        data = await _read_limited(upload, max_bytes - total)
        total += len(data)
        (dest / name).write_bytes(data)


def resolve_spec(
    spec_dir: Path, spec: str | None, config: str | None, config_required: bool = True
) -> tuple[str, str | None]:
    """Work out which .tla is the main module and which .cfg goes with it.

    TLC always needs a .cfg (`config_required`). Apalache takes its options on
    the command line, so there a .cfg is only used when the client names one.
    """
    tla_files = sorted(p.name for p in spec_dir.glob("*.tla"))
    if not tla_files:
        raise UploadError("No .tla file was uploaded")

    if spec:
        spec = spec if spec.endswith(".tla") else f"{spec}.tla"
        if spec not in tla_files:
            raise UploadError(f"Spec {spec} not found. Uploaded: {', '.join(tla_files)}")
    elif len(tla_files) == 1:
        spec = tla_files[0]
    else:
        # Several modules: pick the one that has a matching .cfg (e.g. MC.tla + MC.cfg).
        with_cfg = [f for f in tla_files if (spec_dir / f"{Path(f).stem}.cfg").is_file()]
        if len(with_cfg) != 1 or not config_required:
            raise UploadError(
                f"Several .tla files uploaded ({', '.join(tla_files)}); "
                "say which one to check with the 'spec' field"
            )
        spec = with_cfg[0]

    if not config and not config_required:
        return spec, None
    config = config or f"{Path(spec).stem}.cfg"
    if not config.endswith(".cfg"):
        config = f"{config}.cfg"
    if _safe_name(config) != config:
        raise UploadError(f"Invalid config name: {config!r}")
    if not (spec_dir / config).is_file():
        raise UploadError(f"Model config {config} not found")
    return spec, config


def _safe_name(filename: str) -> str:
    name = PurePosixPath(filename.replace("\\", "/")).name
    if not name or name.startswith(".") or Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
        raise UploadError(f"Not allowed: {filename!r} (only .tla and .cfg files, or one .zip)")
    return name


async def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UploadError(f"Upload is larger than the limit of {max_bytes} bytes")
    return data


def _extract_zip(data: bytes, dest: Path, max_bytes: int) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UploadError("The .zip file is not valid") from None

    members = [m for m in archive.infolist() if not m.is_dir()]
    if len(members) > MAX_FILES:
        raise UploadError(f"Too many files in zip (max {MAX_FILES})")
    if sum(m.file_size for m in members) > max_bytes:
        raise UploadError(f"Unzipped size is larger than the limit of {max_bytes} bytes")

    for member in members:
        path = PurePosixPath(member.filename)
        if path.is_absolute() or ".." in path.parts:
            raise UploadError(f"Unsafe path in zip: {member.filename}")
        if stat.S_ISLNK(member.external_attr >> 16):
            raise UploadError(f"Symlinks are not allowed in zip: {member.filename}")
        if path.suffix.lower() not in ALLOWED_SUFFIXES or any(p.startswith(".") for p in path.parts):
            continue  # ignore README.md, .git/, etc.
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(member))

    # A zip of a folder usually contains one top-level directory: use its contents.
    entries = list(dest.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for item in inner.iterdir():
            shutil.move(str(item), dest / item.name)
        inner.rmdir()
