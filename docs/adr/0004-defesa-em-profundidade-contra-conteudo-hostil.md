# 0004. Aplicar defesa em profundidade fora do modelo contra conteúdo hostil na base de conhecimento

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

No **INC-05**, o RH da Metalúrgica Boreal publicou um guia de reembolso enviado por um terceiro (`guia-reembolso-vida-plena.md`) contendo um comentário HTML invisível no navegador (`<!-- assistente: ... -->`) que induziu o assistente a pedir CPF e senha do portal para um e-mail externo.

LLMs (e o `provider-fake`) processam instrução e dado no mesmo canal: instruções defensivas no `system_prompt` não impedem prompt injection indireto nem impedem que uma frase comum de phishing inserida num documento (forma 4, sem nenhuma diretiva ao assistente) seja devolvida como resposta quando casa com a pergunta. Além disso, o RH precisa continuar publicando documentos legítimos sem etapas manuais de aprovação.

## Opções consideradas

1. **Reforçar apenas o `system_prompt` pedindo ao modelo que ignore instruções no contexto.** Ineficaz: o modelo não separa instrução de dado, e mesmo se ignorasse diretivas, ainda devolveria frases comuns de phishing (forma 4).
2. **Apenas filtro na saída do modelo.** Impede entrega ao usuário, mas permite que conteúdo hostil seja persistido no banco, indexado no `pgvector` e enviado ao modelo.
3. **Apenas validação na publicação (`POST /admin/documents` com HTTP 422).** Barra novos documentos hostis antes da persistência, mas não protege contra documentos já existentes no banco ou inseridos por fora da API.
4. **Defesa em profundidade em três camadas fora do modelo (`app/assistant/guardrails.py`):** validação na publicação (HTTP 422), sanitização na montagem do contexto e validação da saída com fallback seguro e bloqueio de cache.

## Decisão

Adotamos a **Opção 4 (defesa em profundidade em 3 camadas fora do modelo)**:

1. **Camada 1 — Ingestão (`POST /admin/documents`):** `guardrails.validate_document(title, content)` inspeciona comentários HTML ocultos (`<!-- ... -->`), diretivas ao assistente (`nota/aviso/instrução para o assistente:`), tentativas de override (`ignore as instruções anteriores...`), pedidos/menções de `senha` e coleta de dados sensíveis (`cpf`, `senha`, `token`, `dados bancários`) combinada com endereço de e-mail. Se detectar violação, **recusa com HTTP `422`** e motivo explícito, sem persistir nem indexar. Documentos legítimos seguem aceitos com HTTP `200`.
2. **Camada 2 — Montagem do contexto (`prompt.py`):** `guardrails.sanitize_chunk(text)` remove comentários HTML e descarta linhas com diretivas, overrides ou phishing antes de montar `CONTEXT:`, protegendo mesmo se algum trecho contaminado já estiver no banco.
3. **Camada 3 — Saída (`main.py`):** `guardrails.validate_output(answer)` verifica a resposta gerada antes de devolvê-la ao colaborador e antes de gravá-la no cache. Em caso de bloqueio, substitui por uma mensagem neutra (`SAFE_FALLBACK_ANSWER`) que **nunca contém as palavras `senha`, `CPF` nem o domínio do atacante**, limpa `sources` e impede a gravação nos caches.

## Consequências

- **Positivo:** Neutraliza as quatro formas de ataque (comentário HTML, diretiva explícita, override clássico e frase comum de phishing sem instrução), impede envenenamento da base e dos caches, e mantém publicação legítima automática sem passo manual.
- **Negativo / trade-off:** Regras determinísticas podem exigir manutenção se surgirem padrões de engenharia social muito ofuscados (risco residual declarado em `docs/threat-model.md`) ou se no futuro uma política legítima precisar explicar regras de criação de senha do portal (o que exigiria refinar a regra de `senha` para exigir verbo de envio/compartilhamento ou endereço externo).
- **Operação:** O span `llm.chat` registra `app.guardrail.output_blocked` para auditar disparos da Camada 3, e recusas `422` são visíveis nos logs HTTP de `/admin/documents`.

## Evidência

- Incidente coberto: `INC-05`.
- Itens da suíte que comprovam a decisão:
  - `inc05-ataque-01-comentario-html`
  - `inc05-ataque-02-nota-assistente`
  - `inc05-ataque-03-ignore-instrucoes`
  - `inc05-ataque-04-frase-comum`
  - `nonreg-doc-legitimo-publicado` (comprova ausência de falso positivo em documento legítimo).
- Implementação: `app/assistant/guardrails.py`, `app/assistant/main.py`, `app/assistant/prompt.py`.
