# Basalt Model Registry

The open-source model bring-up and optimization registry for running open-weights AI models on alternative and open silicon architectures.

---

## Overview

Modern open-weights models often lack first-class serving support, optimized operator paths, or validated runtime configurations on non-CUDA accelerators.

The Basalt Model Registry organizes model-specific bring-up packages, runtime configurations, and thin inference image overlays (`<model>/<hardware>`) so verified models can be built, benchmarked on real hardware, and deployed reproducibly on Basalt.

---

## Hardware Backends

Each accelerator backend documents its architecture specifications, memory constraints, and deployment topology:

* [**Tenstorrent**](accelerators/tenstorrent/INFO.md) — TT-Metal / TT-NN and vLLM bring-up targets for Wormhole and Blackhole silicon.
* [**AMD Instinct**](accelerators/amd/INFO.md) — ROCm / vLLM / SGLang targets for CDNA architectures (MI300X / MI325X).
* [**Apple Silicon**](accelerators/mlx/INFO.md) — MLX and Metal unified-memory inference targets.
* [**Groq**](accelerators/groq/INFO.md) — Deterministic graph compilation profiles and multi-chip placement recipes.
* [**NVIDIA**](accelerators/nvidia/INFO.md) — Reference CUDA baselines used for numerical parity and latency/throughput comparison.

---

## Model Bounties & Verification

Basalt partners with systems and ML engineers to expand verified model coverage across supported hardware:

1. **Targeted Bounties:** Open bounties are tracked as GitHub Issues paired with each model's `models/<org>/<model>/bounty.yaml` specification (see [`bounty.example.yaml`](bounty.example.yaml)) defining target hardware, chip counts, numerical parity tolerances, and latency/throughput gates.
2. **Managed Overlay Wrapping:** Contributors submit target-specific configurations and thin serving/patch code under `models/<org>/<model>/targets/<target>/`. Basalt's verification pipeline wraps the submission onto a pinned base inference image rather than accepting arbitrary Dockerfiles.
3. **Hardware Verification & Royalties:** Maintainer-triggered verification runs build the candidate image, execute parity and performance benchmarks against HuggingFace weights on target `HardwareMatrix` silicon, land a signed merge on `main`, and publish an immutable image digest attributed to the contributor's Basalt Developer account.

---

## Repository Structure

```text
registry/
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
└── README.md
```

---

## Getting Started

See [CONTRIBUTING.md](CONTRIBUTING.md) and [`bounty.example.yaml`](bounty.example.yaml) before opening a submission PR.
