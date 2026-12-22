# Community Launch Announcement Drafts (ODL `v0.5.0`)

> **Note:** These drafts are ready for human posting on Discord (`decomp.me`, `f4decomp`, `zeldaret`, `pret`, `decomp.dev`), GitHub Discussions, or X. Strictly zero game bytes or proprietary binaries are hosted or referenced.

---

## Short Discord Post (decomp.me / f4decomp / zeldaret / pret)

Hey folks — I've been building **The Open Decompilation Library (`odl`)**, an open-source, zero-dependency, clean-room companion for matching decompilation across PC and console toolchains:

- **Live Commons:** https://odl.hashemlabs.com
- **GitHub (MIT):** https://github.com/chaosen3/open-decomp-library
- **PyPI (`0` runtime deps):** `pip install open-decomp-library`

**What it does (strictly clean-room & zero-leak — target assembly never leaves your machine):**
1. **250+ Compiler-Verified Quirk Probes** running on an air-gapped **26-compiler farm** (MSVC 2003–2012 x86/x64, Xbox 360 Xenon MSVC 14/16, CodeWarrior GC 1.2.5n/2.4.7 & Wii 1.7, SGI IDO 5.3/6.2/7.1, GBA `pret/agbcc` & `old_agbcc`, AArch64 Clang/GCC, MIPS/ARM/PPC/SH-4/M68k/x86/x64 GCC/Clang).
2. **Interactive A/B Playground, Multi-Compiler Matrix & Browser Zero-Leak Flag Bisector** (`/playground?mode=bisect`) + CLI `odl bisect` & `odl fingerprint` — compiles clean-room snippets on the farm, scores your local target ASM strictly locally (`0 bytes uploaded`), and finds minimal matching compiler flags.
3. **Multi-Compiler Backend Pass Atlas** (`/passes`) mapping quirks to 37 backend passes across MSVC `c2.dll` (linked to MS-PDB symbols), Xenon, MWCC, SGI IDO, `agbcc`, and GCC/LLVM.
4. **Cross-Project Symbol Twins (`/facts/twins`) & Cross-Game Struct Layout Diff (`/facts/types/diff`)** — aligns shared Gamebryo, Havok, Scaleform, Dolphin SDK, JSystem, N64 `libultra`, GBA `m4a`/`agbcc`, and Switch `sead::`/`nn::` symbols across 25 mounted PC & console projects (~1.64M functions), plus recursive base-class flattening, enum tables, and clean-room `static_assert` C++ skeleton header generation (`odl header`).
5. **Drop-in MCP & CLI Companion (`odl watch`, `odl decompme`, `odl diff`, `odl prove`):** works directly with Claude Code (`claude mcp add --transport http odl-commons https://odl.hashemlabs.com/mcp`), Codex CLI, OpenCode, Ghidra, IDA, and `objdiff` — no API key needed for reads.

Feedback, new compiler probes (`odl prove`), and self-hosted mirror feedback are super welcome!

---

## Short X / GitHub Release Summary

Just shipped **The Open Decompilation Library (`odl` v0.5.0)** — an open, zero-dependency companion for matching decompilation across PC & console compilers:

- 250+ compiler-verified quirks on a 26-compiler air-gapped farm (MSVC 2003–2012, Xenon, MWCC GC/Wii, SGI IDO, GBA `agbcc`, Switch AArch64 Clang, SH-4, M68k)
- Zero-leak local diff analyzer, compiler fingerprinter & automated flag bisector (CLI + browser — 0 target ASM bytes uploaded)
- Cross-game PDB TPI struct layout diff, inheritance flattener, enum tables & `static_assert` C++ header generator
- Cross-project twins across 25 PC & console symbol atlases (Fallout, Oblivion, Spore, Saints Row IV, Melee, Zelda TP/TWW/TMC/BotW, Odyssey, Paper Mario, SF64, Pokémon Emerald/FireRed/HeartGold)
- Stateless HTTP MCP (`/mcp`) + OpenAPI 3.1 (`/openapi.json`) + `pip install open-decomp-library`

Live: https://odl.hashemlabs.com
Code: https://github.com/chaosen3/open-decomp-library
