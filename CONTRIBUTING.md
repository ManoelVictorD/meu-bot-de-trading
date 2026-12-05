# Contribuindo — meu-bot-de-trading

Obrigado por querer contribuir. Este é um projeto pequeno e com dinheiro
real no horizonte — por isso o bar é alto e as regras abaixo não são
opcionais. Leia `docs/architecture.md` antes de mexer na estratégia, no
modelo ou na exchange.

## O que precisa saber antes

- **Nunca opere com dinheiro real sem ler o README e o runbook**
  (`docs/runbook-chaves.md`). O bot nasce em `DRY_RUN` + testnet por
  um motivo.
- **Nunca commite segredos.** Chaves da Binance e tokens vivem só no
  `.env` (que está no `.gitignore`). Se uma chave vazar num commit, ela
  está comprometida para sempre — é preciso revogá-la, não apagar o
  commit (ver o runbook, §4).
- O modelo LSTM **não** é versionado no Git: ele vive no registro do
  MLflow (ver `model_registry.py`). Não commite `.h5`, `.keras`,
  `mlruns/` nem `*.sqlite3` — todos estão no `.gitignore`.
- Todo timestamp é **UTC em milissegundos** (ver `time_utils.py` e
  `docs/architecture.md` §4.6). Não introduza datetime naive nem
  horário local.

## Ambiente de desenvolvimento

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install pytest bandit        # ferramentas de teste/análise
cp .env.example .env             # preencher só para rodar o bot
```

> O `requirements.txt` inclui o TensorFlow (~600 MB). Para rodar só os
> testes de lógica (`strategy`, `utils`, `time_utils`, `pipeline`,
> `model_registry`), basta a biblioteca padrão — esses módulos foram
> desenhados para não importar dependências pesadas.

## Testes

```bash
python -m pytest tests/ -q        # todos os testes
python -m pytest tests/test_strategy.py -v   # um arquivo
```

- **Todo comportamento novo vem com teste.** Funções puras (estratégia,
  tempo, fila/cache, resolução do modelo) são testáveis sem rede, sem
  exchange e sem TensorFlow — use essa propriedade.
- Não quebre os testes existentes. Se um teste precisa mudar, o motivo
  vai no commit (e, se for mudança de comportamento, no CHANGELOG).
- Cobertura mínima esperada: a lógica de decisão (sinal, sizing, stop,
  alvo), a redação de segredos, a disciplina de tempo e a fila/cache.

## Análise estática (o CI roda tudo isso)

```bash
bandit -r . -ll                  # 0 issues em medium+ (ver CI)
```

- Bandit, Semgrep, CodeQL e Gitleaks rodam em CI a cada push/PR.
  Um `# nosec` precisa de justificativa no comentário (ver `utils.py`).
- **Não** desative uma regra de segurança para "facilitar" — discuta
  na PR.

## Estilo de código

- Python 3.11+, type hints nos módulos novos, docstrings em pt-BR
  (o projeto é documentado em português).
- Módulos por responsabilidade: dados, estratégia, modelo, exchange,
  notificação, utilitários — não misture decisão com rede. Funções
  puras onde for possível (é o que torna o código testável).
- Logs: nunca inclua valores de segredos (o filtro em `utils.py`
  mascara os valores conhecidos, mas não dependa só dele — não
  registre chaves, nem por engano).
- Timestamps: use `time_utils.now_ms()` / `from_epoch_ms()` — nunca
  `datetime.now()` sem `tzinfo`, nunca segundos onde se espera ms.

## Como propor uma mudança

1. Abra uma issue descrevendo o problema ou a ideia (o que muda, por
   quê, e o que pode quebrar).
2. Faça a mudança numa branch e abra um PR para a `main`, com:
   - descrição do que muda e do porquê;
   - testes novos/ajustados passando (`pytest`);
   - entrada no `CHANGELOG.md` (seção Unreleased);
   - atualização do `docs/architecture.md` se a mudança for
     arquitetural (novo módulo, novo fluxo, nova decisão).
3. O PR só é aceito com o CI verde (testes, Bandit, Semgrep, CodeQL,
   Gitleaks, Trivy).

## O que NÃO será aceito

- Mudança na definição das features (`[close, atr, ema_20]`) ou na
  arquitetura da LSTM sem retreino e nova versão registrada no MLflow.
- Remoção dos padrões seguros (`DRY_RUN`, testnet) ou da validação de
  ordens.
- Código que opera em mainnet por padrão, alavancagem, margem, futuros
  ou short — fora do escopo do projeto (ver `docs/architecture.md` §1.2).
- Dependência nova sem justificativa (o projeto é deliberadamente
  leve; a fila/cache são SQLite por decisão — ver `pipeline.py`).
- Commit com segredo, `.env`, `.h5`/`.keras`, `mlruns/` ou `*.sqlite3`.

## Reportando vulnerabilidades

Não abra issue pública. Siga `SECURITY.md` (GitHub Security Advisories).
