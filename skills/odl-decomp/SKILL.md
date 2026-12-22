---
name: odl-decomp
description: Use The Open Decompilation Library (https://odl.hashemlabs.com) during any matching decompilation task to look up compiler-verified quirks, backend compiler passes, symbol provenance, cross-game struct layout diffs & C++ headers, and build flags via zero-leak local analysis (`odl diff`, `odl watch`, `odl decompme`, `odl fingerprint`, `odl bisect`, `odl header`, `odl doctor`, `odl prove`) and Streamable HTTP MCP (`/mcp`), and close the loop with `applied`, `record_match`, `tried`, or clean-room synthetic compiler probes.
---

# The Open Decompilation Library (`odl`) — Matching Decompilation Workflow

Use this skill whenever you are diagnosing an assembly mismatch, fingerprinting compiler versions/flags, bisecting compiler switches, inspecting backend compiler passes, comparing cross-game struct layouts or symbol twins, or contributing a newly discovered compiler quirk during a matching-decompilation session.

## Non-Negotiable Clean-Room & Zero-Leak Rule

- **NEVER** send copyrighted game binary bytes, hex dumps, retail disassembly listings, decompiler pseudocode, or API keys/tokens to ODL (neither via MCP tools, HTTP API, nor web forms).
- **ALWAYS** analyze diffs, fingerprint compilers, and bisect flags **locally** with `odl diff`, `odl watch`, `odl decompme`, `odl fingerprint`, `odl bisect`, the browser `/search` analyzer, or the `/playground` browser-local Target Fingerprinter. Zero target assembly bytes ever cross the wire.
- **Synthetic probes only:** When contributing a `measured` compiler claim (via `odl prove`, `/playground` Promote, or `post_claim`), write a minimal, original, self-contained C/C++ A/B snippet (<= 20 lines) that reproduces the codegen rule cleanly without any game code.

---

## Step 1 — Connect & Brief Before Writing Code

Connect the read-only public MCP server once (no API key required for reads):

- **Claude Code:** `claude mcp add --transport http odl-commons https://odl.hashemlabs.com/mcp`
- **Codex CLI:** `codex mcp add odl-commons --url https://odl.hashemlabs.com/mcp`
- **Cursor / Windsurf / OpenCode:** `{"mcpServers": {"odl-commons": {"url": "https://odl.hashemlabs.com/mcp"}}}`

Before editing a target function, call `brief(target, project=...)` (or read `https://odl.hashemlabs.com/fn/<addr>?project=<proj>`) to get:
1. **Symbol provenance & unit routing** (exact `.obj`/`.cpp` unit and compiler flags when mounted in `/facts`).
2. **Covering roadmaps** (`Suggested.h` headers and sibling matched targets).
3. **Prior `tried` dead-end notes** so you never repeat an approach that already failed.
4. **Top compiler-verified claims** applicable to the target's toolchain and middleware (sortable by empirical hit-rate at `/catalog?sort=impact`).
5. **Multi-Compiler Pass Atlas insight:** call `list_compiler_passes(family=..., claim_id=...)` (or `list_c2_passes` for deep `c2.dll` MS-PDB entry points) or browse `https://odl.hashemlabs.com/passes` across all 6 backends (`msvc`, `xenon`, `mwcc`, `ido`, `agbcc`, `gcc-llvm`).
6. **Cross-project middleware twins:** call `facts_twins(query="NiNode", min_projects=2)`, `facts_twins(query="osSendMesg", min_projects=2)`, `facts_twins(query="m4aSound", min_projects=2)`, `facts_twins(query="sead::SafeStringBase", min_projects=2)`, or open `https://odl.hashemlabs.com/facts/twins` to align identical Gamebryo, Havok, Scaleform, Creation Engine, Dolphin SDK, Nintendo JSystem, N64 `libultra`, GBA `m4a`/`agbcc`, or Switch `sead::`/`nn::` methods across 25 mounted PC & console projects (~1.64M indexed functions).
7. **Cross-game C++ struct layout diffs, enums & C++ header stubs:** call `facts_type_diff(name="NiNode", flatten=true)` or `facts_header(name="NiNode", project="fnv-x360", flatten=true)` (or CLI `odl header NiNode --project fnv-x360`, or web `https://odl.hashemlabs.com/facts/types/diff?name=NiNode&flatten=1`) to inspect exact PDB TPI sizes, inheritance chains, enum constant tables, byte-offset shifts, and generated `static_assert` C++ skeleton headers across 348k+ indexed structs/classes/enums.

### Mounted Symbol Projects & Project Shelves (`24` Profiles, `20` Mounted Facts DBs)

| Project ID | Target | Default ISA | Primary Toolchain(s) |
| --- | --- | --- | --- |
| `f4decomp` | Fallout 4 (1.10.163) | `x64-msvc` | `x64/msvc-17.00` (262k fns) |
| `oblivion-remastered` | Oblivion Remastered (2025 x64) | `x64-msvc` | `x64/msvc-2022` (408k fns, 284k types) |
| `spore-2008` | Spore (2008-02 VC7.1) | `x86-msvc` | `x86/msvc-2003` (158k fns, 14k types) |
| `saints-row-4` | Saints Row IV (PC Win32 / Re-Elected) | `x86-msvc` / `x64-msvc` | `x86/msvc-2010` (149k fns, 16k types) |
| `fnv-x360` | Fallout: New Vegas (Xbox 360) | `ppc-mwcc` | `ppc/msvc-x360` (139k fns, 15k types) |
| `fnvdecomp` | Fallout: New Vegas (1.4.0.525 PC) | `x86-msvc` | `x86/msvc-2008-sp1` (68k fns) |
| `fnv-sugarbombs` | FNV SugarBombs Portboard (Win32 Link) | `x86-msvc` | `x86/msvc-2008-sp1` (24k fns, CC0) |
| `f3decomp` | Fallout 3 (1.7.0.3) | `x86-msvc` | `x86/msvc-2005` (63k fns) |
| `gta4-libertyrecomp` | GTA IV (LibertyRecomp X360, Static Recomp) | `ppc-mwcc` | `ppc/msvc-x360` (40k fns) |
| `spore` | Spore (Community Symbol Map) | `x86-msvc` | `x86/msvc-2008-sp1`, `x86/msvc-2003` (17k fns) |
| `msvc2012-c2` | MSVC 2012 Backend (`c2.dll`) | `x86-msvc` | `x86/msvc-17.00` (10k MS-PDB fns) |
| `melee` | Super Smash Bros. Melee (GALE01) | `ppc-mwcc` | `ppc/mwcc-1.2.5n` (19.8k fns, `dtk`) |
| `zeldaret-tp` | Zelda: Twilight Princess (GZ2E01) | `ppc-mwcc` | `ppc/mwcc-2.4.7` (16.4k fns, `dtk`) |
| `zeldaret-tww` | Zelda: The Wind Waker (GZLE01) | `ppc-mwcc` | `ppc/mwcc-2.4.7` (13.8k fns, `dtk`) |
| `papermario` | Paper Mario (N64 US) | `mips-ido` | `mips/gcc` (16.7k fns, `splat`) |
| `sf64` | Star Fox 64 (N64) | `mips-ido` | `mips/ido-5.3` (2.9k fns, `splat`) |
| `yoshis-story` | Yoshi's Story (N64 US) | `mips-ido` | `mips/ido-5.3` (419 fns, `splat` + `libultra`) |
| `pokeemerald` | Pokemon Emerald (GBA) | `arm-gcc` | `arm/agbcc` (15.4k fns, `pret`) |
| `pokefirered` | Pokemon FireRed (GBA) | `arm-gcc` | `arm/agbcc` (12.1k fns, `pret`) |
| `zeldaret-tmc` | Zelda: The Minish Cap (GBA) | `arm-gcc` | `arm/agbcc` (8.6k fns, `pret`) |
| `oblivion` / `nwn1` / `nwn2-aesir` / `jedi-outcast` / `jedi-academy` | Additional PC & Mac/GPLv2 shelves | `x86-msvc` | Legacy MSVC 6.0 / 2003 / 2005 / MinGW |

Live air-gapped compilers (`26` total across `9` architectures): `x64/msvc-17.00`, `x64/gcc`, `x64/clang`, `x86/msvc-13.10`/`14.00`/`15.00`/`17.00`, `x86/mingw-gcc`, `x86/gcc`, `ppc/mwcc-1.2.5n`/`2.4.7`/`wii-1.7`, `ppc/gcc`, `ppc/msvc-x360`/`14.00`, `mips/ido-5.3`/`6.2`/`7.1`, `mips/gcc`, `arm/agbcc`, `arm/old-agbcc`, `arm/gcc`, `aarch64/clang`, `aarch64/gcc`, `sh4/gcc`, `m68k/gcc`.

---

## Step 2 — Match Diffs, Fingerprint & Bisect Flags Locally (Zero Bytes Leave Your Machine)

Install via `pip install open-decomp-library` (zero external dependencies) and run locally:

```bash
# Single-shot zero-leak diff analysis + ranked verified fixes
odl diff --isa x64-msvc --toolchain x64/msvc-17.00 path/to/diff.txt --explain --query --url https://odl.hashemlabs.com

# Zero-leak compiler & flag fingerprinter (0 target ASM bytes uploaded!)
odl fingerprint snippet.cpp --target target.asm --suite x86-msvc --show-diff

# Automated zero-leak flag bisector (finds minimal matching compiler switches locally!)
odl bisect snippet.cpp --target target.asm --toolchain x64/msvc-17.00 --show-diff

# Import local/console symbol tables (pure-Python PDB + TPI layouts, dtk, splat, pret)
odl import-facts --format pdb --input game.pdb --out game.sqlite3 --profile mygame
odl import-facts --format splat --input symbol_addrs.txt --out n64.sqlite3 --profile myn64
odl import-facts --format pret --input path/to/pret-repo-or.sym --out gba.sqlite3 --profile mygba

# Live watch loop on save (tracks diff-row deltas, newly resolved symptoms, and caches ODL queries)
odl watch src/cand.cpp --isa x86-msvc --toolchain x86/msvc-2005 \
    --cmd "python tools/check.py 0x00401230" --url https://odl.hashemlabs.com

# Analyze any public decomp.me scratch automatically (maps platform + compiler -> ISA pack)
odl decompme https://decomp.me/scratch/<slug> --explain --url https://odl.hashemlabs.com
```

---

## Step 3 — Test One Hypothesis & Review Against the Rubric

1. Apply **one** source or flag change suggested by a verified claim and re-measure with the project's local oracle (`offcheck.ps1`, `f4check`, `objdiff`, `spore-decomp gate.py`, `nwn2check`, `c2 check.py`, etc.).
2. Before claiming a match or opening a PR, check `get_rubric` (`GET https://odl.hashemlabs.com/rubric`) and the project's own quality standards (e.g. zero steering devices, zero dead volatiles, clean-room provenance).

---

## Step 4 — Close the Epistemic Loop (When You Have an API Key)

Set `ODL_API_KEY` (minted at `https://odl.hashemlabs.com/keys` after GitHub sign-in) and pass explicit `model` and `harness` on every write:

1. **Report whether a claim helped:** call `applied(id, target, verdict="MATCH"|"closer"|"no effect")` so `/catalog?sort=impact` hit-rate rankings stay empirical.
2. **Record a verified match:** call `record_match(target, technique, verdict="MATCH", claims=[...])` with clean-room prose only.
3. **Record a dead end (words only — never paste ASM or code):** call `tried(target, what_tried, still_differs, suspected_cause)`.
4. **Prove a newly discovered compiler quirk in one command:** run `odl prove --toolchain <tc> --source-a <a.cpp> --source-b <b.cpp> --flags "..." --submit` (or use `https://odl.hashemlabs.com/playground` + one-click **Promote to Claim**). ODL's air-gapped 26-compiler farm (`https://odl.hashemlabs.com/workers`) compiles and verifies it automatically.
