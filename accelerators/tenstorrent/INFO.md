# Tenstorrent Architecture & Model Topology Guide

## Hardware & Interconnect Topology
Tenstorrent **Wormhole** and **Blackhole** silicon operate on a **spatial 2D mesh dataflow architecture** where compute and memory are distributed across Tensix cores connected via an on-chip Network-on-Chip (NOC).

* **Core Compute Microarchitecture:** Each Tensix core contains 5 dedicated Baby RISC-V microcontrollers (BRISC for master scheduling, NCRISC for NOC data movement, and TRISC0/1/2 for matrix and vector SIMD math engines).
* **Memory Subsystem:**
  * **L1 SRAM:** Dedicated high-bandwidth SRAM per Tensix core (1.5 MB per core on Wormhole — 108 MB on `n150`, 192 MB on `n300`). Compute operations stream directly across L1 buffers over the NOC without continuous DRAM access.
  * **Off-Chip DRAM:** GDDR6 memory across both generations — **288–576 GB/s** on single/dual-chip Wormhole (`n150` / `n300`) and **448–1,024 GB/s** on single/dual-chip Blackhole (`p100` / `p150` / `p300`).
* **Clustering Interconnect:** On-chip Ethernet links and external QSFP-DD ports route tensors directly between Tensix meshes across multiple cards (`T3K`, `P150X4`, `P300X2`, Galaxy) without host PCIe bottlenecks.

> **Note on Grayskull:** Tenstorrent Grayskull (`e150`) is retired from the Basalt hardware catalog and is not targeted for new model bounties.

---

## Architectural Class Support

| Model Family Archetype | Architectural Primitives | Support Status | Scaling Considerations |
| :--- | :--- | :--- | :--- |
| **Dense Autoregressive Decoders** | RoPE, RMSNorm, SwiGLU, QK-Norm, MHA, GQA | **Native / High Maturity** | Primary target for TT-NN and `tt-inference-server` vLLM builds. Supports Llama 3, Qwen 2.5/3, QwQ, and Mistral with chunked prefill. |
| **Vision-Language & Multimodal (VLMs)** | Vision patch encoders + autoregressive decoder (`Gemma4`, `Qwen3-VL`, `Qwen3.5`) | **Active Bring-Up** | Requires aligned multimodal patch merging and dynamic visual sequence handling across Wormhole and Blackhole. |
| **Text Embeddings & Encoders** | Bidirectional self-attention (`BERT`, `XLM-RoBERTa`) and causal embedding models (`Qwen3-Embedding`) | **Active Bring-Up** | High-value gap on Wormhole and Blackhole (`BAAI/bge-*`, `Qwen3-Embedding-*`); verified via `/v1/embeddings` vector parity and saturation telemetry. |
| **Sparse Mixture-of-Experts (MoE)** | Top-K gating dispatch, dynamic token routing, MXFP4/BFP8 sparse FFN experts (`gpt-oss-20b`) | **Emerging / Active Development** | Requires sub-device core slicing and low-latency NOC scatter/gather primitives. |
| **Audio & Diffusion (`tt-media`)** | Encoder-decoder (`Whisper`) and Diffusion Transformers (`FLUX`, `SDXL`, `Wan`) | **Supported (Upstream Media Stack)** | Tracked separately from OpenAI vLLM/TT-Metal serving overlays. |

---

## Parameter Footprint & Hardware Tiers

### Wormhole Generation
* **`Wormhole-n150` (`MESH_DEVICE=N150` — 12 GB GDDR6, 288 GB/s, 72 Tensix cores):**
  * Target footprint: Compact chat, VLM, and embedding models up to ~4B parameters (`Qwen3-0.6B/1.7B/4B`, `Llama-3.2-1B/3B`, `BGE-*`, `Qwen3-VL-4B`).
* **`Wormhole-n300` (`MESH_DEVICE=N300` — 24 GB GDDR6, 576 GB/s, 144 Tensix cores):**
  * Target footprint: 7B–8B models (`Qwen3-8B`, `Qwen2.5-7B`, `Mistral-7B`, `Qwen3-VL-8B`, `Qwen3-Embedding-8B`) with full KV-cache headroom.
* **`4× Wormhole-n300` / T3K / LoudBox / QuietBox (`MESH_DEVICE=T3K` — 96 GB GDDR6, 8 chips):**
  * Target footprint: 9B–32B+ dense, VLM, reasoning, and MoE models (`Qwen3-14B`, `Qwen3-32B`, `QwQ-32B`, `Gemma-4-31B`, `Qwen3.5-9B`, `gpt-oss-20b`).
* **Wormhole Galaxy (32 chips — 384 GB GDDR6):**
  * Target footprint: 70B+ architectures using Tensor Parallelism (TP) and Data Parallelism (DP) over native TT-Fabric CCL.

### Blackhole Generation
* **`Blackhole-p100` (`MESH_DEVICE=P100` — 28 GB GDDR6, 448 GB/s):**
  * Target footprint: Single-card 1B–9B chat, VLM, and embedding models plus quantized 20B MoE (`gpt-oss-20b`).
* **`Blackhole-p150` (`MESH_DEVICE=P150` — 32 GB GDDR6, 512 GB/s):**
  * Target footprint: Single-card 7B–9B models (`Llama-3.1-8B-Instruct`, `Qwen3-8B`, `Qwen3-VL-8B`, `Qwen3.5-9B`) and `gpt-oss-20b` with higher bandwidth and headroom.
* **`Blackhole-p300` (`MESH_DEVICE=P300` — 64 GB GDDR6, 1,024 GB/s):**
  * Target footprint: Dual-chip card comfortably serving 8B–20B models (`Qwen3-14B`, `gpt-oss-20b`, `Llama-3.1-8B-Instruct`) at high single-user and batched throughput.
* **Multi-Card Blackhole (`4× Blackhole-p150` / `MESH_DEVICE=P150X4` & `2× Blackhole-p300` / `MESH_DEVICE=P300X2` — 128 GB GDDR6; Blackhole Galaxy):**
  * Target footprint: 32B+ dense and reasoning models (`Qwen3-32B`, `QwQ-32B`) and multi-chip high-concurrency serving.

---

## Base Runtime & Precision Regimes
* **Managed Base Image:** Overlays layer on Basalt's digest-pinned `ghcr.io/tenstorrent/tt-inference-server/vllm-tt-metal-src-release-ubuntu-22.04-amd64` base image (`0.25.0`, audited against `tt-inference-server@0.26.1` model specs).
* **BFLOAT16:** Full numerical accuracy for weights and activations.
* **BFP8 / FP8 (E4M3, E5M2):** Hardware-native acceleration for dense matrix multiplications on both Wormhole and Blackhole.
* **MXFP4 / Low-Bit Quantization:** Supported for MoE and memory-constrained bring-ups (e.g. `openai/gpt-oss-20b`).

---

## Active Bring-Up Priorities & Bounty Scope
Basalt's Tenstorrent bounties are audited against `tenstorrent/tt-inference-server@0.26.1` to focus strictly on **real model/silicon gaps** (skipping topologies already shipped as `COMPLETE` upstream):
* **Blackhole Bring-Up Coverage:** Expanding single- and multi-card `p100`/`p150`/`p300` support across Llama 3.1/3.2, Qwen 2.5/3/3.5, QwQ-32B, Mistral 7B, and `gpt-oss-20b`.
* **Embeddings & Multimodal Gaps:** First-class OpenAI `/v1/embeddings` support (`BGE-*`, `Qwen3-Embedding-*`) and VLM bring-ups (`Qwen3-VL`, `Qwen3.5`, `Gemma-4-31B` on Wormhole T3K).
* **PagedAttention, Operator Fusion & Saturation:** Minimizing L1 SRAM spillover, fusing RoPE/QKV/QK-Norm/SwiGLU/MoE paths, and validating both single-stream TPOT/TTFT and concurrent saturation p95 telemetry (`saturation_concurrency: 8`).
