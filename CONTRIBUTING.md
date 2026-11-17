# Contributing to the Basalt Model Registry

Thank you for contributing non-CUDA model bring-ups and optimizations to Basalt.

---

## Prerequisites

1. **Link your GitHub account to Basalt:** Before submitting a PR for verification, link your GitHub account to your Basalt Developer profile so published images and ongoing usage royalties (`author` attribution) resolve to you.
2. **Pick an open bounty:** Browse open GitHub Issues and inspect the linked `models/<org>/<model>/bounty.yaml` file (see [`bounty.example.yaml`](bounty.example.yaml)) for target non-CUDA accelerators, chip counts, base engine expectations, numerical parity rules, and performance thresholds.

---

## Directory Rules

Each model follows a `<model>/<hardware>` layout:

```text
models/<org>/<model-slug>/
├── bounty.yaml                                # Maintainer-owned model spec & bounty gates
└── targets/<vendor>-<accelerator>-<engine>/   # Your submission lives here
    ├── spec.yaml                              # Overlay manifest (see spec.example.yaml)
    ├── server/                                # Serving code, vLLM plugin (`pyproject.toml`), or patches
    └── tests/                                 # Optional target-specific smoke tests
```

- **Only modify your target folder:** PRs must target `main` and stay strictly scoped to `models/<org>/<model-slug>/targets/<target>/`. Any changes outside that path are rejected automatically.
- **Do not edit `bounty.yaml` or `.github/`:** Hardware targets, chip counts, benchmark thresholds, and CI workflows are maintainer-owned on `main`.
- **No standalone Dockerfiles:** Basalt wraps `spec.yaml` and `server/` into a managed template `Dockerfile` layered on top of a digest-pinned base inference image.

---

## Security & Packaging Guardrails

To keep CI builders and hardware runners safe (see [SECURITY.md](SECURITY.md) for the full threat model):

- **Archive & file rules inside `server/`:** Symlinks, hardlinks, `..` traversal, `.git/`, `.env*`, and `Dockerfile` files are rejected; overlay extraction is capped at **64 MiB** and **1,000 files**.
- **Dependencies (`spec.yaml` `pip_packages`):** Only pinned PyPI package specifiers are permitted (`Git+`, `http(s)://`, `file://`, `ssh://`, and pip CLI flags `-*` are rejected).
- **Environment variables & args:**
  - `args` must be discrete tokens without newlines.
  - Reserved control-plane variables (`MESH_DEVICE`, `TT_SUPPORTED_DEVICES`, `WEIGHTS_URI`, `HF_TOKEN`, `HUGGING_FACE_HUB_TOKEN`, `LD_PRELOAD`, `LD_LIBRARY_PATH`, `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONHOME`, `PORT`, plus `BASALT_*`, `GITHUB_*`, `ACTIONS_*`, `DOCKER_*`, `OCI_*`) cannot be overridden in `spec.yaml`.

---

## Verification & Merge Flow

1. **Open a PR** targeting `main` with your changes under `models/<org>/<model-slug>/targets/<target>/`.
2. **Maintainer review & `/verify`:** A Basalt maintainer reviews your code diff and posts `/verify`, which triggers SHA-pinned GitHub Actions CI ([`.github/workflows/verify-bounty.yml`](.github/workflows/verify-bounty.yml)) on `main` using a speculative merge commit (`main + authorized_sha`). Pushing new commits cancels any active run until re-reviewed.
3. **Build, security scan & hardware run:** CI builds the managed overlay, scans the build context and libraries with Trivy, runs the candidate container on isolated target non-CUDA hardware runners (`verify-hardware`), and verifies OpenAI API readiness, numerical parity, and throughput/TTFT gates.
4. **Signed callback, merge & publish:** Passing runs post an HMAC-signed callback back to Basalt, merge the PR onto `main` at the verified SHA, promote the immutable `@sha256` image tag, and attribute the bounty to your Developer account.
