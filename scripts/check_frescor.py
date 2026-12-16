#!/usr/bin/env python3
"""check_frescor.py — onda 12 (16/12/2026, piso A87): dado/fonte com
validade vencida falha aqui mesmo sem push (workflow frescor-dados.yml
semanal). atualizado_em + validadeDias < hoje = re-revisar a fonte."""
import datetime, json, pathlib, sys
RAIZ = pathlib.Path(__file__).resolve().parent.parent
def main():
    cfg = json.loads((RAIZ / "scripts" / "frescor-dados.json").read_text(encoding="utf-8"))
    falhas = 0
    hoje = datetime.date.today()
    for item in cfg["itens"]:
        atualizado = datetime.date.fromisoformat(item["atualizado_em"])
        idade = (hoje - atualizado).days
        print(f"{item['nome']}: atualizado_em={item['atualizado_em']} idade={idade}d (validade {item['validadeDias']}d) fonte={item['fonte']}")
        if not (0 <= idade <= item["validadeDias"]):
            falhas += 1
        contem = item.get("contemEm")
        if contem:
            texto = (RAIZ / contem["arquivo"]).read_text(encoding="utf-8")
            if contem["trecho"] not in texto:
                print(f"FRESCOR: trecho esperado ausente em {contem['arquivo']}: {contem['trecho']}", file=sys.stderr)
                falhas += 1
    if falhas:
        print("FRESCOR VENCIDO: re-revisar fonte/dado.", file=sys.stderr)
        return 1
    print("OK: fontes/dados dentro da validade de revisão.")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
