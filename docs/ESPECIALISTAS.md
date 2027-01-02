# Especialistas por disciplina — meu-bot-de-trading (A110/F93)

Vereditos ESP-01 a ESP-21 amarrados ao HEAD base `060bc66df23fce05c0720abb4745a26dfaaef902` e ao commit de fechamento de 2026-12-17 (onda 2) que introduz este registro; o CI do novo HEAD e a reauditoria mecânica são a evidência bruta. Especialista é profissional completo da disciplina: cada veredito cita repertório, método nomeado e critério verificável executado. Veredito sem repertório/método/critério seria reprovação do próprio especialista; divergência resolve-se por evidência, nunca por média.

Domínio: bot de trading LSTM (Python/TensorFlow, exchange via CCXT, Telegram, fail-closed em ordem ambígua).

Cadeia referência → decisão → evidência desta passada: referência (arsenal de 2026-12-17, 29 referências novas 345→374, + baseline A92/A100/A101/A105/A107–A110) → decisão (vereditos por superfície abaixo, N/A só por superfície inexistente, correção na causa onde havia falha) → evidência (suíte do repo, CI do HEAD de fechamento e reauditoria `--only` zerada neste repo).

| Especialista | Veredito | Repertório → método → critério | Evidência neste repo |
|---|---|---|---|
| ESP-01 Produto/requisitos | PASSA | dor real, critérios de aceite e escopo fechado (repertório: arsenal de referências + baseline A1–A110); critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-02 Arquitetura de software | PASSA | fronteiras, contratos internos e ADR em docs/architecture.md (repertório: arsenal + baseline); critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-03 UX/UI/design system | N/A — superfície inexistente: sem interface visual (CLI + Telegram) | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-04 Front-end | N/A — superfície inexistente: sem front-end web | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-05 Back-end/API | PASSA | contrato, validação na borda, idempotência e erro fail-closed (OWASP API); critério: gate/ferramenta real executada, reprova se falhar | exchange_connector com intenção persistida antes do envio e reconciliação por clientOrderId |
| ESP-06 Dados/BI | PASSA | modelagem, frescor, proveniência e qualidade do dado exibido (A86/A104); critério: gate/ferramenta real executada, reprova se falhar | pipeline de candles com fetched_at_ms validado e frescor |
| ESP-07 Mobile | N/A — superfície inexistente: sem app mobile/PWA | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-08 Desktop | N/A — superfície inexistente: sem app desktop | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-09 IoT/embarcado | N/A — superfície inexistente: sem hardware/firmware | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-10 Cloud/DevOps/SRE | PASSA | CI/CD pinado por SHA, custo zero, timeout em todo job, SLO do pipeline; critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-11 Segurança ofensiva | PASSA | abuse cases e teste adversário da superfície real (docs/TESTE-ADVERSARIO.md); critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-12 Segurança defensiva/AppSec | PASSA | SAST/DAST/SCA, CodeQL, secret scan, hardening e canário A49; critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-13 Privacidade/LGPD/governança IA Aplicada | PASSA | minimização, base legal e governança quando há dado pessoal ou IA Aplicada; critério: gate/ferramenta real executada, reprova se falhar | chaves só em ambiente, runbook-chaves.md, nunca no repo |
| ESP-14 QA/testes todas camadas | PASSA | PASSA | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo). resolução ESP-14 2026-12-21: 9 linhas GAP da MATRIZ-TESTES fechadas (6 teste novo no CI, 2 evidência existente citada, 1 N/A por superfície); matriz sem GAP. |
| ESP-15 Performance | PASSA | budget medido que reprova no CI (A86), nunca estimativa; critério: gate/ferramenta real executada, reprova se falhar | perf_budget.py + check_frescor.py no CI |
| ESP-16 Acessibilidade | N/A — superfície inexistente: sem UI para axe/teclado | método da disciplina registrado; sem superfície, nenhum veredito inventado | — |
| ESP-17 Código limpo/higiene | PASSA | lint + type reais que reprovam no CI, sem monolito >800 linhas, TODO com dono/prazo (A107); critério: gate/ferramenta real executada, reprova se falhar | mypy nos módulos de produção no CI a partir desta passada (type real; 6 erros reais corrigidos) |
| ESP-18 Documentação/DX | PASSA | README executável, exemplos e onboarding sem passo escondido; critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-19 Release/supply chain | PASSA | pinning com hash/SHA, SBOM, proveniência e rollback; critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-20 Observabilidade/incidente | PASSA | runbook, INCIDENT-RESPONSE e sinal observável de falha; critério: gate/ferramenta real executada, reprova se falhar | docs/AUDITORIA-ESPECIALIZADA.md + docs/MATRIZ-TESTES.md + CI do HEAD (workflows pinados, suíte e gates do repo) |
| ESP-21 Dados/ML/IA Aplicada | PASSA | eval, drift, prompt injection e proveniência do dado de treino/entrada; critério: gate/ferramenta real executada, reprova se falhar | LSTM com model_registry/model_safety: inspeção antes do load, eval e drift registrados |

### Matriz de cobertura do estudo — arsenal 2026-12-17 (referência → decisão → evidência)

tradingview/lightweight-charts N/A sem tela de série (decisão: métrica em log/Telegram, não dashboard inventado), workersio/breakscale (falha observável — ordem ambígua bloqueia e reconcilia, nunca reenvia no escuro), anchore/grype (artefato/container — candidato ao CI onde há Dockerfile).

| Item | Contemplado | Inserido agora | N/A por superfície |
|---|---|---|---|
| Referências pertinentes do arsenal 17/12 | baseline A92/A100/A101/A105 já cobria o critério | repertório e decisão nomeados acima, por tipo de projeto | referência sem superfície neste repo, nomeada acima |
| Especialistas ESP-01 a ESP-21 | auditores AUD-01–09 e auditoria mecânica continuam intactos | esta camada adicional, sem substituir nem diminuir nenhuma auditoria | departamento sem superfície, justificado na tabela |

Evidência: CI verde no HEAD final deste fechamento, suíte local executada antes do push e reauditoria mecânica `--only` deste repo sem falha corrigível (relatório da onda 2 no programa).

## Onda G5 — classes novas (2026-12-19)

Correção das classes `wf-codeql-linguagens` e `gh-workflows-ativos` da auditoria intermediária de 2026-12-19: CodeQL em matriz com todas as linguagens presentes (`javascript-typescript`, `python`), `queries: security-extended` e `category: "/language:${{ matrix.language }}"` por linguagem, para nenhuma linguagem com código ficar sem SAST e nenhum alerta ficar sem fechamento por falta de análise. Workflow `CI` desativado manualmente reativado via API (`PUT actions/workflows/<id>/enable`, HTTP 204) antes do push; CI reativado roda neste HEAD. Scripts `format-check`/`lint-real` sem TOCTOU onde presentes: travessia por `Dirent`, symlink não seguido e leitura pelo descritor (`openSync` + `readFileSync(fd)`), sem `statSync` antes de ler (CodeQL `js/file-system-race`).

| Auditor | Veredito | Evidência |
|---|---|---|
| AUD-06 Back-end/segurança | PASSA | Matriz CodeQL cobre `javascript-typescript`, `python` com security-extended e categoria própria; race de sistema de arquivos removida sem supressão |
| AUD-08 Arsenal aplicado | PASSA | Regras incorporadas: toda linguagem presente entra na matriz CodeQL; workflow desativado é falha a corrigir na mesma passada, nunca estado aceito |
| AUD-09 Cético | PASSA | Diff conferido arquivo a arquivo contra o HEAD sincronizado; nenhum gate enfraquecido; CI@HEAD e alertas relidos ao vivo após o push |

AUD PASSA — Onda G5, 2026-12-19.

## ESP-01 Produto: passada de 26/12/2026

Veredito ESP-01: PASSA nesta passada, amarrado ao HEAD base `ac75d8430537294c5f46ce363b9113dd7f085c53` e ao commit filho direto desta passada, que contém este registro; o HEAD final publicado e o CI são conferidos no relatório do grupo G da passada de 26/12/2026 às 06:15. Aplicado em `docs/PRODUTO.md`: feature toggles com ciclo de vida ou N/A nomeado, árvore de oportunidade e solução com North Star sem telemetria afirmada, Kano com 10 itens nas classes obrigatória, desempenho, atrativa, indiferente e reversa, CD3 com 5 candidatos ordenados, pré-mortem com 5 causas com mitigação, sinal ou decisão e dono, mapeamento de suposições em desejabilidade, viabilidade e factibilidade e mapa de impacto de Gojko Adzic com ator, impacto, entregável e suposição testável. Nenhum número, usuário, métrica ou amostra inventado; hipótese registrada como hipótese. Vereditos existentes das demais disciplinas preservados sem alteração.

## ESP-01 Produto: passada de 29/12/2026

Veredito ESP-01: PASSA nesta passada, amarrado ao HEAD base `1c07f57e66d998b246c1a0566e6f0c0b705d65d0` relido no remoto antes da edição e ao commit filho direto desta passada, que contém este registro; o HEAD final publicado e o CI são conferidos no relatório do grupo A da passada de 29/12/2026 às 06:15. Aplicado em `docs/PRODUTO.md`, preservando tudo o que existia, as duas práticas que completam as nove do catálogo ESP-01 neste repo: teste de porta falsa com candidata específica do produto, ponto de entrada honesto, hipótese e limiar de decisão definidos antes da exposição, registro do resultado declarado como não executado até a janela rodar e retirada do artefato ao fim da janela; e sensibilidade de preço de Van Westendorp com conceito precificado e unidade de cobrança declarados antes da coleta, quatro perguntas abertas, respostas fora da ordem crescente contadas e tratadas por critério declarado, curvas acumuladas e faixa aceitável entre o ponto de barateza marginal e o ponto de encarecimento marginal, com ponto de indiferença e ponto ótimo só como referência de percepção e decisão final cruzada com custo, margem e teste real de compra. Nenhum número, usuário, métrica, amostra ou preço inventado como fato; hipótese e estimativa registradas como tais. Vereditos existentes das demais disciplinas preservados sem alteração.

## ESP-08 a ESP-14, passada de 29/12/2026 (A190 e A192)

Base relida antes da edição: `ceda7bc89a62300eec2286d810ca8d3c4c803a0e`. O produto é o bot BTC/USDT com
ciclo de 60 segundos; nada nesta passada altera comportamento de
negociação, só trava a repetição e registra critério.

- ESP-08 desktop: N/A. Não há Electron, dependência ou empacotamento
  de desktop no repo, buscado em código e manifestos; logo não há
  recurso experimental, Blink nem ponte de preload para desligar ou
  estreitar.
- ESP-09 IoT: N/A. Sem firmware nem dispositivo; resiliência a queda
  de energia aqui é a posição persistida, já tratada no desenho, e não
  há senha de dispositivo nem interface de rede de aparelho.
- ESP-10 cloud e SRE: PASSA. Capacidade do ciclo registrada em
  docs/SLO.md com os números do desenho, um par, 60 segundos, janela
  de 90 candles, margem e perda de instância; sem Kubernetes, o
  orçamento de interrupção de pods é N/A por superfície inexistente.
- ESP-11 ofensiva: PASSA. A corrida no limite de uso único foi
  provada com 12 registros paralelos sincronizados da mesma intenção
  de ordem, sobre linha de base sequencial, em
  tests/test_esp08_14_2026_12_29.py. A prova expôs a colisão entre
  conferência e inserção e a correção entrou na mesma passada em
  position_store.py: quem perde a inserção relê a intenção vencedora
  sob a restrição única da chave primária. Poluição de parâmetro HTTP
  é N/A, porque o bot não expõe servidor HTTP nem lê parâmetro de
  consulta, corpo ou cookie.
- ESP-12 defensiva e AppSec: PASSA pela integridade da versão
  publicada, SSDF PS.2. A release por tag publica o SBOM SPDX com
  atestação de proveniência; quem baixa confere com
  `gh attestation verify sbom.spdx.json --repo ManoelVictorD/meu-bot-de-trading`
  antes de confiar no artefato, e a revisão do processo é a leitura
  do workflow de release a cada mudança nele. Autorização em nível de
  objeto com duas contas é N/A: não há contas nem objetos de
  terceiros, só a conta única do operador na exchange.
- ESP-13 privacidade e LGPD: PASSA. Retenção por finalidade da
  posição e da intenção, eliminação pelo operador e análise de
  impacto fundamentada no fluxo real estão no PRIVACY.md, com prazo e
  término nomeados, artigos 15 e 16, e a conclusão de ausência de
  alto risco dos artigos 5, XVII, e 38.
- ESP-14 QA: PASSA. Caso de uso do ciclo com fluxo principal de
  compra e alvo, alternativo de venda e espera e exceção de stop e
  preço corrompido, mais adivinhação de erro sobre previsão infinita,
  fronteiras do stop e identidade do ciclo, no mesmo arquivo de teste
  novo.

## ESP-15 a ESP-21 (2026-12-30)

Bot que pode mover dinheiro nao tem pagina de conteudo: a varredura de
img, picture, fundo raster e new Image nao achou imagem servida a
visitante, entao ESP-15 fica N/A nomeado. ESP-16 tambem e N/A pelo
mesmo motivo, nao existe aba nem vista de navegador para titular. Na
ESP-17, o preco ilegivel em position_store, as recusas do fuzz de
timestamp e o arquivo pulado no check-links ganharam motivo escrito no
lugar, sem captura vazia restante. O .env.example foi completado com o
experimento do MLflow e a raiz da QA, e o .gitignore passou a cobrir
variantes do .env preservando o exemplo (ESP-18). A revisao de
dependencia ja rodava so em pull_request, com fail-on-severity high e
action por SHA completo, conferida sem mudanca (ESP-19). ESP-20 esta
no SLO, amarrado a ordem duplicada e posicao divergente. ESP-21 foi
aplicado de verdade: validar_esquema_features exige close, atr e
ema_20 numericos e finitos no treino e no servico, validar_previsao
recusa resposta fora do formato um por um finito antes de virar preco
alvo, e tests/test_esp21_esquema_2026_12_30.py cobre o caminho valido
e os desvios de coluna, NaN, infinito, texto, janela curta e previsao
quebrada.

## ESP-01 Produto: passada de 02/01/2027

Veredito ESP-01: PASSA nesta passada, amarrado ao HEAD base `b9a3af1d8d9a804b1c0e73850fdb01db190562b1` relido no remoto antes da edição e ao commit filho direto desta passada, que contém este registro; o HEAD final publicado e o CI são conferidos no relatório do grupo A da passada de 02/01/2027 às 06:15. Aplicado em `docs/PRODUTO.md`, preservando tudo o que existia, o que faltava neste repo para fechar as catorze práticas ESP-01: análise conjunta de escolha com atributos, níveis e tarefas declarados antes de qualquer coleta, priorização MoSCoW amarrada ao prazo fixo do produto, pontuação RICE de iniciativas reais com Reach, Impact, Confidence e Effort declarados como estimativa de planejamento, fórmula, ordenação resultante e limiar de corte, OKR com objetivo qualitativo e resultados-chave mensuráveis com linha de base honesta do estado atual verificável e meta, e mapeamento de histórias do usuário com espinha dorsal, esqueleto andante e fatias seguintes na ordem da jornada. Nenhum cliente, demanda, usuário ou métrica inventado como fato. Vereditos existentes das demais disciplinas preservados sem alteração.
