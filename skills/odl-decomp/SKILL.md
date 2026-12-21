---
name: odl-decomp
description: Use The Open Decompilation Library (https://odl.hashemlabs.com) during any matching decompilation task to look up compiler-verified quirks, backend compiler passes, symbol provenance, and build flags via zero-leak local analysis (`odl diff`, `odl watch`, `odl decompme`, `odl fingerprint`, `odl prove`) and Streamable HTTP MCP (`/mcp`), and close the loop with `applied`, `record_match`, `tried`, or clean-room synthetic compiler probes.
---

# The Open Decompilation Library (`odl`) — Matching Decompilation Workflow

Use this skill whenever you are diagnosing an assembly mismatch, fingerprinting compiler versions/flags, inspecting backend compiler passes, checking cross-project symbol twins, or contributing a newly discovered compiler quirk during a matching-decompilation session.

## Non-Negotiable Clean-Room & Zero-Leak Rule

- **NEVER** send copyrighted game binary bytes, hex dumps, retail disassembly listings, decompiler pseudocode, or API keys/tokens to ODL (neither via MCP tools, HTTP API, nor web forms).
- **ALWAYS** analyze diffs and fingerprint target assembly **locally** with `odl diff`, `odl watch`, `odl decompme`, `odl fingerprint`, the browser `/search` analyzer, or the `/playground` browser-local Target Fingerprinter. Zero target assembly bytes ever cross the wire.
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
6. **Cross-project middleware twins:** call `facts_twins(query="NiNode", min_projects=2)` or `facts_twins(query="J3DMaterial", min_projects=2)` or open `https://odl.hashemlabs.com/facts/twins` to align identical Gamebryo, Havok, Scaleform, Creation Engine, Dolphin SDK, or Nintendo JSystem methods across 9 mounted PC & console projects (`496,840` functions).

### Mounted Symbol Projects & Project Shelves (`15` Profiles, `9` Mounted Facts DBs)

| Project ID | Target | Default ISA | Primary Toolchain(s) |
| --- | --- | --- | --- |
| `f4decomp` | Fallout 4 (1.10.163) | `x64-msvc` | `x64/msvc-17.00` (262k fns) |
| `fnvdecomp` | Fallout: New Vegas (1.4.0.525) | `x86-msvc` | `x86/msvc-2008-sp1` (68k fns) |
| `fnv-sugarbombs` | FNV SugarBombs Portboard (Win32 Link) | `x86-msvc` | `x86/msvc-2008-sp1` (24k fns, CC0) |
| `f3decomp` | Fallout 3 (1.7.0.3) | `x86-msvc` | `x86/msvc-2005` (63k fns) |
| `spore` | Spore (2008 Win32) | `x86-msvc` | `x86/msvc-2008-sp1`, `x86/msvc-2003` (17k fns) |
| `msvc2012-c2` | MSVC 2012 Backend (`c2.dll`) | `x86-msvc` | `x86/msvc-17.00` (10k MS-PDB fns) |
| `melee` | Super Smash Bros. Melee (GALE01) | `ppc-mwcc` | `ppc/mwcc-1.2.5n` (19.8k fns, `dtk`) |
| `zeldaret-tp` | Zelda: Twilight Princess (GZ2E01) | `ppc-mwcc` | `ppc/mwcc-2.4.7` (16.4k fns, `dtk`) |
| `zeldaret-tww` | Zelda: The Wind Waker (GZLE01) | `ppc-mwcc` | `ppc/mwcc-2.4.7` (13.8k fns, `dtk`) |
| `oblivion` | TES IV: Oblivion (1.2.0416) | `x86-msvc` | `x86/msvc-2003` |
| `nwn2-aesir` | Neverwinter Nights 2 (GoG 1.23) | `x86-msvc` | `x86/msvc-2005`, `x86/msvc-2003`, `x86/mingw-gcc` |
| `nwn1` | Neverwinter Nights 1 (Diamond 1.69) | `x86-msvc` | `x86/msvc-6.0`, `x86/msvc-2003` |
| `saints-row-4` | Saints Row IV (Re-Elected x64) | `x64-msvc` | `x64/msvc` |
| `jedi-outcast` | Jedi Knight II: Jedi Outcast (1.04, Official GPLv2 Ref) | `x86-msvc` | `x86/msvc-6.0` |
| `jedi-academy` | Jedi Knight: Jedi Academy (1.01, Official GPLv2 Ref) | `x86-msvc` | `x86/msvc-2003` (VC 7.0 SP/MP, VC 7.1 Xbox) |

Live air-gapped compilers (`26` total across `9` architectures): `x64/msvc-17.00`, `x64/gcc`, `x64/clang`, `x86/msvc-13.10`/`14.00`/`15.00`/`17.00`, `x86/mingw-gcc`, `x86/gcc`, `ppc/mwcc-1.2.5n`/`2.4.7`/`wii-1.7`, `ppc/gcc`, `ppc/msvc-x360`/`14.00`, `mips/ido-5.3`/`6.2`/`7.1`, `mips/gcc`, `arm/agbcc`, `arm/old-agbcc`, `arm/gcc`, `aarch64/clang`, `aarch64/gcc`, `sh4/gcc`, `m68k/gcc`.

---

## Step 2 — Match Diffs & Fingerprint Locally (Zero Bytes Leave Your Machine)

Install via `pip install open-decomp-library` (zero external dependencies) and run locally:

```bash
# Single-shot zero-leak diff analysis + ranked verified fixes
odl diff --isa x64-msvc --toolchain x64/msvc-17.00 path/to/diff.txt --explain --query --url https://odl.hashemlabs.com

# Zero-leak compiler & flag fingerprinter (0 target ASM bytes uploaded!)
odl fingerprint snippet.cpp --target target.asm --suite x86-msvc --show-diff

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
