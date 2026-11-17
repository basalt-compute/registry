# Basalt Model Registry

The open-source model bring-up and optimization registry for running open-weights AI models on **non-CUDA** and alternative silicon architectures.

---

## Overview

Modern open-weights models already run out of the box on standard NVIDIA CUDA stacks (`vllm` / `sglang`), but often lack first-class serving support, optimized operator paths, or validated runtime configurations on non-CUDA accelerators.

The Basalt Model Registry organizes model-specific bring-up packages, runtime configurations, and thin inference image overlays (`<model>/<hardware>`) so verified non-CUDA models can be built, scanned, benchmarked on real silicon via CI, and deployed reproducibly on Basalt.

---

## Hardware Backends

Each accelerator backend documents its architecture specifications, memory constraints, and deployment topology:

* [**Tenstorrent**](accelerators/tenstorrent/INFO.md) — TT-Metal / TT-NN and vLLM bring-up targets for Wormhole and Blackhole silicon.
* [**AMD Instinct**](accelerators/amd/INFO.md) — ROCm / vLLM / SGLang targets for CDNA architectures (`MI300X` / `MI325X`).
* [**Apple Silicon**](accelerators/mlx/INFO.md) — MLX and Metal unified-memory inference targets.
* [**Groq**](accelerators/groq/INFO.md) — Deterministic graph compilation profiles and multi-chip placement recipes.
* [**NVIDIA (Reference Baseline Only)**](accelerators/nvidia/INFO.md) — Reference CUDA baselines (`H100` / `B200`) used strictly for numerical parity and efficiency comparison (CUDA bring-ups are not bounty targets).

---

## Model Bounties & CI Verification

1. **Targeted Bounties:** Open bounties are tracked as GitHub Issues paired with each model's `models/<org>/<model>/bounty.yaml` specification (see [`bounty.example.yaml`](bounty.example.yaml)) defining non-CUDA target hardware, chip counts, numerical parity tolerances, and latency/throughput gates.
2. **Managed Overlay Wrapping:** Contributors submit target-specific configurations and thin serving/patch code under `models/<org>/<model>/targets/<target>/`. Basalt's trusted CI pipeline wraps the submission onto a digest-pinned base inference image rather than accepting arbitrary Dockerfiles.
3. **Trusted GitHub Actions Verification & Royalties:** Maintainer-triggered `/verify` runs [`.github/workflows/verify-bounty.yml`](.github/workflows/verify-bounty.yml) strictly from `main` at a speculative merge commit, scans overlays with Trivy, executes sanity/parity/throughput checks on isolated non-CUDA hardware runners, reports HMAC-signed results back to Basalt, merges the PR onto `main`, and publishes an immutable `@sha256` digest attributed to the contributor's Basalt Developer account.

---

## Security

See [SECURITY.md](SECURITY.md) for the repository threat model, fork-PR workflow isolation, container runtime hardening, and responsible disclosure guidelines.

---

## Repository Structure

```text
registry/
├── .github/
│   ├── CODEOWNERS                     # Maintainer protection for CI workflows and bounty specs
│   ├── scripts/                       # Overlay extraction, hardware probe, and HMAC callback scripts
│   └── workflows/
│       └── verify-bounty.yml          # Trusted main-branch CI build, Trivy scan & hardware verify
├── accelerators/                      # Hardware architecture and topology reference docs
│   ├── tenstorrent/INFO.md
│   ├── amd/INFO.md
│   ├── mlx/INFO.md
│   ├── groq/INFO.md
│   └── nvidia/INFO.md
├── models/                            # Model bounty specs and hardware target overlays
│   └── <org>/<model-slug>/
│       ├── bounty.yaml                # Model metadata, bounty targets, and gates (maintainer-owned)
│       └── targets/
│           └── <vendor>-<accelerator>-<engine>/
│               ├── spec.yaml          # Overlay build/runtime manifest (see spec.example.yaml)
│               ├── server/            # Thin serving wrapper, plugin (`pyproject.toml`), or patches
│               └── tests/             # Target-specific smoke checks
├── bounty.example.yaml                # Reference template for `models/<org>/<model>/bounty.yaml`
├── spec.example.yaml                  # Reference template for `targets/<target>/spec.yaml`
├── CONTRIBUTING.md                    # Submission rules, linking GitHub, and verification workflow
├── SECURITY.md                        # CI isolation, container hardening, and disclosure policy
└── README.md
```

---

## Getting Started

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [`bounty.example.yaml`](bounty.example.yaml) before opening a submission PR.
