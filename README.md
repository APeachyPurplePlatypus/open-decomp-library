# The Open Decompilation Library (`odl`)

An open, zero-dependency, compiler-verified knowledge base, local zero-leak diff matcher, MCP server, and Tau Ceti-style roadmap engine for matching decompilation across compilers, architectures, middleware, and projects.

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

# Build a read-only facts.sqlite3 for a Spore or objdiff project shelf
python -m odl import-facts --format spore-names --input symbols/names.txt --out facts.sqlite3 --profile spore
python -m odl serve --profile spore --db spore.sqlite3 --facts facts.sqlite3 --port 8081
```

## Running the full test suite

```powershell
python -s -B -m unittest discover -s tests -v
```
