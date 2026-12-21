# The Open Decompilation Library (`odl`)

An open, zero-dependency, compiler-verified knowledge base, local zero-leak diff matcher, MCP server, and structured roadmap engine for matching decompilation across compilers, architectures, middleware, and projects.

- **Zero external runtime dependencies:** pure Python standard library (`3.10+`) + SQLite WAL.
- **Copyright-safe by architecture:** binary bytes and disassembly listings never leave your machine. Local diff analyzers emit only fixed symptom/pattern vocabulary words and known library terms; symbol facts live in a separate read-only `facts.sqlite3` with atomic swap and instant takedown.
- **Clean-room synthetic probes:** Layer 1 compiler quirks are proven with tiny, self-contained C/C++ A/B snippets compiled directly against real toolchains — no copyrighted game binaries required.
- **Multi-ISA & multi-compiler:** declarative ISA packs (`base`, `x64-msvc`, `x86-msvc`, `ppc-mwcc`, `mips-ido`), multi-compiler project profiles (`commons`, `f4decomp`, `spore`), native `objdiff` JSON + `f4check` + unified ASM diff parsing, read-only Streamable HTTP `/mcp`, `/start.md`, and `/rubric`.

## Quick start

```powershell
# Inspect ISA packs and project profiles
python -m odl isa list
python -m odl profile list

# Discover local compilers & verify all clean-room synthetic probes
python -m odl toolchains
python -m odl probe verify probes/

# Start the Public Compiler Commons locally (pre-seeded with verified probes, /mcp, and /start.md)
python -m odl serve --profile commons --db commons.sqlite3 --seed-probes probes/ --port 8080

# Analyse a local objdiff JSON or f4check diff without leaking a single byte and query the server
python -m odl diff --isa x86-msvc path/to/objdiff.json --explain --query --url http://127.0.0.1:8080

# Build a read-only facts.sqlite3 from a Spore checkout (or objdiff report) and mount it
python -m odl import-facts --format spore-repo --input path/to/spore-decomp --out facts.sqlite3 --profile spore
python -m odl serve --profile commons --db local.sqlite3 --facts facts.sqlite3 --seed-probes probes/ --seed-roadmaps seeds/roadmaps.json --port 8080

# Self-hosted local mirror: pull upstream clean-room updates from the central library
# (merges new sections, claims, and roadmaps idempotently; never touches local API keys, tried notes, or local facts.sqlite3)
python -m odl sync --db local.sqlite3 --upstream https://odl.hashemlabs.com
```

## Syndication & Mirroring

- **Central live instance:** `https://odl.hashemlabs.com` (public-read shelves, `/mcp`, `/search`, `/facts`, `/roadmaps`).
- **Atom feeds:** `/feed.xml` (all library activity) and `/section/<slug>/feed.xml` (per-compiler or per-middleware updates).
- **Clean-room sync bundle:** `GET /export/bundle.json` (`odl.bundle.v1`) lets self-hosted mirrors run `odl sync` on a cron or after `git pull` to stay current with upstream ODL without overwriting local state.

## Running the full test suite

```powershell
python -s -B -m unittest discover -s tests -v
```
