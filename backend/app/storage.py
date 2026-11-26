import asyncio
import re
import shutil
import stat
import tarfile
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import aiofiles
from fastapi import UploadFile

from app.config import get_settings
from app.file_executor import file_executor
from app.models import AppSettings


class StorageError(ValueError):
    pass


class UploadTooLarge(StorageError):
    pass


@dataclass(frozen=True)
class ExtractedReport:
    size_bytes: int
    archive_size_bytes: int
    file_count: int


PRUNE_DIRECTORY_NAMES = {"__MACOSX", ".git", ".svn", "node_modules"}
PRUNE_FILE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
PROJECT_SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
ORPHAN_MIN_AGE_SECONDS = 3600
_active_temporary_paths: set[Path] = set()


def _remove_directory(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


async def save_upload(upload: UploadFile, destination: Path, max_size: int) -> int:
    size = 0
    try:
        async with aiofiles.open(destination, "wb") as output:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > max_size:
                    raise UploadTooLarge("Compressed archive exceeds the size limit")
                await output.write(chunk)
    except Exception:
        await asyncio.to_thread(destination.unlink, missing_ok=True)
        raise
    finally:
        await upload.close()
    if size == 0:
        await asyncio.to_thread(destination.unlink, missing_ok=True)
        raise StorageError("Archive is empty")
    return size


def _validate_member_path(name: str) -> None:
    if "\x00" in name:
        raise StorageError("Archive contains an invalid path")
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if normalized in ("", "."):
        return
    if path.is_absolute() or ".." in path.parts:
        raise StorageError(f"Unsafe path in archive: {name}")


def _check_limits(size: int, count: int, max_size: int, max_count: int) -> None:
    if count > max_count:
        raise StorageError(f"Archive contains more than {max_count} files")
    if size > max_size:
        raise StorageError("Extracted report exceeds the size limit")


def _select_report_root(staging: Path) -> None:
    if not (staging / "index.html").is_file():
        indexes = list(staging.rglob("index.html"))
        named = [
            path.parent
            for path in indexes
            if path.parent.name.lower() in {"allure-report", "allure_report"}
        ]
        if named:
            report_root = min(named, key=lambda path: len(path.parts))
        elif len(indexes) == 1:
            report_root = indexes[0].parent
        else:
            raise StorageError(
                "Could not find an unambiguous Allure report with index.html in the archive"
            )

        selected = staging.with_name(f"{staging.name}-selected")
        report_root.replace(selected)
        shutil.rmtree(staging)
        selected.replace(staging)


def _remove_unused_files(staging: Path) -> None:
    raw_results = staging / "allure-results"
    if raw_results.is_dir():
        shutil.rmtree(raw_results)

    for path in sorted(staging.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if not path.exists():
            continue
        if path.is_dir() and path.name in PRUNE_DIRECTORY_NAMES:
            shutil.rmtree(path)
        elif path.is_file() and (path.name in PRUNE_FILE_NAMES or path.name.startswith("._")):
            path.unlink()


def _extract(archive: Path, staging: Path, max_size: int, max_count: int) -> ExtractedReport:
    staging.mkdir(parents=True, exist_ok=False)

    if tarfile.is_tarfile(archive):
        with tarfile.open(archive, mode="r:*") as bundle:
            total_size = 0
            file_count = 0
            for member in bundle:
                _validate_member_path(member.name)
                if not (member.isreg() or member.isdir()):
                    raise StorageError("Links and special files are not allowed in archives")
                if member.isreg():
                    file_count += 1
                    total_size += member.size
                    _check_limits(total_size, file_count, max_size, max_count)
                bundle.extract(member, staging, filter="data")
    elif zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            total_size = 0
            file_count = 0
            for member in bundle.infolist():
                _validate_member_path(member.filename)
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise StorageError("Links are not allowed in archives")
                if not member.is_dir():
                    file_count += 1
                    total_size += member.file_size
                    _check_limits(total_size, file_count, max_size, max_count)
                bundle.extract(member, staging)
    else:
        raise StorageError("Expected a tar.gz, tar, or zip archive")

    _select_report_root(staging)
    _remove_unused_files(staging)
    files = [path for path in staging.rglob("*") if path.is_file()]
    stored_size = sum(path.stat().st_size for path in files)
    file_count = len(files)
    return ExtractedReport(
        size_bytes=stored_size,
        archive_size_bytes=archive.stat().st_size,
        file_count=file_count,
    )


async def store_report(
    upload: UploadFile,
    project_slug: str,
    report_id: str,
    app_settings: AppSettings,
) -> ExtractedReport:
    settings = get_settings()
    temporary_id = str(uuid.uuid4())
    archive = settings.temp_dir / f"upload-{temporary_id}"
    staging = settings.temp_dir / f"extract-{temporary_id}"
    destination = report_path(project_slug, report_id)

    selected = staging.with_name(f"{staging.name}-selected")
    _active_temporary_paths.update((archive, staging, selected))
    try:
        await asyncio.to_thread(settings.temp_dir.mkdir, parents=True, exist_ok=True)
        await save_upload(upload, archive, app_settings.max_upload_size)
        result = await file_executor.run(
            _extract,
            archive,
            staging,
            app_settings.max_extracted_size,
            app_settings.max_files_per_report,
        )

        def move_report() -> None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise StorageError("A report with this ID already exists")
            staging.replace(destination)

        await asyncio.to_thread(move_report)
        return result
    except (
        tarfile.TarError,
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
    ) as error:
        raise StorageError(f"Failed to extract archive: {error}") from error
    finally:
        try:
            await asyncio.to_thread(archive.unlink, missing_ok=True)
        finally:
            try:
                await asyncio.to_thread(shutil.rmtree, staging, True)
            finally:
                _active_temporary_paths.difference_update((archive, staging, selected))


def report_path(project_slug: str, report_id: str) -> Path:
    return get_settings().storage_dir / project_slug / report_id


def report_archive_path(project_slug: str, report_id: str) -> Path:
    return get_settings().storage_dir / project_slug / f"{report_id}.tar.gz"


def _create_archive(source: Path, destination: Path, temporary: Path) -> int:
    with tarfile.open(temporary, "w:gz", compresslevel=6) as bundle:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                bundle.add(
                    path,
                    arcname=path.relative_to(source),
                    recursive=False,
                )
    temporary.replace(destination)
    return destination.stat().st_size


async def create_report_archive(project_slug: str, report_id: str) -> int:
    settings = get_settings()
    temporary = settings.temp_dir / f"archive-{uuid.uuid4().hex}.tar.gz"
    _active_temporary_paths.add(temporary)
    try:
        await asyncio.to_thread(settings.temp_dir.mkdir, parents=True, exist_ok=True)
        return await file_executor.run(
            _create_archive,
            report_path(project_slug, report_id),
            report_archive_path(project_slug, report_id),
            temporary,
        )
    finally:
        try:
            await asyncio.to_thread(temporary.unlink, missing_ok=True)
        finally:
            _active_temporary_paths.discard(temporary)



def _restore_archive(archive: Path, staging: Path, destination: Path) -> int:
    staging.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle:
            _validate_member_path(member.name)
            if not (member.isreg() or member.isdir()):
                raise StorageError("Report archive contains unsupported files")
            bundle.extract(member, staging, filter="data")
    if not (staging / "index.html").is_file():
        raise StorageError("Report archive is corrupted: index.html not found")
    if destination.exists():
        shutil.rmtree(destination)
    staging.replace(destination)
    return sum(path.stat().st_size for path in destination.rglob("*") if path.is_file())


async def restore_report_files(project_slug: str, report_id: str) -> int:
    settings = get_settings()
    staging = settings.temp_dir / f"restore-{uuid.uuid4().hex}"
    _active_temporary_paths.add(staging)
    try:
        await asyncio.to_thread(settings.temp_dir.mkdir, parents=True, exist_ok=True)
        return await file_executor.run(
            _restore_archive,
            report_archive_path(project_slug, report_id),
            staging,
            report_path(project_slug, report_id),
        )
    finally:
        try:
            await asyncio.to_thread(shutil.rmtree, staging, True)
        finally:
            _active_temporary_paths.discard(staging)


async def remove_report_directory(project_slug: str, report_id: str) -> None:
    await file_executor.run(
        _remove_directory,
        report_path(project_slug, report_id),
    )


async def remove_report_archive(project_slug: str, report_id: str) -> None:
    await asyncio.to_thread(
        report_archive_path(project_slug, report_id).unlink,
        missing_ok=True,
    )


async def remove_report(project_slug: str, report_id: str) -> None:
    await remove_report_directory(project_slug, report_id)
    await remove_report_archive(project_slug, report_id)


async def remove_project(project_slug: str) -> None:
    await file_executor.run(
        _remove_directory,
        get_settings().storage_dir / project_slug,
    )


def _is_old(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime <= cutoff
    except FileNotFoundError:
        return False


def _report_id_from_path(path: Path, archive: bool = False) -> str | None:
    name = path.name.removesuffix(".tar.gz") if archive else path.name
    try:
        parsed = uuid.UUID(name)
    except ValueError:
        return None
    return name if str(parsed) == name else None


def _cleanup_storage_files(
    storage_dir: Path,
    expected_reports: dict[str, set[str]],
    active_temporary_paths: set[Path],
    temp_max_age_seconds: int,
) -> tuple[int, int]:
    now = time.time()
    temporary_removed = 0
    orphans_removed = 0
    temp_dir = storage_dir / ".tmp"

    if temp_dir.is_dir():
        for path in temp_dir.iterdir():
            if path in active_temporary_paths or not _is_old(path, now - temp_max_age_seconds):
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
            temporary_removed += 1

    if not storage_dir.is_dir():
        return temporary_removed, orphans_removed

    for project_path in storage_dir.iterdir():
        if (
            project_path == temp_dir
            or not project_path.is_dir()
            or not PROJECT_SLUG_PATTERN.fullmatch(project_path.name)
        ):
            continue
        expected_ids = expected_reports.get(project_path.name)
        if expected_ids is None:
            if _is_old(project_path, now - ORPHAN_MIN_AGE_SECONDS):
                _remove_directory(project_path)
                orphans_removed += 1
            continue
        for path in project_path.iterdir():
            if path.is_dir():
                report_id = _report_id_from_path(path)
            elif path.is_file() and path.name.endswith(".tar.gz"):
                report_id = _report_id_from_path(path, archive=True)
            else:
                continue
            if (
                report_id is not None
                and report_id not in expected_ids
                and _is_old(path, now - ORPHAN_MIN_AGE_SECONDS)
            ):
                if path.is_dir():
                    _remove_directory(path)
                else:
                    path.unlink(missing_ok=True)
                orphans_removed += 1

    return temporary_removed, orphans_removed


async def cleanup_storage(expected_reports: dict[str, set[str]]) -> tuple[int, int]:
    settings = get_settings()
    return await file_executor.run(
        _cleanup_storage_files,
        settings.storage_dir,
        expected_reports,
        _active_temporary_paths.copy(),
        settings.temp_max_age_seconds,
    )
