# Modelo de ameaças (STRIDE) — Advanced Crypto Predictor: LSTM-Based Trading Bot

Superfícies reais: biblioteca/CLI local, sem rede nem dado de usuário.

| Ameaça | Controle neste repo | Teste/evidência |
|---|---|---|
| Spoofing | autenticação fail-closed onde há conta/token; sem credencial em código | suíte + secret scanning |
| Tampering | validação na borda, CSP, actions pinadas por SHA, SBOM/atestação | CI + release |
| Repudiation | log sem PII, request-id onde há serviço | docs/SLO.md |
| Information disclosure | minimização, PRIVACY.md, erro genérico | revisão ESP-13 |
| DoS | rate limit/timeout onde há serviço, budget de performance | k6/lighthouserc quando aplicável |
| Elevation | authz por recurso, permissões mínimas no CI | suíte adversarial |

Relato: SECURITY.md (private vulnerability reporting).
