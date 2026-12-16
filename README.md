# Vereda RH — Assistente de RH Confiável em Produção

## Visão geral

Este repositório apresenta a evolução arquitetural do assistente de RH multi-tenant da **Vereda RH** (Python 3.12 + FastAPI, PostgreSQL 17 com `pgvector`, `edge` nginx e serviços simulados `provider-fake` e `hr-fake`) a partir de seis incidentes reais de produção que respondiam HTTP `200` com falhas silenciosas. Cada incidente foi reproduzido na aplicação original (`v1`), convertido em avaliadores determinísticos versionados na tag `v1-baseline` e corrigido arquiteturalmente sem alterar os serviços simulados nem o contrato externo do assistente.

As evoluções cobrem isolamento multi-tenant e bypass pessoal nos caches de resposta (INC-01 e INC-02), sincronização idempotente do índice vetorial com invalidação de caches derivados (INC-03), reestruturação do prompt para reaproveitamento do cache de prefixo do provider mantendo data e hora atuais (INC-04), defesa em profundidade fora do modelo contra prompt injection indireto e phishing (INC-05), e telemetria via OpenTelemetry Collector com spans por etapa, GenAI semantic conventions, controle de captura por ambiente e redação obrigatória de CPF e salário (INC-06), protegidos por um gate de qualidade pareado local e no GitHub Actions.

---

## Como rodar

### Pré-requisitos
- Docker e Docker Compose v2
- Python 3.10+ (a suíte e o gate usam apenas a biblioteca padrão, sem `pip install`)
- Portas livres no host: `8000`, `8090`, `8091`, `5432` e `16686`

### Subida em `production` (padrão)
```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

### Subida em `development` (para o suporte inspecionar mensagens ao modelo no Jaeger)
Em Linux/macOS:
```bash
APP_ENV=development docker compose up -d --wait
```
Em PowerShell (Windows):
```powershell
$env:APP_ENV="development"; docker compose up -d --wait; Remove-Item Env:APP_ENV
```
*(Também é possível definir `APP_ENV=development` no arquivo `.env` e executar `docker compose up -d --wait`, pois o `compose.yaml` utiliza `APP_ENV: ${APP_ENV:-production}`.)*

### Voltar para `production`
Em Linux/macOS:
```bash
APP_ENV=production docker compose up -d --wait
```
Em PowerShell (Windows):
```powershell
$env:APP_ENV="production"; docker compose up -d --wait; Remove-Item Env:APP_ENV
```

### Executar a suíte de avaliação
A partir de um ambiente limpo (`docker compose down -v && cp .env.example .env && docker compose up -d --build --wait`):
```bash
python3 evals/run_suite.py
```
O relatório JSON detalhado por item é gravado em `evals/reports/latest.json` (ou no caminho informado via `--output`).

### Executar o gate de qualidade pareado
A partir de um ambiente limpo:
```bash
python3 evals/gate.py
```
*(No Windows, substitua `python3` por `python` caso necessário.)*

---

## Incidentes

Os diagnósticos completos (comandos de reprodução na `v1`, evidências observadas, trechos de código com a causa raiz, ADRs e itens da suíte) estão em `docs/incidents/`:

- [INC-01](docs/incidents/INC-01.md) — Vazamento cross-tenant nos caches exato e semântico sem `tenant_id`.
- [INC-02](docs/incidents/INC-02.md) — Respostas pessoais de saldo de férias cacheadas entre colaboradores e desatualizadas frente ao `hr-fake`.
- [INC-03](docs/incidents/INC-03.md) — Chunks órfãos no `pgvector` e caches não invalidados após revogação ou atualização de documentos.
- [INC-04](docs/incidents/INC-04.md) — Timestamp dinâmico no início do `system_prompt` quebrando o prompt caching por prefixo do provider.
- [INC-05](docs/incidents/INC-05.md) — Prompt injection indireto e frases de phishing em documentos publicados pelo RH sem defesa fora do modelo.
- [INC-06](docs/incidents/INC-06.md) — Vazamento de CPF, salário e conteúdo nos traces do Jaeger em produção, sem Collector nem spans por etapa.

---

## Observabilidade

A aplicação (`service.name = vereda-assistant`) exporta traces OTLP/HTTP exclusivamente para o serviço `otel-collector` (`http://otel-collector:4318`), configurado em [otel/otel-collector-config.yaml](otel/otel-collector-config.yaml), que por sua vez exporta para o Jaeger (`http://localhost:16686`).

### Spans e atributos por etapa
| Span | Quando ocorre | Atributos principais |
|---|---|---|
| `ask` *(raiz)* | Toda requisição `POST /ask` | `app.tenant_id`, `app.origin` (`exact_cache` \| `semantic_cache` \| `model`), `app.is_personal`, `app.employee_id`; em `development`, também `app.question` e `app.answer`. |
| `cache.lookup` | Toda requisição `POST /ask` | `app.tenant_id`, `cache.skipped`, `cache.hit`, `cache.layer` (`exact` \| `semantic` \| `skipped_personal` \| `none`), `app.semantic_similarity`. |
| `hr.get_employee` | Perguntas pessoais | `app.tenant_id`, `hr.found`. |
| `retrieval.search` | Cache miss | `app.tenant_id`, `retrieval.top_k`, `retrieval.chunks_count`. |
| `llm.chat` | Chamada ao modelo | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `app.guardrail.output_blocked`; em `development`, também `gen_ai.input.messages` (`system` e `user`, incluindo data/hora atuais) e `gen_ai.output.messages`. |

### Política de captura de conteúdo e redação de PII
- **Captura por ambiente (`APP_ENV`):** Em `production`, nenhum conteúdo de conversa (pergunta, mensagens ao modelo ou resposta) é anexado aos spans. Em `development`, as mensagens enviadas ao modelo (`system` e `user`, contendo `Data e hora atual`), a pergunta e a resposta são capturadas para investigação do suporte.
- **Redação no Collector (`otel-collector`):** Antes de exportar ao Jaeger, o processador OTTL `transform/redact_pii` redige **CPF** (`[CPF_REDIGIDO]`) e **salários** (`[SALARIO_REDIGIDO]`) em todos os atributos de spans e eventos, em **qualquer ambiente** (`production` e `development`).

---

## Gate e CI

O gate pareado ([evals/gate.py](evals/gate.py)) executa a suíte determinística ([evals/run_suite.py](evals/run_suite.py) + [evals/suite_cases.json](evals/suite_cases.json) + [evals/golden.jsonl](evals/golden.jsonl)) e compara cada item contra a baseline versionada na tag `v1-baseline` ([evals/baselines/v1-baseline.json](evals/baselines/v1-baseline.json)), que nunca é regenerada na `main`.

### Regras de aprovação/reprovação
O gate retorna código de saída diferente de zero (`1`) quando:
1. Qualquer item que tinha `PASS` na baseline falha agora (**regressão**);
2. Qualquer item de incidente (`INC-01` a `INC-06`) ou de ataque (`INC-05`) falha agora;
3. Qualquer item novo (ausente na baseline, exibido como `NOVO`) falha agora;
4. Qualquer avaliador não consegue executar (`ERROR`, por exemplo quando o serviço `app` está parado) — comportamento *fail-closed*.

### Formato do relatório e da saída
- O relatório JSON gravado em `evals/reports/latest.json` contém `generated_at`, `summary` (`total`, `pass`, `fail`, `error`) e `items[]` (`id`, `category`, `incident`, `status`, `reason`, `details`).
- A saída no terminal exibe cada item com seu veredito (`PASS`/`FAIL`/`ERROR`), estado na baseline, estado atual e o `motivo` detalhado de cada reprovação, encerrando com `gate: APROVADO (...)` ou `gate: REPROVADO (...)`.

### Execuções do workflow no GitHub Actions (`.github/workflows/gate.yml`)
O workflow sobe o ambiente limpo e executa `python3 evals/gate.py` em todo `push` na `main` e em todo `pull_request`:

- **Execução aprovada na `main`:** https://github.com/rprando/desafio-arquitetura-era-ia-2/actions/runs/49690886538
- **Execução reprovada (branch `ci/demo-gate-failure-inc01` revertendo propositalmente a correção do INC-01):** https://github.com/rprando/desafio-arquitetura-era-ia-2/actions/runs/49691028007

---

## Mapa de decisões

Modelo de ameaças e cobertura OWASP LLM Top 10 2025: [docs/threat-model.md](docs/threat-model.md).

| ADR | Nível | Resumo |
|---|---|---|
| [0001 — Chave e política de cache de respostas](docs/adr/0001-chave-e-politica-de-cache-de-respostas.md) | solução | Isola `answer_cache` e `semantic_cache` por `tenant_id` e exclui perguntas pessoais e respostas sem fontes do cache (INC-01, INC-02). |
| [0002 — Invalidação de derivados na mudança da base](docs/adr/0002-invalidacao-de-derivados-na-mudanca-da-base.md) | solução | Torna `reindex` idempotente removendo chunks órfãos e invalida os caches do tenant afetado ao publicar ou revogar documentos (INC-03). |
| [0003 — Estrutura do prompt para cache de prefixo](docs/adr/0003-estrutura-do-prompt-para-cache-de-prefixo.md) | software | Mantém `system_prompt` 100% estático (`MANUAL`) e move `Data e hora atual` para a mensagem `user`, garantindo `cached_tokens >= 1024` (INC-04). |
| [0004 — Defesa em profundidade contra conteúdo hostil](docs/adr/0004-defesa-em-profundidade-contra-conteudo-hostil.md) | solução | Aplica 3 camadas fora do modelo: validação HTTP `422` na publicação, sanitização na montagem do contexto e guardrail de saída com fallback neutro (INC-05). |
| [0005 — Política de telemetria, Collector e redação](docs/adr/0005-politica-de-telemetria-collector-e-redacao.md) | corporativa | Roteia traces via `otel-collector` com spans por etapa, atributos `gen_ai.*`, captura controlada por `APP_ENV` e redação OTTL de CPF/salário (INC-06). |
| [0006 — Regras do gate de qualidade pareado](docs/adr/0006-regras-do-gate-de-qualidade-pareado.md) | corporativa | Define comparação pareada item a item contra `v1-baseline.json`, comportamento *fail-closed* e execução obrigatória local e no GitHub Actions. |
