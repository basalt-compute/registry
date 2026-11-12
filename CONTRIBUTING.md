# Contributing to the Basalt Model Registry

Thank you for contributing model bring-ups and optimizations to Basalt.

---

## Prerequisites

1. **Link your GitHub account to Basalt:** Before submitting a PR for verification, link your GitHub account to your Basalt Developer profile so published images and ongoing usage royalties (`author` attribution) resolve to you.
2. **Pick an open bounty:** Browse open GitHub Issues and inspect the linked `models/<org>/<model>/bounty.yaml` file (see [`bounty.example.yaml`](bounty.example.yaml)) for target accelerators, chip counts, base engine expectations, numerical parity rules, and performance thresholds.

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

- **Only modify your target folder:** PRs must stay scoped to `models/<org>/<model-slug>/targets/<target>/`.
- **Do not edit `bounty.yaml`:** Target hardware, chip counts, and benchmark thresholds are synced strictly from `main` to preserve verification integrity.
- **No standalone Dockerfiles:** Basalt wraps `spec.yaml` and `server/` into a managed template `Dockerfile` layered on top of a pinned base inference image.

---

## Verification & Merge Flow

1. **Open a PR** targeting `main` with your changes under `models/<org>/<model-slug>/targets/<target>/`.
2. **Maintainer review:** A Basalt engineer reviews the wrapper code and triggers sandboxed verification at the reviewed commit SHA.
3. **Automated verification:** Basalt builds the candidate overlay image, pulls the target model weights, and runs security scans, parity checks, and target performance benchmarks on `HardwareMatrix` hardware.
4. **Merge & publish:** Passing PRs are merged onto `main` with a signed commit, the immutable image digest is published to Basalt's registry, and the bounty is attributed to your Developer account.
