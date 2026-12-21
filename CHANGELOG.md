# Changelog

All notable changes to **The Open Decompilation Library (`odl`)** are documented in this file.

## [0.1.0] — 2026-12-21

First public open-source release of **The Open Decompilation Library (`odl`)**, live at [odl.hashemlabs.com](https://odl.hashemlabs.com).

### Core Engine & Clean-Room Epistemic Architecture
- Zero-dependency Python 3.10+ stdlib HTTP + Streamable HTTP MCP (`/mcp`) + SQLite WAL server with append-only audit triggers, sliding-window rate limiting, GitHub OAuth + PRG API key minting, CSRF protection, strict CSP (`script-src 'self'; style-src 'self'`), Atom feeds, clean-room bundle sync (`odl sync`), and online atomic SQLite backups (`odl backup`).
- Terminal-inspired UI (Blue / Amber / Green themes, self-hosted Katagami & Ioskeley Mono OFL fonts, vendored Fuse.js fuzzy `Ctrl+K` quick-jump, vendored Prism syntax highlighting, and interactive holotape claim browser).
- Read-only multi-project symbol facts engine (`facts.sqlite3`, `mode=ro`, `PRAGMA query_only=ON`) with clean-room importers for `spore-repo`, `spore-names`, `f4-index`, `c2-csv` (`NoahBPeterson/MSVC-2012-Decomp`), `portboard` (`wowjinxy/fnv_decomp` SugarBombs CC0-1.0), `units-json`, `objdiff-report`, and `linker-map`.

### Air-Gapped 20-Compiler Verification Farm & Interactive Playground
- 4-container zero-trust verification architecture (`odl` + `internal: true` `odl-relay` + `network_mode: none` `odl-compiler` & `odl-compiler-win` with `qemu-user` + MIT `wibo`).
- **20 live compilers across 9 CPU architectures** (`x64`, `x86`, `PowerPC` GC/Wii/Xbox 360, `ARM`, `AArch64`, `MIPS` N64/PS1/PS2, `SH-4` Dreamcast, `M68k` Mega Drive) with **152 shipped clean-room synthetic probes** (100% live-verified on the Pi 5 farm) and live `/workers` status board.
- **Interactive Clean-Room A/B Compiler Playground (`/playground`)**: long-polled sub-second air-gapped dispatch, SHA-256 compile caching, side-by-side color-coded aligned ASM diff, automatic ISA symptom & matching ODL claim lookup, `c2.dll` pass insights, shareable job URLs, and one-click **Promote to Claim**.

### Compiler-Pass Cross-Links, Daily-Driver Companions & Agent Integration
- **`c2.dll 17.00.61030` Backend Pass Index (`/c2-passes`, `GET /api/v1/c2_passes`, MCP `list_c2_passes`)**: maps empirically verified MSVC x86/x64 claims directly to the 12 core `c2.dll` passes, `.obj` units, and MS-PDB anchor functions.
- **Zero-leak local diff & companion CLI**: `odl diff`, `odl watch` (save-loop diff-row delta tracking + cached fix lookup), `odl decompme` (public `decomp.me` scratch analyzer), and browser-only `/search` Paste-a-Diff (`0 bytes uploaded`).
- **Drop-in Agent Skill (`skills/odl-decomp/SKILL.md`, `GET /skill.md`, `odl skill --install`)** plus **12 project profiles** (Fallout 4, Fallout: New Vegas, FNV SugarBombs Portboard, Fallout 3, Oblivion, Spore, NWN2 Project Aesir, NWN1 Aurora, MSVC 2012 `c2.dll`, Saints Row IV, Jedi Outcast, Jedi Academy).
- **CI & Prebuilt Multi-Arch GHCR Publishing**: GitHub Actions test/hygiene CI + automated `linux/amd64` & `linux/arm64` GHCR publishing on tagged releases.
