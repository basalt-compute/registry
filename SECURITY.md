# Security Policy & Verification Architecture

The Basalt Model Registry evaluates community-submitted model bring-up code on real non-CUDA silicon runners. All CI/CD paths treat contributor PR code as untrusted until reviewed and merged onto `main`.

---

## Threat Model & Core Safeguards

### 1. Zero Untrusted Workflow Execution on Pull Requests
- Contributor PRs (from forks or branches) **never** execute GitHub Actions workflows from PR branches.
- Verification runs **only** after a Basalt maintainer reviews the diff and posts `/verify` on the PR. Basalt checks both the commenter's association and live GitHub collaborator permissions (`write`, `maintain`, or `admin`) before dispatching [`.github/workflows/verify-bounty.yml`](.github/workflows/verify-bounty.yml) strictly on `main` (`workflow_dispatch` with `permissions: contents: read`).
- Authorization is **SHA-pinned**: if the PR branch changes after review, in-flight verification is automatically cancelled and must be re-reviewed.

### 2. Strict Scope & Speculative Merge Isolation
- Every PR must target `main` and modify **only** files inside its assigned `models/<org>/<model>/targets/<target>/` directory. Edits to `bounty.yaml`, `.github/`, or sibling targets are rejected automatically.
- Before CI starts, Basalt creates a server-side speculative merge commit (`main + authorized_sha`) and passes that exact 40-char commit SHA to `verify-bounty.yml`.
- [`.github/scripts/prepare_overlay.py`](.github/scripts/prepare_overlay.py) extracts strictly `<target_path>/server/**` while blocking symlinks, hardlinks, `..` traversal, `.git`, `.env*`, and custom `Dockerfile` smuggling, capped at 1,000 files / 64 MiB.

### 3. Managed Overlay Wrapping & Reserved Variables
- Contributors cannot submit arbitrary Dockerfiles or unpinned base images. Overlays wrap `@sha256`-digest-pinned approved base images managed on Basalt, and `pip_packages` entries are restricted on both the server and CI (`prepare_overlay.py`) to a strict PEP 508 name/extras/version allowlist (blocking URLs, VCS specifiers, markers, and pip CLI flags).
- Reserved control-plane environment variables (`MESH_DEVICE`, `TT_SUPPORTED_DEVICES`, `WEIGHTS_URI`, `HF_TOKEN`, `HUGGING_FACE_HUB_TOKEN`, `LD_PRELOAD`, `LD_LIBRARY_PATH`, `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONHOME`, `PORT`, plus `BASALT_*`, `GITHUB_*`, `ACTIONS_*`, `DOCKER_*`, `OCI_*`, `AWS_*`, `GOOGLE_*`) are blocked from `spec.yaml` and stripped again prior to `docker run`.

### 4. Supply-Chain & Container Runtime Hardening
- Extracted overlay build contexts are scanned with Trivy (`vuln,secret,misconfig`) and built candidate images are scanned (`pkg-types: library`, `ignore-unfixed: true`) prior to hardware dispatch.
- `actions/checkout` steps run with `persist-credentials: false`, zero `${{ ... }}` interpolation inside shell `run:` commands, and explicit job `timeout-minutes`.
- On `verify-hardware` runners, candidate containers launch on `127.0.0.1` via dynamically allocated loopback ports with `--pids-limit=512`, `--cap-drop=ALL`, and `--security-opt=no-new-privileges` (when `--privileged` is not required by hardware device runtime), and never receive GitHub or registry push credentials. Pull tokens are logged out on `always()` cleanup.

### 5. Signed Callback Verification & Merge Integrity
- Results are posted to Basalt over HTTPS via [`.github/scripts/post_callback.py`](.github/scripts/post_callback.py) signed with `HMAC-SHA256` (`X-Basalt-Signature-256`) and cross-checked against the expected `submission_id` and `speculative_merge_sha` before the PR is merged onto `main` and promoted in OCI.

---

## Reporting a Vulnerability

If you discover a security issue in the verification workflow, overlay extractor, runner configuration, or registry packaging, please report it privately via **GitHub Security Advisories** on `basalt-compute/registry` rather than opening a public issue or PR.
