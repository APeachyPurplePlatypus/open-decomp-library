## Summary

<!-- Briefly describe what this PR adds or fixes. -->

## Clean-Room & Zero-Leak Checklist

- [ ] **Zero copyrighted game material:** no game binary bytes, retail disassembly listings, decompiler pseudocode, `.pdb`/`.exe`/`.dll`/`.sqlite3` artifacts, or API keys/secrets anywhere in the diff.
- [ ] **Probes validated:** ran `python -m odl probe validate probes/` (and `odl prove` / `odl probe verify` where compilers are available).
- [ ] **Tests pass:** ran `python -m unittest discover -s tests -p "test_*.py" -v`.
- [ ] **Strict CSP preserved (if UI/JS changed):** zero inline `<script>` or `style=` attributes, and `node --check odl/static/*.js` passes cleanly.
