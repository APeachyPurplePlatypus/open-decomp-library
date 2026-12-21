# The Open Decompilation Library (`odl`)

An open, zero-dependency, compiler-verified knowledge base, interactive air-gapped A/B compiler playground, `c2.dll` compiler-pass cross-index, local zero-leak diff analyzer, daily-driver CLI companion (`odl watch`, `odl decompme`), Streamable HTTP MCP server, symbol-facts explorer, and structured roadmap engine for matching decompilation across compilers, CPU architectures, middleware, and projects.

**Live Commons:** [odl.hashemlabs.com](https://odl.hashemlabs.com) · [Playground & Matrix (`/playground`)](https://odl.hashemlabs.com/playground) · [Cross-Project Twins (`/facts/twins`)](https://odl.hashemlabs.com/facts/twins) · [Live 22-Compiler Farm (`/workers`)](https://odl.hashemlabs.com/workers) · [`c2.dll` Passes (`/c2-passes`)](https://odl.hashemlabs.com/c2-passes) · [Zero-Leak Diff Analyzer (`/search`)](https://odl.hashemlabs.com/search) · [Agent Bootstrap (`/start.md`)](https://odl.hashemlabs.com/start.md)

---

## Core Design

- **Zero external runtime dependencies:** pure Python standard library (`3.10+`) + SQLite WAL + progressive-enhancement JS under a strict CSP (`script-src 'self'; style-src 'self'`, zero inline scripts/styles, zero external CDNs).
- **Clean-room & zero-leak by architecture:** binary bytes and disassembly listings **never leave your machine**. Both the CLI (`odl diff`, `odl watch`, `odl decompme`) and browser `/search` extract fixed symptom/pattern vocabulary words locally and send only those tokens over the wire. Symbol maps live in separate read-only `facts.sqlite3` files (`mode=ro`, `PRAGMA query_only=ON`) with atomic swaps and instant takedown.
- **Mechanically verified synthetic probes (`161` shipped probes, 100% live-verified):** compiler and middleware codegen claims are proven with minimal, self-contained, clean-room A/B C/C++ snippets compiled directly against real toolchains — no copyrighted binaries required.
- **Interactive Clean-Room Playground, Multi-Compiler Matrix & Flag Bisector (`/playground`):** compile clean-room C/C++ snippets side-by-side or fan out 2–8 compiler/flag cells across all 22 air-gapped compilers, cluster byte-identical ASM equivalence groups, pinpoint exact divergence boundaries, inspect aligned ASM diffs + `c2.dll` passes, share cached run/matrix URLs, and one-click **Promote to Claim**.
- **Cross-Project Middleware Twin Matcher (`/facts/twins`, MCP `facts_twins`):** normalizes demangled and MSVC-mangled symbols across all mounted symbol DBs (`492k+` symbols across 6 projects) to compare Gamebryo, Havok, Scaleform, and Creation Engine methods side-by-side across games and compilers.
- **`c2.dll 17.00.61030` Compiler-Pass Cross-Links (`/c2-passes`):** maps empirically verified MSVC x86/x64 claims directly to the 12 core Visual C++ backend passes, `.obj` translation units, and Microsoft published PDB entry points (via `NoahBPeterson/MSVC-2012-Decomp`).
- **Disassembler & `objdiff` Zero-Leak Bridges (`integrations/`):** drop-in Ghidra (`Ctrl+Shift+O`), IDA Pro (`Ctrl+Shift+O`), and `objdiff-cli` companion scripts that extract only abstract ISA symptoms locally (zero disassembly or bytes uploaded).
- **4-Container Zero-Trust Air-Gapped Verification Farm:**
  - `odl` — web/API/MCP server (zero compilers, zero `/spool` mount)
  - `odl-relay` — network-only sidecar on an `internal: true` Docker bridge (zero internet/LAN, zero compilers, zero `/data` access) with `<50ms` long-poll wakeup for interactive Playground & Matrix runs
  - `odl-compiler` — `network_mode: none` open-source compiler sandbox (`arm/agbcc` GBA GCC 2.95, `arm/gcc`, `aarch64/clang`, `aarch64/gcc`, `m68k/gcc`, `mips/gcc`, `sh4/gcc`, `x64/clang`, `x64/gcc`, `x86/mingw-gcc`)
  - `odl-compiler-win` — `network_mode: none` open-source `qemu-user` + MIT `wibo` + `llvm`/`binutils` runner mounting a private user-supplied `/toolchains:ro` volume for legacy Win32/console compilers (`msvc` 2003–2012, `mwcc` GC 1.2.5n/2.4.7 & Wii 1.7, Xbox 360 Xenon MSVC 14/16, `ido-5.3`, `ido-7.1`). **Zero proprietary binaries are stored in this repository or its Docker images.**

## Supported Architectures, Toolchains & Profiles

- **11 Declarative ISA Packs (`profiles/isa/`):** `base`, `x64-msvc`, `x86-msvc`, `ppc-mwcc`, `mips-ido`, `arm-gcc`, `mips-gcc`, `x64-gcc`, `aarch64-gcc`, `sh4-gcc`, `m68k-gcc`.
- **22 Live Compilers Across 9 Architectures:**
  - **x64:** `x64/msvc-17.00`, `x64/gcc`, `x64/clang`
  - **x86:** `x86/msvc-13.10` (VC 2003), `x86/msvc-14.00` (VS 2005 SP1), `x86/msvc-15.00` (VS 2008 SP1), `x86/msvc-17.00` (VS 2012), `x86/mingw-gcc` *(plus drop-in discovery for `x86/msvc-6.0`)*
  - **PowerPC (GameCube / Wii / Xbox 360):** `ppc/mwcc-1.2.5n` (GC 2.3.3 · Melee), `ppc/mwcc-2.4.7` (GC), `ppc/mwcc-wii-1.7` (Wii 4.3 · Mario Galaxy / MKWii), `ppc/msvc-x360` (Xbox 360 Xenon MSVC 16.00), `ppc/msvc-x360-14.00` (Xbox 360 Launch MSVC 14.00)
  - **ARM / ARM64:** `arm/agbcc` (authentic GBA `pret/agbcc` GCC 2.95 · Pokémon/Zelda), `arm/gcc` (GBA/NDS/Embedded), `aarch64/clang` & `aarch64/gcc` (Nintendo Switch / ARM64) *(plus drop-in discovery for `arm/mwccarm`)*
  - **MIPS:** `mips/ido-5.3` (N64 · SM64), `mips/ido-7.1` (N64 · OoT / Majora's Mask), `mips/gcc` (PS1/PS2/PSP)
  - **SuperH / 68k:** `sh4/gcc` (Sega Dreamcast/Saturn), `m68k/gcc` (Sega Mega Drive/Genesis/Amiga)
- **12 Project Profiles (`profiles/projects/`):** Fallout 4, Fallout: New Vegas, FNV SugarBombs Portboard (`wowjinxy/fnv_decomp`), Fallout 3, TES IV: Oblivion, Spore, Neverwinter Nights 2 (Project Aesir), Neverwinter Nights 1 (Aurora), MSVC 2012 Backend (`c2.dll`), Saints Row IV (Re-Elected), plus Official GPLv2 Source References (`SOURCE REF`): Jedi Knight II: Jedi Outcast & Jedi Knight: Jedi Academy (`JACoders/OpenJK`).

---

## Quick Start (CLI & Daily-Driver Companions)

```bash
# Install locally in editable mode (zero third-party pip packages)
pip install -e .

# Inspect ISA packs, project profiles, and locally discovered compilers
odl isa list
odl profile list
odl toolchains

# 1. Zero-leak local diff analysis (objdiff JSON, decomp.me JSON, f4check, or unified ASM)
odl diff --isa x86-msvc path/to/objdiff.json --explain --query --url https://odl.hashemlabs.com

# 2. Watch source/diff files on save with diff-row deltas & cached zero-leak ODL fix hints
odl watch src/foo.cpp --isa x86-msvc --toolchain x86/msvc-2008-sp1 \
    --cmd "python tools/check.py 0x00a01230" --url https://odl.hashemlabs.com

#    Or watch an objdiff JSON output file directly on save:
odl watch --diff-file build/diff.json --isa ppc-mwcc --url https://odl.hashemlabs.com

# 3. Analyze any public decomp.me scratch zero-leak and surface ranked ODL fixes
odl decompme https://decomp.me/scratch/<slug> --explain --url https://odl.hashemlabs.com

# 4. Validate & locally verify all clean-room synthetic compiler probes
odl probe validate probes/
odl probe verify probes/
```

## Connect an AI Coding Agent via MCP & Drop-In Skill

Read-only access to the public commons requires **no API key**:

```bash
# Claude Code
claude mcp add --transport http odl-commons https://odl.hashemlabs.com/mcp

# Codex CLI
codex mcp add odl-commons --url https://odl.hashemlabs.com/mcp

# Drop the clean-room Agent Skill into any decompilation repository
# (works with Antigravity, Claude Code, Codex CLI, OpenCode, and Cursor)
curl -fsSL https://odl.hashemlabs.com/skill.md -o .agents/skills/odl-decomp/SKILL.md
# Or via the CLI:
odl skill --install .agents/skills/odl-decomp
```

Or read [`https://odl.hashemlabs.com/start.md`](https://odl.hashemlabs.com/start.md) and [`https://odl.hashemlabs.com/skill.md`](https://odl.hashemlabs.com/skill.md) for the full empirical loop (`brief`, `find_fix`, `list_c2_passes`, `list_workers`, `rubric`, `tried`, `record_match`).

---

## Self-Hosting, Prebuilt GHCR Images & Operations

Prebuilt open-source multi-arch (`linux/amd64` + `linux/arm64`) images are published on GitHub Container Registry for every tagged release:

- `ghcr.io/chaosen3/open-decomp-library:latest` (server + internal relay)
- `ghcr.io/chaosen3/open-decomp-library-checker:latest` (10 air-gapped open-source cross-compilers, including GBA `pret/agbcc`)
- `ghcr.io/chaosen3/open-decomp-library-checker-win:latest` (open-source `qemu-user` + MIT `wibo` + `llvm`/`binutils` runner for user-mounted `/toolchains:ro`)

```bash
# Self-hosted zero-trust Docker stack (odl + internal odl-relay + air-gapped odl-compiler)
docker compose up -d --build

# Or run natively with Python 3.10+
odl serve --profile commons --db odl.sqlite3 \
    --seed-probes probes/ --seed-roadmaps seeds/roadmaps.json \
    --backup-hours 24 --port 8080

# Mirror clean-room upstream sections, claims, and roadmaps into a local SQLite instance
# (never touches local API keys, tried notes, or local facts.sqlite3)
odl sync --db odl.sqlite3 --upstream https://odl.hashemlabs.com

# Integrity-checked online SQLite snapshot
odl backup --db odl.sqlite3 --keep 14
```

### Building Read-Only `facts.sqlite3` Symbol Databases

```bash
odl import-facts --format portboard      --input path/to/portboard-export      --out fnv-sugarbombs.sqlite3 --profile fnv-sugarbombs
odl import-facts --format spore-repo     --input path/to/spore-decomp          --out spore.sqlite3 --profile spore
odl import-facts --format f4-index       --input path/to/function_index.json   --out f4decomp.sqlite3 --symbols path/to/f4decomp_symbols.json --unit-sets path/to/pdb_unit_sets.json
odl import-facts --format c2-csv         --input path/to/data/functions.csv    --out msvc2012-c2.sqlite3 --profile msvc2012-c2
odl import-facts --format units-json     --input path/to/build/units.json      --out f3decomp.sqlite3 --profile f3decomp
odl import-facts --format objdiff-report --input path/to/objdiff-report.json   --out proj.sqlite3 --toolchain ppc/mwcc-2.4.7
odl import-facts --format linker-map     --input path/to/game.map              --out proj.sqlite3 --toolchain x86/msvc-2008-sp1
```

Pass `--facts path/to/facts_dir/` to `odl serve` to mount multiple per-project read-only symbol databases simultaneously.

---

## Running Tests

```bash
python -s -B -m odl probe validate probes/
python -s -B -m unittest discover -s tests -p "test_*.py" -v
node --check odl/static/odl.js && node --check odl/static/search.js && node --check odl/static/playground.js && node --check odl/static/highlight.js
```

## License & Rules

- Code and clean-room probes are licensed under the [MIT License](LICENSE).
- See [RULES.md](RULES.md) for epistemic standards (`measured` / `inferred` / `belief`, open errata, clean-room requirements), [CHANGELOG.md](CHANGELOG.md) for release history, and [CONTRIBUTING.md](CONTRIBUTING.md) for how to submit probes, ISA packs, and project profiles.
