#!/usr/bin/env python3
"""mutation_check.py — elevação onda 12 (16/12/2026, piso A83): mutação
dirigida nos módulos críticos. Cada mutant nomeado é aplicado numa cópia
temporária do repo e a suíte alvo tem que matá-lo (falhar). Mutant vivo
= teste fraco = exit 1. Break = 100% dos mutantes dirigidos mortos;
ampliar a lista é a próxima subida do ratchet (meta na matriz)."""
import os, pathlib, shutil, subprocess, sys, tempfile
RAIZ = pathlib.Path(__file__).resolve().parent.parent
CONFIG = {
  "thresholds": {
    "break": 100
  },
  "mutants": [
    [
      "strategy.py",
      "if pred_price > current_price and current_price > ema_recent:",
      "if pred_price < current_price and current_price > ema_recent:",
      "sinal de compra invertido"
    ],
    [
      "strategy.py",
      "return entry_price * (1 - stop_loss_pct)",
      "return entry_price * (1 + stop_loss_pct)",
      "stop loss acima da entrada"
    ],
    [
      "strategy.py",
      "raw_quantity = risk_amount / (current_price * stop_loss_pct)",
      "raw_quantity = risk_amount / current_price",
      "quantidade sem dividir pelo stop (risco estourado)"
    ]
  ],
  "test_args": [
    "tests/test_strategy.py"
  ],
  "pythonpath": None
}
def main():
    vivos = 0
    for arquivo, original, mutado, descricao in CONFIG["mutants"]:
        with tempfile.TemporaryDirectory(prefix="onda12-mut-") as tmp:
            destino = pathlib.Path(tmp) / "repo"
            shutil.copytree(RAIZ, destino, ignore=shutil.ignore_patterns(
                ".git", "__pycache__", ".venv", "coverage", "node_modules", ".pytest_cache", ".coverage"))
            alvo = destino / arquivo
            fonte = alvo.read_text(encoding="utf-8")
            if original not in fonte:
                print(f"ERRO: trecho do mutant não encontrado em {arquivo}: {original}", file=sys.stderr)
                return 2
            alvo.write_text(fonte.replace(original, mutado, 1), encoding="utf-8")
            env = dict(os.environ)
            if CONFIG.get("pythonpath"):
                env["PYTHONPATH"] = str(destino / CONFIG["pythonpath"])
            proc = subprocess.run([sys.executable, "-m", "pytest", *CONFIG["test_args"], "-q"],
                                  cwd=destino, env=env, capture_output=True, text=True, timeout=300)
            morto = proc.returncode != 0
            print(f"{'MORTO' if morto else 'VIVO '} — {descricao}")
            if not morto:
                vivos += 1
    total = len(CONFIG["mutants"])
    score = (total - vivos) / total * 100
    print(f"mutation score dirigido: {score:.1f}% (break {CONFIG['thresholds']['break']}%)")
    if score < CONFIG["thresholds"]["break"]:
        print(f"FALHA: {vivos} mutant(s) vivo(s).", file=sys.stderr)
        return 1
    print(f"OK: {total}/{total} mutantes mortos.")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
