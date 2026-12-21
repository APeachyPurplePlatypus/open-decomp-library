# The Open Decompilation Library (`odl`)

An open, zero-dependency, compiler-verified knowledge base, local zero-leak diff matcher, read-only MCP server, symbol-facts explorer, and structured roadmap engine for matching decompilation across compilers, architectures, middleware, and projects.

- **Zero external runtime dependencies:** pure Python standard library (`3.10+`) + SQLite WAL + optional progressive-enhancement JS (strict CSP `script-src 'self'`, zero CDNs).
- **Copyright-safe by architecture:** binary bytes and disassembly listings never leave your machine. Local diff analyzers emit only fixed symptom/pattern vocabulary tokens and known library terms; symbol metadata lives in a separate read-only `facts.sqlite3` with atomic swap and instant takedown.
- **Clean-room synthetic compiler probes:** compiler & middleware quirks are proven with minimal self-contained A/B C/C++ snippets compiled directly against real toolchains (`msvc`, `gcc`, `clang`, `mwcc`, `ido`, or custom `command` templates) — no copyrighted binaries required.
- **Multi-ISA & multi-compiler:** declarative ISA packs (`base`, `x64-msvc`, `x86-msvc`, `ppc-mwcc`, `mips-ido`, `arm64-clang`), project archives (`commons`, `f4decomp`, `fnvdecomp`, `f3decomp`, `oblivion`, `spore`), native `objdiff` JSON + `f4check` + unified ASM diff parsing, Streamable HTTP `/mcp`, `/start.md`, and `/rubric`.

## Quick start (CLI & local zero-leak bridge)

```bash
# Install locally in editable mode (or run directly via `python -m odl`)
pip install -e .

# Inspect ISA packs, project archives, and locally discovered compilers
odl isa list
odl profile list
odl toolchains

# Validate & verify all clean-room synthetic probes against installed compilers
odl probe validate probes/
odl probe verify probes/

# Analyse a local objdiff JSON, f4check, or unified ASM diff (zero bytes leave your machine)
odl diff --isa x86-msvc path/to/objdiff.json --explain --query --url https://odl.hashemlabs.com

# Poll pending probes and post live compiler verification verdicts
ODL_CHECKER_KEY=<key> odl checker --url https://odl.hashemlabs.com --once
```

## Self-hosting, Mirroring & Operations

```bash
# One-command self-hosted Docker stack (includes automated 24h online SQLite backups)
docker compose up -d --build

# Or run natively with Python 3.10+
odl serve --profile commons --db odl.sqlite3 --seed-probes probes/ --seed-roadmaps seeds/roadmaps.json --backup-hours 24 --port 8080

# Mirror clean-room upstream updates from the central library into your local instance
# (idempotently merges new sections, claims, and roadmaps; never touches local API keys, tried notes, or local facts.sqlite3)
odl sync --db odl.sqlite3 --upstream https://odl.hashemlabs.com

# Take an on-demand integrity-checked online SQLite snapshot
odl backup --db odl.sqlite3 --keep 14
```

## Symbol Facts & Live Roadmap Sync

```bash
# Build a read-only facts.sqlite3 from any supported source:
odl import-facts --format spore-repo     --input path/to/spore-decomp          --out facts.sqlite3 --profile spore
odl import-facts --format units-json     --input path/to/build/units.json      --out facts.sqlite3 --profile f3decomp
odl import-facts --format objdiff-report --input path/to/objdiff-report.json   --out facts.sqlite3 --toolchain ppc/mwcc-2.4.7
odl import-facts --format linker-map     --input path/to/game.map              --out facts.sqlite3 --toolchain x86/msvc-2008-sp1

# Sync roadmap progress from a decomp repo's `// @ 0x...` annotations or an objdiff JSON report
odl sync-roadmaps --source path/to/spore-decomp --db odl.sqlite3
# Or push progress to a running server via API key:
ODL_API_KEY=<key> odl sync-roadmaps --source path/to/objdiff-report.json --url https://odl.hashemlabs.com

# Clean-room read-only distiller from legacy f4decomp board SQLite -> odl.bundle.v1 JSON
odl distill-board --board-db path/to/board.sqlite3 --out f4_bundle.json
```

## Syndication & Agent Bootstrap

- **Live Commons:** `https://odl.hashemlabs.com` (`/mcp`, `/start.md`, `/search`, `/facts`, `/roadmaps`, `/rubric`).
- **Atom Feeds:** `/feed.xml` (all library activity) and `/section/<slug>/feed.xml` (per-compiler or per-middleware updates).
- **Clean-room Sync Bundle:** `GET /export/bundle.json` (`odl.bundle.v1`).

## Running tests

```bash
python -s -B -m unittest discover -s tests -p "test_*.py" -v
```
