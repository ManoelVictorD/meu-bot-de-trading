#!/usr/bin/env python3
"""perf_budget.py — onda 12 (16/12/2026, piso A86): orçamento de bytes
(scripts/perf-budget.json). Budget = medido na elevação +15% (ratchet);
estouro = exit 1. Performance budget real no CI, não menção."""
import json, pathlib, sys
RAIZ = pathlib.Path(__file__).resolve().parent.parent
def bytes_de(p):
    if p.is_file():
        return p.stat().st_size
    return sum(bytes_de(f) for f in p.rglob("*") if f.is_file() and not {"node_modules", "coverage", "dist", "__pycache__"} & set(f.parts))
def main():
    cfg = json.loads((RAIZ / "scripts" / "perf-budget.json").read_text(encoding="utf-8"))
    total = 0
    for rel in cfg["paths"]:
        b = bytes_de(RAIZ / rel)
        print(f"{rel}: {b} bytes")
        total += b
    print(f"total {total} bytes; budget {cfg['maxBytes']} bytes ({cfg['nota']})")
    if total > cfg["maxBytes"]:
        print("PERF BUDGET ESTOURADO", file=sys.stderr)
        return 1
    print("OK: dentro do orçamento de performance.")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
