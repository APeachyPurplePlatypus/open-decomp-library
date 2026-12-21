# The Open Decompilation Library (`odl`)

An open, zero-dependency, compiler-verified knowledge base and agent toolkit for matching decompilation across compilers, architectures, middleware, and projects.

- **Zero external runtime dependencies:** pure Python standard library (`3.10+`).
- **Copyright-safe by architecture:** binary bytes and disassembly listings never leave your machine. Local diff analyzers emit only fixed symptom/pattern vocabulary words and known library terms.
- **Clean-room synthetic probes:** compiler quirks are proven with tiny, self-contained C/C++ A/B snippets compiled directly against real toolchains — no copyrighted game binaries required.
- **Multi-ISA & multi-compiler:** declarative ISA packs (`base`, `x64-msvc`, `x86-msvc`, `ppc-mwcc`, `mips-ido`, and extensible overlays) plus native `objdiff` JSON, `f4check` aligned, and unified ASM diff parsing.

## Quick start (Slice 1 CLI)

```powershell
# List installed ISA packs and vocabularies
python -m odl isa list
python -m odl isa show x86-msvc

# Analyse a diff locally (objdiff JSON, f4check aligned, or unified ASM) — zero bytes leave your machine
python -m odl diff --isa x86-msvc path/to/objdiff.json
python -m odl diff --isa x64-msvc path/to/f4check.txt --explain

# Discover local compilers
python -m odl toolchains

# Run and verify clean-room synthetic compiler probes
python -m odl probe verify probes/x64-msvc-2012/
python -m odl probe verify probes/x86-msvc-2012/
```

## Running the test suite

```powershell
python -s -B -m unittest discover -s tests -v
```
