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

Browse live open bounties at **[basaltcompute.com/bounties](https://www.basaltcompute.com/bounties)** or directly under [`models/`](models/).

1. **Targeted Bounties:** Open bounties are defined in each model's `models/<org>/<model>/bounty.yaml` specification (see [`bounty.example.yaml`](bounty.example.yaml)) specifying non-CUDA target hardware, chip counts, numerical parity tolerances, and single-stream + saturation benchmark configs. Royalty bounties earn the platform-wide flat **1% royalty** on gross compute spend for deployments running the verified image (fixed-fee `payout` bounties specify `reward_usd`).
2. **Managed Overlay Wrapping:** Contributors submit target-specific configurations and thin serving/patch code under `models/<org>/<model>/targets/<target>/`. Basalt's trusted CI pipeline wraps the submission onto a digest-pinned base inference image rather than accepting arbitrary Dockerfiles.
3. **Trusted GitHub Actions Verification & Royalties:** Maintainer-triggered `/verify` (verified against live repository write/maintain/admin permissions) runs [`.github/workflows/verify-bounty.yml`](.github/workflows/verify-bounty.yml) strictly from `main` at a speculative merge commit, scans overlays with Trivy, executes sanity, numerical parity, TPOT/TTFT/throughput, and concurrent saturation (`saturation_concurrency`) checks on isolated non-CUDA hardware runners, reports HMAC-signed results back to Basalt, merges the PR onto `main`, and publishes an immutable `@sha256` digest attributed to the contributor's Basalt Developer account. Unbenchmarked targets run in telemetry-only mode on first hardware verification.

---

## Active Tenstorrent Bounty Catalog

Current open bounties (**26 models / 49 bounties** — **24 Wormhole** and **25 Blackhole**) are audited against `tenstorrent/tt-inference-server@0.26.1` to target real model/silicon gaps (omitting topologies already shipped as `COMPLETE` upstream):

| Category | Count | Models | Target Silicon |
| :--- | :---: | :--- | :--- |
| **Chat & Reasoning** | 14 | `Llama-3.1-8B-Instruct`, `Llama-3.2-1B/3B-Instruct`, `Mistral-7B-Instruct-v0.2/v0.3`, `Qwen2.5-7B-Instruct`, `Qwen3-0.6B/1.7B/4B/8B/14B/32B`, `QwQ-32B`, `gpt-oss-20b` (MoE) | Wormhole (`n150`, `n300`, `4× n300` / T3K) & Blackhole (`p100`, `p150`, `p300`, `4× p150`, `2× p300`) |
| **Multimodal / VLM** | 5 | `gemma-4-31B-it`, `Qwen3-VL-4B/8B-Instruct`, `Qwen3.5-4B/9B` | Wormhole (`n150`, `n300`, `4× n300` / T3K) & Blackhole (`p100`, `p150`) |
| **Embeddings** | 7 | `BAAI/bge-small/base/large-en-v1.5`, `BAAI/bge-m3`, `Qwen3-Embedding-0.6B/4B/8B` | Wormhole (`n150`, `n300`) & Blackhole (`p100`, `p150`) |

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
