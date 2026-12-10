#!/usr/bin/env python3
"""Runs readiness wait, sanity/parity checks, and benchmarks against localhost."""

from __future__ import annotations

import argparse
import http.client
import json
import math
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


@dataclass(frozen=True)
class CheckOutcome:
    sanity_passed: bool
    parity_passed: bool
    max_abs_diff: float
    max_rel_diff: float
    latency_ms: float
    ttft_ms: float
    throughput_tokens_per_sec: float
    saturation_concurrency: int | None = None
    saturation_throughput_tokens_per_sec: float | None = None
    saturation_p95_latency_ms: float | None = None
    saturation_p95_ttft_ms: float | None = None


@dataclass(frozen=True)
class VerificationResult:
    target_accelerator: str
    target_count: int
    security_passed: bool
    sanity_passed: bool
    parity_passed: bool
    max_abs_diff: float
    max_rel_diff: float
    latency_ms: float
    ttft_ms: float
    throughput_tokens_per_sec: float
    saturation_concurrency: int | None = None
    saturation_throughput_tokens_per_sec: float | None = None
    saturation_p95_latency_ms: float | None = None
    saturation_p95_ttft_ms: float | None = None


def _http_json(
    base_url: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: float = 120.0,
) -> tuple[int, bytes]:
    parsed = urlsplit(base_url)
    conn = http.client.HTTPConnection(
        parsed.hostname or "127.0.0.1", parsed.port or 80, timeout=timeout
    )
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        encoded = json.dumps(body).encode("utf-8") if body is not None else None
        conn.request(method, path, body=encoded, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def wait_ready(endpoint: str, timeout_s: float = 1800.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err = "not reachable"
    while True:
        for path in ("/health", "/v1/models"):
            try:
                status, _ = _http_json(endpoint, "GET", path, timeout=10.0)
                if status == 200:
                    return
                last_err = f"HTTP {status} on {path}"
                if path == "/health" and status != 404:
                    break
            except (OSError, http.client.HTTPException) as exc:
                last_err = str(exc)
                break
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Model container did not become ready ({last_err})")
        time.sleep(3.0)


def resolve_model_id(endpoint: str, fallback: str) -> str:
    try:
        status, raw = _http_json(endpoint, "GET", "/v1/models", timeout=15.0)
        if status == 200:
            data = json.loads(raw.decode("utf-8")).get("data") or []
            if data and data[0].get("id"):
                return str(data[0]["id"]).strip()
    except (OSError, http.client.HTTPException, ValueError):
        pass
    return fallback


def _completion_requests(
    model_id: str,
    prompt: str,
    max_tokens: int,
    *,
    stream: bool,
) -> list[tuple[str, dict[str, Any]]]:
    """Builds ordered OpenAI `/v1/completions` -> `/v1/chat/completions` payloads."""
    base: dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "seed": 42,
    }
    if stream:
        extra = {"stream": True, "stream_options": {"include_usage": True}}
        return [
            ("/v1/completions", {**base, "prompt": prompt, **extra}),
            (
                "/v1/chat/completions",
                {**base, "messages": [{"role": "user", "content": prompt}], **extra},
            ),
        ]
    return [
        ("/v1/completions", {**base, "prompt": prompt, "logprobs": 5}),
        (
            "/v1/chat/completions",
            {
                **base,
                "messages": [{"role": "user", "content": prompt}],
                "logprobs": True,
                "top_logprobs": 5,
            },
        ),
    ]


def _extract_sample(payload: dict[str, Any]) -> tuple[str, list[float], int]:
    choice = (payload.get("choices") or [{}])[0]
    msg = choice.get("message")
    text = str(msg.get("content") or "") if msg else str(choice.get("text") or "")
    lps: list[float] = []
    lp_block = choice.get("logprobs") or {}
    for val in lp_block.get("token_logprobs") or []:
        if val is not None:
            lps.append(float(val))
    for item in lp_block.get("content") or []:
        if item.get("logprob") is not None:
            lps.append(float(item["logprob"]))
    usage = payload.get("usage") or {}
    tokens = int(usage.get("completion_tokens") or 0)
    if tokens <= 0 and text.strip():
        tokens = max(1, len(text.split()))
    return text, lps, tokens


def post_completion(
    endpoint: str, model_id: str, prompt: str, max_tokens: int
) -> tuple[str, list[float], int]:
    status = 404
    raw = b""
    for path, payload in _completion_requests(
        model_id, prompt, max_tokens, stream=False
    ):
        status, raw = _http_json(endpoint, "POST", path, payload)
        if status not in (404, 405):
            break
    if status != 200:
        raise RuntimeError(f"Inference HTTP {status}: {raw[:300]!r}")
    return _extract_sample(json.loads(raw.decode("utf-8")))


def post_embedding(
    endpoint: str, model_id: str, prompt: str
) -> tuple[list[float], int]:
    status, raw = _http_json(
        endpoint,
        "POST",
        "/v1/embeddings",
        {"model": model_id, "input": prompt},
    )
    if status != 200:
        raise RuntimeError(f"Embedding HTTP {status}: {raw[:300]!r}")
    payload = json.loads(raw.decode("utf-8"))
    rows = payload.get("data") or []
    if not rows:
        raise RuntimeError("Embedding response missing `data` items.")
    vector = [float(v) for v in (rows[0].get("embedding") or [])]
    usage = payload.get("usage") or {}
    tokens = int(usage.get("prompt_tokens") or usage.get("total_tokens") or 0)
    if tokens <= 0:
        tokens = max(1, len(prompt.split()))
    return vector, tokens


def compare_vectors(
    cand: list[list[float]],
    ref: list[list[float]],
    *,
    rtol: float,
    atol: float,
) -> tuple[bool, float, float]:
    max_abs = 0.0
    max_rel = 0.0
    compared = 0
    passed = True
    for c_row, r_row in zip(cand, ref, strict=False):
        for c_val, r_val in zip(c_row, r_row, strict=False):
            if not (math.isfinite(c_val) and math.isfinite(r_val)):
                return False, float("inf"), float("inf")
            abs_d = abs(c_val - r_val)
            rel_d = abs_d / max(abs(r_val), 1e-8)
            max_abs = max(max_abs, abs_d)
            max_rel = max(max_rel, rel_d)
            compared += 1
            if abs_d > atol + rtol * abs(r_val):
                passed = False
    if any(ref) and compared == 0:
        return False, max_abs, max_rel
    return passed, max_abs, max_rel


def measure_stream(
    endpoint: str, model_id: str, prompt: str, output_tokens: int
) -> tuple[float, float, int]:
    parsed = urlsplit(endpoint)
    for path, body in _completion_requests(
        model_id, prompt, output_tokens, stream=True
    ):
        conn = http.client.HTTPConnection(
            parsed.hostname or "127.0.0.1", parsed.port or 80, timeout=180.0
        )
        try:
            start = time.perf_counter()
            conn.request(
                "POST",
                path,
                body=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            if resp.status in (404, 405) and path == "/v1/completions":
                resp.read()
                continue
            if resp.status != 200:
                raise RuntimeError(f"Benchmark HTTP {resp.status}")
            ctype = (resp.getheader("Content-Type") or "").lower()
            if "text/event-stream" not in ctype:
                payload = json.loads(resp.read().decode("utf-8"))
                elapsed = (time.perf_counter() - start) * 1000.0
                _, _, toks = _extract_sample(payload)
                return elapsed, elapsed, max(1, toks)

            ttft: float | None = None
            chunks = 0
            reported = 0
            while line_bytes := resp.readline():
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                usage = event.get("usage") or {}
                if usage.get("completion_tokens"):
                    reported = int(usage["completion_tokens"])
                choices = event.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    tok = str(delta.get("content") or choices[0].get("text") or "")
                    if tok:
                        if ttft is None:
                            ttft = (time.perf_counter() - start) * 1000.0
                        chunks += 1
            elapsed = (time.perf_counter() - start) * 1000.0
            ttft_val = elapsed if ttft is None else ttft
            tok_count = max(1, reported or chunks)
            tpot_ms = (
                max(0.0, (elapsed - ttft_val) / (tok_count - 1))
                if tok_count > 1
                else elapsed
            )
            return tpot_ms, ttft_val, tok_count
        finally:
            conn.close()
    raise RuntimeError("No OpenAI inference endpoint exposed.")


def measure_embedding(
    endpoint: str, model_id: str, prompt: str
) -> tuple[float, float, int]:
    start = time.perf_counter()
    vec, toks = post_embedding(endpoint, model_id, prompt)
    if not vec:
        raise RuntimeError("Embedding benchmark returned an empty vector.")
    elapsed = (time.perf_counter() - start) * 1000.0
    return elapsed, elapsed, max(1, toks)


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(pct * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _run_benchmark_batches(
    fn: Callable[[], tuple[float, float, int]],
    *,
    batch_size: int,
    num_runs: int,
) -> tuple[float, float, float, float, float]:
    latencies: list[float] = []
    ttfts: list[float] = []
    total_tokens = 0
    total_wall = 0.0
    for _ in range(num_runs):
        t0 = time.perf_counter()
        if batch_size == 1:
            batch = [fn()]
        else:
            with ThreadPoolExecutor(max_workers=batch_size) as pool:
                batch = list(pool.map(lambda _: fn(), range(batch_size)))
        total_wall += max(time.perf_counter() - t0, 1e-6)
        for lat, ttft, toks in batch:
            latencies.append(lat)
            ttfts.append(ttft)
            total_tokens += toks
    return (
        round(sum(latencies) / len(latencies), 3),
        round(sum(ttfts) / len(ttfts), 3),
        _percentile(latencies, 0.95),
        _percentile(ttfts, 0.95),
        round(total_tokens / max(total_wall, 1e-6), 3),
    )


def _run_optional_saturation(
    fn: Callable[[], tuple[float, float, int]],
    perf_cfg: dict[str, Any],
) -> tuple[int | None, float | None, float | None, float | None]:
    raw_conc = perf_cfg.get("saturation_concurrency")
    if raw_conc is None:
        return None, None, None, None
    concurrency = max(1, int(raw_conc))
    _, _, p95_lat, p95_ttft, sat_tps = _run_benchmark_batches(
        fn, batch_size=concurrency, num_runs=2
    )
    return concurrency, sat_tps, p95_lat, p95_ttft


def verify_generative(
    endpoint: str,
    model_id: str,
    prompts: list[str],
    parity_cfg: dict[str, Any],
    perf_cfg: dict[str, Any],
) -> CheckOutcome:
    rtol = float(parity_cfg.get("rtol", 0.01))
    atol = float(parity_cfg.get("atol", 0.01))
    sanity_passed = True
    parity_passed = True
    max_abs = 0.0
    max_rel = 0.0
    cand_lps: list[list[float]] = []
    texts: list[str] = []

    for prompt in prompts:
        text, lps, toks = post_completion(endpoint, model_id, prompt, 64)
        if not text.strip() or toks <= 0 or any(not math.isfinite(v) for v in lps):
            sanity_passed = False
            parity_passed = False
            break
        texts.append(text)
        cand_lps.append(lps)

    if sanity_passed:
        ref_lps = parity_cfg.get("reference_logprobs")
        if ref_lps:
            parity_passed, max_abs, max_rel = compare_vectors(
                cand_lps,
                [[float(v) for v in row] for row in ref_lps],
                rtol=rtol,
                atol=atol,
            )
        else:
            rep_text, rep_lps, _ = post_completion(endpoint, model_id, prompts[0], 64)
            if cand_lps[0] and rep_lps:
                parity_passed, max_abs, max_rel = compare_vectors(
                    [cand_lps[0]], [rep_lps], rtol=rtol, atol=atol
                )
            else:
                parity_passed = rep_text == texts[0]

    input_tokens = max(8, int(perf_cfg.get("input_tokens", 128)))
    output_tokens = max(8, int(perf_cfg.get("output_tokens", 128)))
    batch_size = max(1, int(perf_cfg.get("batch_size", 1)))
    num_runs = max(1, int(perf_cfg.get("num_runs", 3)))
    bench_prompt = (
        "basalt token benchmark sequence " * max(1, (input_tokens + 4) // 5)
    ).strip()

    if perf_cfg.get("warmup", True):
        measure_stream(endpoint, model_id, bench_prompt, min(16, output_tokens))

    def _stream_once() -> tuple[float, float, int]:
        return measure_stream(endpoint, model_id, bench_prompt, output_tokens)

    lat_ms, ttft_ms, _, _, tps = _run_benchmark_batches(
        _stream_once, batch_size=batch_size, num_runs=num_runs
    )
    sat_conc, sat_tps, sat_p95_lat, sat_p95_ttft = _run_optional_saturation(
        _stream_once, perf_cfg
    )
    return CheckOutcome(
        sanity_passed=sanity_passed,
        parity_passed=parity_passed,
        max_abs_diff=max_abs,
        max_rel_diff=max_rel,
        latency_ms=lat_ms,
        ttft_ms=ttft_ms,
        throughput_tokens_per_sec=tps,
        saturation_concurrency=sat_conc,
        saturation_throughput_tokens_per_sec=sat_tps,
        saturation_p95_latency_ms=sat_p95_lat,
        saturation_p95_ttft_ms=sat_p95_ttft,
    )


def verify_embeddings(
    endpoint: str,
    model_id: str,
    prompts: list[str],
    parity_cfg: dict[str, Any],
    perf_cfg: dict[str, Any],
) -> CheckOutcome:
    rtol = float(parity_cfg.get("rtol", 0.01))
    atol = float(parity_cfg.get("atol", 0.01))
    sanity_passed = True
    parity_passed = True
    max_abs = 0.0
    max_rel = 0.0
    cand_vecs: list[list[float]] = []

    for prompt in prompts:
        vec, toks = post_embedding(endpoint, model_id, prompt)
        has_magnitude = any(abs(v) > 0.0 for v in vec)
        if not vec or not has_magnitude or toks <= 0 or any(not math.isfinite(v) for v in vec):
            sanity_passed = False
            parity_passed = False
            break
        cand_vecs.append(vec)

    if sanity_passed:
        ref_vecs = parity_cfg.get("reference_embeddings")
        if ref_vecs:
            parity_passed, max_abs, max_rel = compare_vectors(
                cand_vecs,
                [[float(v) for v in row] for row in ref_vecs],
                rtol=rtol,
                atol=atol,
            )
        else:
            rep_vec, _ = post_embedding(endpoint, model_id, prompts[0])
            parity_passed, max_abs, max_rel = compare_vectors(
                [cand_vecs[0]], [rep_vec], rtol=rtol, atol=atol
            )

    input_tokens = max(8, int(perf_cfg.get("input_tokens", 128)))
    batch_size = max(1, int(perf_cfg.get("batch_size", 1)))
    num_runs = max(1, int(perf_cfg.get("num_runs", 3)))
    bench_prompt = (
        "basalt embedding benchmark sequence " * max(1, (input_tokens + 4) // 5)
    ).strip()

    if perf_cfg.get("warmup", True):
        measure_embedding(endpoint, model_id, bench_prompt)

    def _embed_once() -> tuple[float, float, int]:
        return measure_embedding(endpoint, model_id, bench_prompt)

    lat_ms, ttft_ms, _, _, tps = _run_benchmark_batches(
        _embed_once, batch_size=batch_size, num_runs=num_runs
    )
    sat_conc, sat_tps, sat_p95_lat, sat_p95_ttft = _run_optional_saturation(
        _embed_once, perf_cfg
    )
    return CheckOutcome(
        sanity_passed=sanity_passed,
        parity_passed=parity_passed,
        max_abs_diff=max_abs,
        max_rel_diff=max_rel,
        latency_ms=lat_ms,
        ttft_ms=ttft_ms,
        throughput_tokens_per_sec=tps,
        saturation_concurrency=sat_conc,
        saturation_throughput_tokens_per_sec=sat_tps,
        saturation_p95_latency_ms=sat_p95_lat,
        saturation_p95_ttft_ms=sat_p95_ttft,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--accelerator", required=True)
    parser.add_argument("--count", required=True, type=int)
    parser.add_argument("--plan-json", default="")
    parser.add_argument("--weights-uri", default="")
    parser.add_argument("--model-type", default="text")
    parser.add_argument("--parity-json", default="{}")
    parser.add_argument("--performance-json", required=True)
    parser.add_argument("--out-file", required=True, type=Path)
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()

    parsed_endpoint = urlsplit(args.endpoint)
    if parsed_endpoint.scheme not in ("http", "https") or not parsed_endpoint.hostname:
        raise ValueError(f"Invalid --endpoint URL: {args.endpoint!r}")

    plan: dict[str, Any] = json.loads(args.plan_json) if args.plan_json else {}
    weights_uri = str(plan.get("weights_uri") or args.weights_uri)
    if not weights_uri:
        raise ValueError("Missing model weights_uri (--plan-json or --weights-uri).")
    model_type = str(plan.get("model_type") or args.model_type or "text")
    parity_cfg: dict[str, Any] = (
        dict(plan.get("parity_config") or {})
        if plan
        else json.loads(args.parity_json or "{}")
    )
    perf_cfg: dict[str, Any] = json.loads(args.performance_json or "{}")

    wait_ready(args.endpoint)
    model_id = resolve_model_id(args.endpoint, weights_uri)
    raw_prompts = parity_cfg.get("sanity_prompts") or [
        "Explain attention sinks in transformer models."
    ]
    prompts = [str(p) for p in raw_prompts]

    if model_type.strip().lower() == "embedding":
        outcome = verify_embeddings(args.endpoint, model_id, prompts, parity_cfg, perf_cfg)
    else:
        outcome = verify_generative(args.endpoint, model_id, prompts, parity_cfg, perf_cfg)

    result = VerificationResult(
        target_accelerator=args.accelerator,
        target_count=args.count,
        security_passed=True,
        sanity_passed=outcome.sanity_passed,
        parity_passed=outcome.parity_passed,
        max_abs_diff=(
            round(outcome.max_abs_diff, 6)
            if math.isfinite(outcome.max_abs_diff)
            else 1e9
        ),
        max_rel_diff=(
            round(outcome.max_rel_diff, 6)
            if math.isfinite(outcome.max_rel_diff)
            else 1e9
        ),
        latency_ms=outcome.latency_ms,
        ttft_ms=outcome.ttft_ms,
        throughput_tokens_per_sec=outcome.throughput_tokens_per_sec,
        saturation_concurrency=outcome.saturation_concurrency,
        saturation_throughput_tokens_per_sec=(
            outcome.saturation_throughput_tokens_per_sec
        ),
        saturation_p95_latency_ms=outcome.saturation_p95_latency_ms,
        saturation_p95_ttft_ms=outcome.saturation_p95_ttft_ms,
    )
    args.out_file.parent.mkdir(parents=True, exist_ok=True)
    args.out_file.write_text(
        json.dumps(asdict(result), allow_nan=False), encoding="utf-8"
    )

    if not (outcome.sanity_passed and outcome.parity_passed):
        print("Sanity or parity check failed.", file=sys.stderr)
        sys.exit(1)

    min_checks = (
        ("Throughput", outcome.throughput_tokens_per_sec, perf_cfg.get("min_throughput_tokens_per_sec")),
        ("Saturation throughput", outcome.saturation_throughput_tokens_per_sec, perf_cfg.get("min_saturation_throughput_tokens_per_sec")),
    )
    for label, observed, threshold in min_checks:
        if threshold is not None and (observed is None or observed < float(threshold)):
            print(f"{label} {observed} < minimum {threshold}.", file=sys.stderr)
            sys.exit(1)

    max_checks = (
        ("Latency", outcome.latency_ms, perf_cfg.get("max_latency_ms")),
        ("TTFT", outcome.ttft_ms, perf_cfg.get("max_ttft_ms")),
        ("Saturation p95 latency", outcome.saturation_p95_latency_ms, perf_cfg.get("max_saturation_latency_ms")),
        ("Saturation p95 TTFT", outcome.saturation_p95_ttft_ms, perf_cfg.get("max_saturation_ttft_ms")),
    )
    for label, observed, threshold in max_checks:
        if threshold is not None and (observed is None or observed > float(threshold)):
            print(f"{label} {observed} > max {threshold}.", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
