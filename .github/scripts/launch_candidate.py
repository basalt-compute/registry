#!/usr/bin/env python3
"""Launches an isolated candidate inference container on a hardware runner."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict

RESERVED_ENV_KEYS: frozenset[str] = frozenset(
    {
        "MESH_DEVICE",
        "TT_SUPPORTED_DEVICES",
        "WEIGHTS_URI",
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONHOME",
        "PORT",
    }
)
RESERVED_ENV_PREFIXES: tuple[str, ...] = (
    "BASALT_",
    "GITHUB_",
    "ACTIONS_",
    "DOCKER_",
    "OCI_",
    "AWS_",
    "GOOGLE_",
)


@dataclass(frozen=True)
class ContainerLaunchSpec:
    container_name: str
    host_port: int
    container_port: int
    command: list[str]


class CompatibilityMeta(TypedDict, total=False):
    supported_devices: list[str]
    env_vars: dict[str, str]


class VerificationPlan(TypedDict):
    weights_uri: str
    model_name: NotRequired[str]
    port: NotRequired[int]
    args: NotRequired[list[str]]
    entrypoint_mode: NotRequired[str]
    compatibility_metadata: NotRequired[CompatibilityMeta]


def allocate_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def sanitize_env_vars(
    raw_env: dict[str, str],
    default_env: dict[str, str],
    *,
    weights_uri: str,
    container_port: int,
    supported_devices: list[str],
    hf_token: str,
) -> dict[str, str]:
    filtered: dict[str, str] = {}
    for key, value in raw_env.items():
        upper = key.upper()
        if upper in RESERVED_ENV_KEYS or upper.startswith(RESERVED_ENV_PREFIXES):
            continue
        filtered[key] = str(value)

    filtered.update(default_env)
    filtered["WEIGHTS_URI"] = weights_uri
    filtered["PORT"] = str(container_port)
    if supported_devices:
        filtered["TT_SUPPORTED_DEVICES"] = ",".join(supported_devices)
    if hf_token:
        filtered["HF_TOKEN"] = hf_token
    return filtered


def build_docker_run_spec(
    *,
    submission_id: str,
    candidate_image: str,
    plan: VerificationPlan,
    target_count: int,
    device_flags: list[str],
    default_env: dict[str, str],
    hf_token: str = "",
    host_port: int | None = None,
) -> ContainerLaunchSpec:
    sub_uuid = str(uuid.UUID(submission_id))
    resolved_host_port = allocate_loopback_port() if host_port is None else host_port
    container_port = int(plan.get("port") or 8000)
    weights_uri = str(plan["weights_uri"])
    model_name = str(plan.get("model_name") or weights_uri.rsplit("/", 1)[-1])
    meta: CompatibilityMeta = plan.get("compatibility_metadata") or {}

    env_vars = sanitize_env_vars(
        dict(meta.get("env_vars") or {}),
        default_env,
        weights_uri=weights_uri,
        container_port=container_port,
        supported_devices=list(meta.get("supported_devices") or []),
        hf_token=hf_token,
    )

    raw_args = list(plan.get("args") or [])
    if not raw_args and plan.get("entrypoint_mode", "engine") == "engine":
        raw_args = ["--model", weights_uri]
    resolved_args = [
        arg.replace("{weights_uri}", weights_uri)
        .replace("{model_name}", model_name)
        .replace("{tensor_parallel_size}", str(target_count))
        .replace("{exposed_port}", str(container_port))
        for arg in raw_args
    ]

    sec_flags = ["--pids-limit=512"]
    if "--privileged" not in device_flags:
        sec_flags.extend(["--cap-drop=ALL", "--security-opt=no-new-privileges"])

    env_flags: list[str] = []
    for key, value in env_vars.items():
        env_flags.extend(["-e", f"{key}={value}"])

    container_name = f"basalt-ci-{sub_uuid}"
    command = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        container_name,
        "--ipc=host",
        *device_flags,
        *sec_flags,
        "-p",
        f"127.0.0.1:{resolved_host_port}:{container_port}",
        *env_flags,
        candidate_image,
        *resolved_args,
    ]
    return ContainerLaunchSpec(
        container_name=container_name,
        host_port=resolved_host_port,
        container_port=container_port,
        command=command,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission-id", required=True)
    parser.add_argument("--candidate-image", required=True)
    parser.add_argument("--plan-json", required=True)
    parser.add_argument("--target-count", required=True, type=int)
    parser.add_argument("--device-flags", default="")
    parser.add_argument("--default-env-json", default="{}")
    parser.add_argument("--github-env", type=Path)
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    spec = build_docker_run_spec(
        submission_id=args.submission_id,
        candidate_image=args.candidate_image,
        plan=json.loads(args.plan_json),
        target_count=args.target_count,
        device_flags=args.device_flags.split(),
        default_env=json.loads(args.default_env_json or "{}"),
        hf_token=os.environ.get("HF_TOKEN", ""),
    )
    subprocess.run(spec.command, check=True)
    if args.github_env:
        with args.github_env.open("a", encoding="utf-8") as fh:
            fh.write(f"BASALT_CI_HOST_PORT={spec.host_port}\n")
            fh.write(f"BASALT_CI_CONTAINER_NAME={spec.container_name}\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"launch_candidate error: {exc}", file=sys.stderr)
        sys.exit(1)
