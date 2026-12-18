# Testes adversariais por IA — Advanced Crypto Predictor: LSTM-Based Trading Bot

Superficie de IA Aplicada/agente/MCP/RAG/chatbot presente: frente
adversarial automatizada no CI cobre injecao de prompt direta e
indireta, jailbreak, exfiltracao de dados/instrucoes via modelo,
envenenamento de contexto/RAG, abuso de ferramentas/chamadas, SSRF
via agente, escalada por saida do modelo sem validacao, vazamento
entre usuarios/tenants via modelo e negacao de servico/custo por
prompts (OWASP LLM Top 10, MITRE ATLAS). Saida de modelo e entrada
nao confiavel: validar, sanitizar e autorizar fora do modelo.
Casos em tests/fixtures-adversarial-ia.json; tecnica nova do estudo
diario entra aqui e no CI na mesma passada.
