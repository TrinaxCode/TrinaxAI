<h1 align="center">
  <a href="https://www.trinaxai.app/"><img src="../chat-pwa/public/logo.webp" alt="TrinaxAI" width="144" valign="middle"></a> · 🛡️ Security
</h1>

<p align="center">
  <a href="https://github.com/TrinaxCode/TrinaxAI"><img src="https://img.shields.io/github/stars/TrinaxCode/TrinaxAI?style=flat&amp;label=%E2%98%85&amp;color=006bbd" alt="GitHub stars"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/releases/tag/v1.5.2"><img src="https://img.shields.io/badge/version-1.5.2-006bbd" alt="Stable release: 1.5.2"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/TrinaxCode/TrinaxAI/ci.yml?branch=main&amp;label=CI" alt="CI status"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-006bbd" alt="License: AGPL-3.0-or-later"></a>
  <img src="https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-4493F8?style=flat-square" alt="Supported platforms: macOS, Windows, and Linux">
</p>

<p align="center"><sub><strong>English</strong> · <a href="SECURITY.es.md">Español</a></sub></p>
<p align="center"><sub><a href="https://www.trinaxai.app/">Website</a> · <a href="README.md">Documentation</a> · <a href="../README.md">Home</a> · <a href="CHANGELOG.md">Changelog</a></sub></p>

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| Latest  | ✓                  |
| < Latest| ✗                  |

Only the latest commit on `main` receives security patches.

## Reporting a Vulnerability

**Do not open a public issue.** Instead, email:

> **trinaxcode@gmail.com**

We aim to respond within **72 hours** and publish a fix within **7 days** of confirmation.

### What to include

- A clear description of the vulnerability
- Steps to reproduce (proof-of-concept code helps)
- Affected components (RAG API, PWA frontend, shell scripts, CLI, installer)
- Whether you believe it's exploitable remotely or only locally
- Any suggested mitigations

### Process

1. You report privately via email.
2. We acknowledge within 72 hours and begin triage.
3. We develop and test a fix.
4. We publish a GitHub Security Advisory (GHSA) and patch release.
5. You receive credit in the advisory (unless you prefer anonymity).

## Scope

TrinaxAI is **local-first**: inference and persisted application data use the
configured host by default. Installation/model downloads, explicit web research,
external assets, and operator-configured remote endpoints are network activity.
The primary attack surface is:

| Component | Risk | Notes |
|-----------|------|-------|
| **RAG API** (`app/`) | Medium | Managed launch is loopback-only. The local gateway signs the original peer with a short-lived HMAC assertion; ordinary forwarding headers are ignored. Private state, sources, memory, attachments, agent and administration require authorization. |
| **PWA gateway** (`chat-pwa/vite.config.ts`) | Medium | LAN-facing HTTPS boundary. It validates paired-device/admin credentials, strips client-supplied identity headers, signs the peer for FastAPI, applies security headers, and exposes only an allowlisted Ollama facade. Vite remains a project gateway, not a generic reverse proxy. |
| **Agent** (`trinaxai_agent/`) | High | File tools resolve symlinks inside registered workspace roots. Shell commands run in an OS sandbox that has no network unless you approve it for that one command: bubblewrap on Linux (installed by `install.sh`) and Seatbelt (`sandbox-exec`, built into macOS) on macOS, both checked by `trinaxai doctor`. The workspace's `.git/config` and `.git/hooks` are read-only inside it (commands run in the sandbox cannot plant aliases or hooks that run later outside it; on macOS the `.git` directory also cannot be renamed or deleted). The macOS sandbox can read the system and Homebrew directories but not your home folder, and, unlike bubblewrap, protects paths by name and has no process namespace. The host therefore snapshots `.git/config` and `.git/hooks` around each command and restores them if they changed (a hard link cannot get around it), and kills the command's background processes when it ends; a daemon that detaches into its own session and clears its environment can still outlive the command, though it stays inside the profile (no network, writes only to the workspace). The separate `git` tool runs git on the host with your own git setup, so `git commit`, `git push` and `git pull` work when you ask: reading commands run freely, changing commands ask first, and anything that contacts a remote asks every time and is never offered "don't ask again" (only `--yolo` skips it). The tool accepts a fixed list of subcommands, refuses global options and options that run programs or read outside the repository, only runs when the workspace is the repository root, keeps hooks off unless `TRINAXAI_AGENT_GIT_HOOKS=1`, and refuses remote commands from paired devices; on Windows no OS sandbox exists, so command execution stays disabled unless `TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS=1` accepts full user-level host access. File tools remain confined to registered workspaces on every platform. Dangerous tools require approval; HTTP auto-approval is disabled and cannot be enabled remotely. **Network access** (`TRINAXAI_AGENT_NETWORK=ask`, the default; `off` disables it): `web_search`, `web_fetch` and commands that install or download are "network" actions. Each one asks for approval, the prompt says it uses the internet, and it is never offered "don't ask again"; `--yolo` skips it only on the host, and paired devices get no network actions at all (no web tools, `run_command` stays offline). An approved command runs in the same filesystem sandbox (workspace and a private scratch directory only) with remote hosts reachable, but not the host's own loopback services (Seatbelt blocks `localhost`; bubblewrap shares the host network namespace, so there loopback stays reachable and the approval is the control). Package caches live in the per-command scratch directory and are discarded. A network command can still contact any internet or LAN address and run the install scripts of the packages it fetches inside the sandbox, so approve what you recognise. `web_fetch` only reads public http(s) pages: it refuses non-http schemes, credentials in URLs, and any host that resolves to a loopback, private, link-local, multicast or reserved address, re-checked on every redirect and connected to the checked address (no DNS rebinding), with time, size and redirect limits. Fetched pages and search results are untrusted data to the model. |
| **CLI** (`trinaxai_cli/`) | Limited | Local terminal tool with verified TLS by default; private certificates require `--ca-file` or `TRINAXAI_CA_FILE`. `--yolo` and unsandboxed command execution are explicit high-risk opt-ins. |
| **Lifecycle/backups** | Medium | Privileged lifecycle calls use an exact, root-owned wrapper rather than repository-editable scripts. Backups use private modes, validate archive entry types/paths, restore through staging, and roll back failed replacement. Backups contain sensitive data and should still be encrypted at rest. |
| **Ollama** | High if exposed | Ollama has no built-in authentication. Managed launch binds it to `127.0.0.1`; never expose port 11434 or a generic Ollama proxy. |
| **Uploads/web fetch** | Medium | Imports use managed roots, sanitized paths, quotas, and protected endpoints. Web page reads are bounded, resolve/connect to validated public IPs, reject private/link-local destinations and revalidate redirects. Parsers still process untrusted formats, so keep limits conservative. |

## Out of Scope

- Vulnerabilities in third-party dependencies (Ollama, LlamaIndex, Node.js modules) — report those upstream
- Social engineering attacks against users
- Physical access to the host machine
- Denial of service via resource exhaustion (inherent to running LLMs locally)

## Threat Model

TrinaxAI's threat model assumes:

1. **Trusted local machine** — the host is not compromised
2. **Untrusted LAN by default** — possession of the same WiFi is not identity; protected remote requests require a scoped paired-device token or the administrator credential
3. **Untrusted internet** — TrinaxAI should never be exposed directly to the internet without a VPN or authenticated reverse proxy

### Attack vectors considered

- **LAN attacker** (same WiFi, no credential): The gateway preserves the signed
  original IP, so a proxied client cannot inherit loopback privilege. The
  rate-limited new-device bootstrap can issue only `chat`/`web`; app state,
  attachments, sources, memory, index/system routes and the agent still return
  `403` without their scopes.
- **Stolen device token:** A device token is a bearer capability limited to its
  recorded scopes. A new PWA claim keeps it only in an `HttpOnly; SameSite=Strict`
  cookie scoped to `/api`; the browser never receives a new bearer in JSON or
  persists it in browser storage. FastAPI stores only a keyed hash, and
  host/admin operators can revoke it immediately. A legacy bearer stored in the
  browser is read only for the explicit `/v1/pairing/me` migration and cleared
  after a successful response. Legacy CLI bearers remain header-only and are
  never copied into a response cookie. Pair only devices you control and revoke
  a lost device with `trinaxai pair revoke`; the CLI remains header-based.
- **Forged proxy identity:** Client-supplied TrinaxAI/forwarding headers are stripped
  by the gateway. FastAPI accepts a fresh, single-use HMAC signature only from
  loopback or an explicitly configured private runtime peer; network membership
  alone grants no privilege without the secret in `storage/.proxy_secret`.
- **Prompt injection in indexed/web content:** Retrieved material is delimited and
  labelled untrusted. It cannot authorize a tool. Keep dangerous-action approval on;
  HTTP yolo is off and restricted to real loopback even when explicitly enabled.
- **Remote attacker** (internet): Should be impossible if ports are not forwarded. Use a VPN for remote access.
- **Malicious tarball** (`backup.sh restore`): Only the expected `.env`, `storage/`
  and `local_sources/` trees are accepted; absolute/traversal paths, links and
  device entries are rejected before staged replacement.

## Security Best Practices for Deployers

1. **Keep FastAPI and Ollama on loopback.** Leave `TRINAXAI_UNSAFE_BIND_BACKEND=0`; publish only the authenticated PWA gateway.
2. **Pair devices with least privilege.** `trinaxai pair start` grants
   `chat,read_private` by default. Add `web`, or the elevated `index`, `agent`
   and `modify` permissions, only for a device you trust with your files:
   `index` lets it index/watch folders and delete sources, `agent` lets it run
   the Agent (still confirming every dangerous action), and `modify` lets it
   edit memory and web-search settings. Change a device later with
   `trinaxai pair set ID --scopes ...`, review `trinaxai pair list`, and revoke
   devices that are lost or no longer used.
3. **Administer only from `https://localhost:3334`.** Power and lifecycle
   actions, model and device management, factory reset, and the Agent's YOLO
   (auto-approve) mode require verified loopback and can never be granted to a
   device. Elevated permissions are granted only by the localhost operator; a
   device cannot raise its own, and an admin token sent over the network does
   not unlock them.
4. **Keep credential secrets private.** Never share `storage/.proxy_secret` or
   `storage/.device_secret`; preserve mode `0600` on those files and on
   `storage/device_pairing.json`.
5. **Use a firewall** to restrict the PWA port to intended devices and block direct ports 3333/11434.
6. **Use a VPN** (Tailscale, WireGuard) for remote access — never forward ports directly to the internet.
7. **Keep dependencies reproducible and audited** — install `requirements.lock`, run `pip-audit --require-hashes -r requirements.lock` and `npm audit --omit=dev`. There are no advisory exceptions for what ships: CI fails on any known high vulnerability in Python or production npm dependencies. Build and test tooling is not a CI gate, because some advisories there have no upstream fix yet; Dependabot tracks it and it is updated as soon as a patched release exists.
8. **Keep shell isolation fail-closed.** Install bubblewrap on Linux (macOS uses its built-in sandbox); do not enable `TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS` on a remotely reachable service.
9. **Encrypt backups** when they leave the host; the archive includes `.env`, chats, attachments, sources and indexes even though its filesystem mode is private.
10. **Audit your install** with `trinaxai doctor --strict --json` and `python3 scripts/public_readiness.py`.

## Repository Security

- CI runs tests/build/typecheck/lint, hashed-lock `pip-audit`, Bandit, `npm audit`,
  gitleaks, CodeQL and public-readiness checks. It produces a CycloneDX Python SBOM.
- Dependabot monitors Python and npm dependencies weekly
- No secrets, tokens, or credentials are committed (enforced by `.gitignore`)
- Tagged releases build a deterministic archive, SHA-256 sums and GitHub/Sigstore
  provenance. The scheduled updater only checks availability; installation changes
  remain a reviewed manual operation.

## Acknowledgments

We thank all security researchers who responsibly disclose vulnerabilities. Contributors will be listed here (with permission).
