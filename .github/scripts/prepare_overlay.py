#!/usr/bin/env python3
"""Extracts <target_path>/server/** from a git archive and renders the overlay Dockerfile."""

import argparse
import json
import re
import shlex
import sys
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any

OVERLAY_INSTALL_ROOT = "/opt/basalt/overlay"
MAX_EXTRACTED_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_FILES = 1000

_DIGEST_PINNED_IMAGE_RE = re.compile(r"^[^@\s]+@sha256:[0-9a-z]{4,64}$")
_BLOCKED_PIP_PREFIXES = ("-", "git+", "http://", "https://", "file://", "ssh://")
_DISALLOWED_SERVER_FILENAMES = frozenset({"dockerfile", ".env"})

_BACKEND_DEVICE_FLAGS: dict[str, list[str]] = {
    "tt_metal": ["--device=/dev/tenstorrent"],
    "rocm": ["--device=/dev/kfd", "--device=/dev/dri", "--group-add=video"],
    "neuron": ["--device=/dev/neuron0"],
    "tpu": ["--privileged"],
    "habana": ["--runtime=habana", "-e", "HABANA_VISIBLE_DEVICES=all"],
    "custom": ["--privileged"],
    "cpu": [],
}

_TT_DEVICE_TOPOLOGY_MAP: dict[str, str] = {
    "Wormhole-n150": "N150",
    "Wormhole-n300": "N300",
    "Grayskull-e150": "E150",
}


def extract_target_server(
    *,
    tar_path: Path,
    target_path: str,
    dest_dir: Path,
) -> tuple[bool, bool, bool]:
    normalized_target = PurePosixPath(target_path.strip("/"))
    if not normalized_target.parts or any(
        part in ("", ".", "..") for part in normalized_target.parts
    ):
        raise ValueError(f"Invalid target_path: {target_path!r}")

    expected_parts = normalized_target.parts + ("server",)
    server_dir = dest_dir / "server"
    server_dir.mkdir(parents=True, exist_ok=True)
    resolved_server = server_dir.resolve()
    extracted_count = 0
    total_bytes = 0

    with tarfile.open(tar_path, mode="r:gz") as archive:
        for member in archive.getmembers():
            parts = PurePosixPath(member.name).parts
            if len(parts) <= 1 + len(expected_parts):
                continue
            if parts[1 : 1 + len(expected_parts)] != expected_parts:
                continue

            rel_parts = parts[1 + len(expected_parts) :]
            if not rel_parts or any(p in ("", ".", "..", ".git") for p in rel_parts):
                raise ValueError(f"Invalid member path in tarball: {member.name!r}")
            if member.issym() or member.islnk():
                raise ValueError(f"Symlinks/hardlinks disallowed: {member.name!r}")
            if member.isdir():
                target_subdir = (server_dir / Path(*rel_parts)).resolve()
                if not target_subdir.is_relative_to(resolved_server):
                    raise ValueError(f"Path escape in tarball: {member.name!r}")
                target_subdir.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isreg():
                continue

            filename_lower = rel_parts[-1].lower()
            if (
                filename_lower in _DISALLOWED_SERVER_FILENAMES
                or filename_lower.startswith(".env.")
            ):
                raise ValueError(
                    f"Disallowed file inside overlay server/: {rel_parts[-1]!r}"
                )

            extracted_count += 1
            if extracted_count > MAX_EXTRACTED_FILES:
                raise ValueError("Overlay exceeds maximum allowed file count.")

            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            file_bytes = extracted.read(MAX_EXTRACTED_BYTES - total_bytes + 1)
            total_bytes += len(file_bytes)
            if total_bytes > MAX_EXTRACTED_BYTES:
                raise ValueError("Overlay exceeds maximum uncompressed size.")

            target_file = (server_dir / Path(*rel_parts)).resolve()
            if not target_file.is_relative_to(resolved_server):
                raise ValueError(f"Path escape in tarball: {member.name!r}")
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(file_bytes)

    has_server_files = any(p.is_file() for p in server_dir.rglob("*"))
    has_pyproject = (server_dir / "pyproject.toml").is_file()
    has_main = (server_dir / "main.py").is_file()
    return has_server_files, has_pyproject, has_main


def render_overlay_dockerfile(
    *,
    plan: dict[str, Any],
    bounty_slug: str,
    commit_sha: str,
    has_server_files: bool,
    has_pyproject: bool,
    has_main: bool,
) -> str:
    base_uri = str(plan["base_image_uri"])
    if not _DIGEST_PINNED_IMAGE_RE.match(base_uri):
        raise ValueError(f"Base image must be @sha256 digest-pinned: {base_uri}")
    build_mode = str(plan.get("build_mode", "python"))
    if build_mode != "python":
        raise ValueError(f"Unsupported overlay build_mode {build_mode!r}.")

    entrypoint_mode = str(plan.get("entrypoint_mode", "engine"))
    if entrypoint_mode == "custom_server" and not has_main:
        raise ValueError("entrypoint_mode=custom_server requires target/server/main.py")

    port = int(plan.get("port", 8000))
    base_digest = base_uri.split("@", 1)[1]
    raw_packages = [str(p).strip() for p in plan.get("pip_packages") or []]
    for pkg in raw_packages:
        if (
            not pkg
            or any(ch.isspace() for ch in pkg if ch != " ")
            or pkg.startswith(_BLOCKED_PIP_PREFIXES)
        ):
            raise ValueError(f"Disallowed pip package specification: {pkg!r}")
    pip_packages = list(dict.fromkeys(raw_packages))
    default_args = [str(a) for a in plan.get("args") or []]

    lines = [
        "# syntax=docker/dockerfile:1",
        f"FROM {base_uri}",
        "",
        "ENV PYTHONDONTWRITEBYTECODE=1 \\",
        "    PYTHONUNBUFFERED=1",
    ]
    if pip_packages:
        quoted = " ".join(shlex.quote(pkg) for pkg in pip_packages)
        lines.extend(
            [
                "",
                "RUN python3 -m pip freeze | grep -E '^[A-Za-z0-9._-]+==' > /tmp/basalt-constraints.txt || true \\",
                f" && python3 -m pip install --no-cache-dir -c /tmp/basalt-constraints.txt {quoted} \\",
                " && rm -f /tmp/basalt-constraints.txt",
            ]
        )

    if has_server_files:
        lines.extend(["", f"COPY server/ {OVERLAY_INSTALL_ROOT}/server/"])
        if has_pyproject:
            lines.append(
                f"RUN python3 -m pip install --no-cache-dir --no-deps "
                f"--no-build-isolation {OVERLAY_INSTALL_ROOT}/server"
            )
        lines.append(
            f'ENV PYTHONPATH="{OVERLAY_INSTALL_ROOT}${{PYTHONPATH:+:$PYTHONPATH}}"'
        )

    lines.extend(
        [
            "",
            f"EXPOSE {port}",
            f"LABEL org.basalt.bounty={json.dumps(bounty_slug)} \\",
            f"      org.basalt.commit={json.dumps(commit_sha)} \\",
            f"      org.basalt.base_digest={json.dumps(base_digest)} \\",
            f"      org.basalt.entrypoint_mode={json.dumps(entrypoint_mode)} \\",
            f"      org.basalt.build_mode={json.dumps(build_mode)}",
        ]
    )

    if entrypoint_mode == "custom_server":
        lines.extend(
            [
                "",
                f"WORKDIR {OVERLAY_INSTALL_ROOT}",
                'ENTRYPOINT ["python3", "-m", "server.main"]',
            ]
        )
        if default_args:
            lines.append(f"CMD {json.dumps(default_args)}")

    return "\n".join(lines) + "\n"


def build_matrix(plan: dict[str, Any]) -> dict[str, Any]:
    backend = str(plan.get("compute_backend") or "")
    device_flags = _BACKEND_DEVICE_FLAGS.get(backend)
    if device_flags is None:
        raise ValueError(f"Unsupported compute_backend for CI runners: {backend!r}")

    include: list[dict[str, Any]] = []
    for target in plan.get("targets") or []:
        accel = str(target["accelerator"])
        count = int(target.get("count", 1))
        default_env: dict[str, str] = {}
        if backend == "tt_metal":
            mesh_device = _TT_DEVICE_TOPOLOGY_MAP.get(accel)
            if mesh_device:
                default_env["MESH_DEVICE"] = mesh_device
        include.append(
            {
                "accelerator": accel,
                "count": count,
                "performance_json": json.dumps(target.get("performance") or {}),
                "runner_labels": ["self-hosted", backend, accel],
                "device_flags": " ".join(device_flags),
                "default_env_json": json.dumps(default_env),
            }
        )
    return {"include": include}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tarball", required=True, type=Path)
    parser.add_argument("--target-path", required=True)
    parser.add_argument("--bounty-slug", required=True)
    parser.add_argument("--commit-sha", required=True)
    parser.add_argument("--plan-json", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()

    plan = json.loads(args.plan_json)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    has_server, has_pyproject, has_main = extract_target_server(
        tar_path=args.tarball,
        target_path=args.target_path,
        dest_dir=args.out_dir,
    )
    dockerfile = render_overlay_dockerfile(
        plan=plan,
        bounty_slug=args.bounty_slug,
        commit_sha=args.commit_sha,
        has_server_files=has_server,
        has_pyproject=has_pyproject,
        has_main=has_main,
    )
    (args.out_dir / "Dockerfile").write_text(dockerfile, encoding="utf-8")

    arch = str(plan.get("cpu_architecture", "amd64")).lower()
    platform = "linux/arm64" if arch in ("arm64", "aarch64") else "linux/amd64"
    matrix = build_matrix(plan)

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"platform={platform}\n")
            fh.write(f"matrix={json.dumps(matrix)}\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"prepare_overlay error: {exc}", file=sys.stderr)
        sys.exit(1)
