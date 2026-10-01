"""Deterministic, value-free Team Query Library bundle format."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import PurePosixPath
from typing import Any


class BundleError(ValueError):
    pass


_FILES = {
    "query.sql",
    "visual-query.json",
    "parameters.json",
    "manifest.json",
    "README.txt",
}
_MAX_BUNDLE_BYTES = 20 * 1024 * 1024
_MAX_SQL_BYTES = 2_000_000
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def _json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def export_bundle(
    artifact: dict[str, Any], revision: dict[str, Any]
) -> bytes:
    sql = str(revision["sql"]).encode("utf-8")
    if not sql or len(sql) > _MAX_SQL_BYTES:
        raise BundleError("Bundle SQL must be between 1 byte and 2 MB.")
    contents = {
        "query.sql": sql,
        "visual-query.json": _json({}),
        "parameters.json": _json(
            revision.get("parameter_definitions", [])
        ),
        "README.txt": (
            "Visual SQL Builder Team Query Library bundle.\n"
            "Contains query structure and parameter definitions only.\n"
            "It never contains parameter values, results, credentials, "
            "history, or local UI state.\n"
        ).encode("utf-8"),
    }
    manifest = {
        "format": "visual-sql-builder-team-query",
        "version": 1,
        "artifact": {
            "id": artifact["id"],
            "revision": revision["revision"],
            "name": artifact["name"],
            "description": artifact.get("description", ""),
            "tags": artifact.get("tags", []),
            "consistency_mode": revision["consistency_mode"],
            "source_hash": revision["source_hash"],
        },
        "files": {
            name: {"sha256": _digest(value), "bytes": len(value)}
            for name, value in sorted(contents.items())
        },
    }
    contents["manifest.json"] = _json(manifest)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(contents):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o600 << 16
            info.create_system = 3
            archive.writestr(info, contents[name])
    result = output.getvalue()
    if len(result) > _MAX_BUNDLE_BYTES:
        raise BundleError("The generated bundle exceeds 20 MB.")
    return result


def import_bundle(value: bytes) -> dict[str, Any]:
    if not value or len(value) > _MAX_BUNDLE_BYTES:
        raise BundleError("Bundle size must be between 1 byte and 20 MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(value), "r") as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            if names != _FILES or len(infos) != len(_FILES):
                raise BundleError(
                    "The bundle contains missing, duplicate, or unsupported files."
                )
            for info in infos:
                path = PurePosixPath(info.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or len(path.parts) != 1
                    or info.is_dir()
                    or info.file_size > _MAX_BUNDLE_BYTES
                ):
                    raise BundleError("The bundle contains an unsafe path.")
            if sum(info.file_size for info in infos) > _MAX_BUNDLE_BYTES:
                raise BundleError(
                    "The uncompressed bundle exceeds the 20 MB limit."
                )
            contents = {
                name: archive.read(name)
                for name in _FILES
            }
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise BundleError("The bundle is not a valid ZIP archive.") from exc
    try:
        manifest = json.loads(contents["manifest.json"])
        parameters = json.loads(contents["parameters.json"])
        visual = json.loads(contents["visual-query.json"])
        sql = contents["query.sql"].decode("utf-8")
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
        raise BundleError("The bundle contains invalid UTF-8 or JSON.") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != "visual-sql-builder-team-query"
        or manifest.get("version") != 1
        or not isinstance(manifest.get("artifact"), dict)
        or not isinstance(manifest.get("files"), dict)
        or not isinstance(parameters, list)
        or not isinstance(visual, dict)
    ):
        raise BundleError("The bundle manifest contract is invalid.")
    if not sql or len(contents["query.sql"]) > _MAX_SQL_BYTES:
        raise BundleError("Bundle SQL must be between 1 byte and 2 MB.")
    for name in _FILES - {"manifest.json"}:
        expected = manifest["files"].get(name)
        if (
            not isinstance(expected, dict)
            or expected.get("sha256") != _digest(contents[name])
            or expected.get("bytes") != len(contents[name])
        ):
            raise BundleError(f"Bundle checksum failed for {name}.")
    artifact = manifest["artifact"]
    if (
        not isinstance(artifact.get("id"), str)
        or not artifact["id"]
        or len(artifact["id"]) > 128
        or not isinstance(artifact.get("revision"), int)
        or artifact["revision"] < 1
        or not isinstance(artifact.get("name"), str)
        or len(artifact["name"]) > 160
        or not isinstance(artifact.get("description", ""), str)
        or not isinstance(artifact.get("tags", []), list)
    ):
        raise BundleError("The bundle artifact identity is invalid.")
    source_hash = _digest(contents["query.sql"])
    if artifact.get("source_hash") != source_hash:
        raise BundleError("The SQL source hash does not match the manifest.")
    mode = artifact.get("consistency_mode")
    if mode not in {"exact", "client_nolock"}:
        raise BundleError("The bundle consistency mode is invalid.")
    return {
        "name": artifact.get("name"),
        "description": artifact.get("description", ""),
        "tags": artifact.get("tags", []),
        "source_artifact_id": artifact.get("id"),
        "source_revision": artifact.get("revision"),
        "source_hash": source_hash,
        "sql": sql,
        "consistency_mode": mode,
        "parameter_definitions": parameters,
    }
