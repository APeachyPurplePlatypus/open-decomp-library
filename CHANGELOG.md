# Changelog

All notable changes to **The Open Decompilation Library (`odl`)** are documented in this file.

## [0.2.0] — 2026-12-21

Major ecosystem & live compiler-farm release for **The Open Decompilation Library (`odl`)**.

### Multi-Compiler Matrix & Flag Bisector (`/playground`)
- Added **Multi-Compiler Matrix & Flag Bisector** mode (`POST /api/v1/playground_matrix`, `GET /api/v1/playground_matrix/<id>`, shareable `?matrix=` permalinks) supporting 2–8 concurrent SHA-256-cached compiles per run across **8 curated timelines & flag sweeps** (MSVC x86 `2003 → 2012`, VC 2003 Flag Bisector, MSVC 2012 x64 Flag Bisector, MWCC PowerPC `GC 1.2.5n → Wii 1.7`, Xbox 360 Xenon `14.00 → 16.00`, x64 GCC vs Clang, N64 SGI IDO `5.3 → 7.1`, and GBA `agbcc` vs ARM GCC 14).
- Automatic **Equivalence Grouping (`GRP A/B/C`)**, adjacent **Codegen Divergence Boundary** detection with auto-inferred ISA symptoms, interactive **Pairwise Diff Comparator**, and one-click **Open pair in A vs B →**.

### Cross-Project Middleware Twin Matcher (`/facts/twins`)
- Added **`/facts/twins`**, **`GET /api/v1/facts/twins`**, and MCP **`facts_twins`** (plus one-click `Find Cross-Project Twins →` on `/fn/<addr>`).
- Normalizes demangled C++ signatures and decodes MSVC-mangled symbols (`?Method@Class@@`, `??0`/`??1`, stripping `RE::`/`Spore::`, template args, and calling conventions) to align shared Gamebryo, Havok, Creation Engine, and Scaleform symbols side-by-side across all mounted symbol databases (`492k+` symbols across 6 projects).

### Live GBA `agbcc` & N64 SGI IDO 7.1 Compilers (`20 → 22` Live Compilers, `161` Verified Probes)
- Built open-source GPLv2 **`pret/agbcc`** (GCC 2.95 GBA Thumb C compiler) natively inside multi-stage `Dockerfile.checker` (`arm/agbcc`, `10` open-source cross-compilers in the public GHCR image), with `driver="agbcc"` and `_AGBCC_SAFE_FLAG`.
- Added native **`mips/ido-7.1`** (N64 OoT / Majora's Mask) discovery & playground/matrix support alongside `mips/ido-5.3` (`22` live compilers across `9` architectures on the Pi 5 farm, `37` sections).
- Shipped 6 new clean-room console synthetic probes (`probes/arm-agbcc/`, `probes/mips-ido-7.1/`), reaching **`161 / 161` (100%)** live-verified claims.

### Disassembler Bridges, PyPI Packaging, PR Bot & Empirical Impact Ranking
- Added strictly zero-leak single-file companion plugins under `integrations/`: **Ghidra** (`Ctrl+Shift+O`), **IDA Pro** (`Ctrl+Shift+O`), and **`objdiff`** (`integrations/objdiff/odl_objdiff.py`).
- Polished `pyproject.toml` wheel/data-files packaging (`share/open-decomp-library` path fallbacks across `isa.py`, `profiles.py`, and `server.py`), added `.github/workflows/pypi.yml` (wheel hygiene + isolated venv smoke test + OIDC Trusted Publishing) and `.github/workflows/pr-probe-preview.yml` (sticky PR A/B ASM diff preview bot).
- Added **`/catalog?sort=impact`** Bayesian empirical hit-rate sorting for live `applied` outcomes.

## [0.1.1] — 2026-12-21

- **Official GPLv2 Source Reference Profiles (`SOURCE REF` badge):** added `source_status` support to project profiles and UI, reframing `jedi-academy` and `jedi-outcast` as official Raven Software GPLv2 source references (`JACoders/OpenJK`) with exact SP (`/O2 /Ob1 /G6 /GA /GF /GS- /ML`), MP (`/Og /Ob2 /Oi /Ot /Op /G6 /GA /GF /GS- /ML`), and Xbox VC 7.10 (`/Ox /Ob2 /Oi /Ot /Oy /G6 /arch:SSE /GF /MT`) build flags.
- **MSVC Sandbox Flag Allowlist:** enabled `/Op` (`ImproveFloatingPointConsistency`), `/GA` (`OptimizeForWindowsApplication`), and `/ML` in `_MSVC_SAFE_FLAG`.
- **3 New Verified VC7 (`x86/msvc-2003`) Clean-Room Probes (`152 → 155`):** `x86-msvc-2003-op-fp-consistency`, `x86-msvc-2003-ob1-vs-ob2`, and `x86-msvc-2003-ga-tls-index`.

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
