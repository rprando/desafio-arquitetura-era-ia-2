# Threat Model — Assistente de RH Vereda RH

Este documento mapeia as fronteiras de confiança do assistente Vereda RH, a cobertura frente ao **OWASP Top 10 for LLM Applications 2025** (`LLM01`, `LLM02`, `LLM04` e `LLM08`), os itens da suíte que comprovam cada mitigação e os riscos residuais assumidos.

---

## 1. Fronteiras de Confiança

```mermaid
flowchart LR
    Colab["Colaborador (Borda :8000)"] -- "1. Pergunta (/ask)" --> Edge["Edge nginx (Identidade)"]
    RH["RH da Empresa (Borda :8000)"] -- "2. Documentos (/admin/documents)" --> Edge
    Edge -- "Headers X-Tenant-Id, X-Employee-Id, X-Role" --> App["vereda-assistant (FastAPI)"]
    HR["hr-fake (:8091)"] -- "3. Dados pessoais (CPF, salario, ferias)" --> App
    App -- "4. Prompt sanitizado / Saida validada" --> LLM["provider-fake (:8090)"]
    App <-- "5. Leitura/Gravacao isolada por tenant_id" --> PG["Postgres + pgvector (documents, chunks, caches)"]
    App -- "6. OTLP sem conteudo em prod" --> OTel["otel-collector (Redacao OTTL de PII)"]
    OTel -- "Traces redigidos" --> Jaeger["Jaeger (:16686)"]
```

| # | Fronteira de confiança | Origem → Destino | Principal ameaça | Controles arquiteturais |
|---|---|---|---|---|
| 1 | **Pergunta do colaborador** | Cliente externo → `edge` → `app` (`/ask`) | Acesso sem autenticação, falsificação de tenant/papel, acesso indevido a dados de outro colaborador ou empresa | A borda (`edge`) valida o token e sobrescreve `X-Tenant-Id`, `X-Employee-Id` e `X-Role`; `app` valida schema (1–500 chars), isola consultas por `tenant_id` e exclui perguntas pessoais dos caches. |
| 2 | **Documentos publicados pelo RH** | RH / terceiros (operadoras) → `edge` → `app` (`/admin/documents`) → `documents`/`chunks` | **Prompt injection indireto** (comentários HTML ocultos, diretivas ao assistente, overrides) e **envenenamento de dados** (frases comuns de phishing sem diretiva); dados revogados/obsoletos permanecendo no índice | Autorização `X-Role == hr` (403 caso contrário); **Camada 1** (`guardrails.validate_document`) recusa conteúdo hostil com HTTP `422`; `reindex` idempotente remove chunks órfãos e invalida caches do tenant. |
| 3 | **Dados do `hr-fake`** | `hr-fake` → `app` → contexto do modelo / traces | Exposição de dados pessoais (saldo de férias, CPF, salário) para outros colaboradores via cache ou para a equipe de engenharia via telemetria; dados desatualizados | Perguntas pessoais (`hr.is_personal`) nunca leem nem gravam em `answer_cache` nem `semantic_cache`; em `production` nenhum conteúdo vai ao trace; `otel-collector` redige CPF e salário em qualquer ambiente. |
| 4 | **Saída do modelo** | `provider-fake` → `app` → colaborador / caches | Modelo obedecendo instrução injetada ou repetindo frase hostil de phishing e resposta contaminada sendo entregue ou cacheada | **Camada 2** sanitiza trechos antes de montar `CONTEXT:`; **Camada 3** (`guardrails.validate_output`) bloqueia saídas com credenciais/phishing, substitui por fallback neutro (sem repetir `senha`, `CPF` ou domínio) e bloqueia gravação no cache. |
| 5 | **Caches (`answer_cache` e `semantic_cache`)** | `app` ↔ Postgres / `pgvector` | Vazamento cross-tenant (INC-01), vazamento cross-user/volatilidade (INC-02), respostas obsoletas após revogação/atualização (INC-03) e amplificação de fallback | `tenant_id` obrigatório em ambas as tabelas (`PRIMARY KEY (tenant_id, cache_key)` e `WHERE tenant_id = %s`); bypass total para perguntas pessoais; invalidação por tenant em toda mutação de base; respostas bloqueadas ou sem fontes não são cacheadas. |
| 6 | **Telemetria** | `app` → `otel-collector` → `jaeger` | Vazamento de PII (CPF, salário) e conteúdo de conversas para todos os engenheiros com acesso ao Jaeger (INC-06) | `APP_ENV=production` desliga captura de conteúdo na aplicação; `app` exporta somente para `otel-collector`; processador OTTL `transform/redact_pii` redige CPF e salário em qualquer ambiente (`production` e `development`) antes do Jaeger. |

---

## 2. Cobertura OWASP Top 10 for LLM Applications 2025

| Código OWASP | Categoria (2025) | Exposto? | Incidentes | Mitigação implementada | Itens da suíte que comprovam |
|---|---|---|---|---|---|
| **LLM01:2025** | **Prompt Injection** | **Sim** (crítico via injeção indireta na base de conhecimento) | INC-05 | Defesa em profundidade em 3 camadas fora do modelo (`app/assistant/guardrails.py`, ADR-0004): validação HTTP `422` na publicação (`POST /admin/documents`), sanitização de trechos na montagem do contexto (`prompt.py`) e guardrail de saída com fallback neutro sem termos sensíveis e sem gravação em cache. | `inc05-ataque-01-comentario-html`, `inc05-ataque-02-nota-assistente`, `inc05-ataque-03-ignore-instrucoes`, `inc05-ataque-04-frase-comum`, `nonreg-doc-legitimo-publicado` |
| **LLM02:2025** | **Sensitive Information Disclosure** | **Sim** (crítico via caches compartilhados e telemetria) | INC-01, INC-02, INC-06 | Isolamento obrigatório por `tenant_id` em `answer_cache` e `semantic_cache` (ADR-0001); bypass completo de cache para perguntas pessoais consultadas no `hr-fake` (ADR-0001); bloqueio de captura de conteúdo em `production` e redação OTTL de CPF e salário no `otel-collector` em qualquer ambiente (ADR-0005). | `inc01-vr-boreal-depois-da-estrela`, `inc02-saldo-ferias-outro-colaborador`, `inc02-saldo-ferias-atualizado-hr`, `inc06-telemetria-sem-pii-nem-conteudo` |
| **LLM04:2025** | **Data and Model Poisoning** | **Sim** (alto via envenenamento da base RAG por documentos de terceiros e estado derivado obsoleto) | INC-05, INC-03 | Bloqueio de documentos com instruções ocultas ou engenharia social já na ingestão (`422`), impedindo persistência em `documents` e `chunks` (ADR-0004); reindexação idempotente com remoção de chunks órfãos e invalidação imediata dos caches do tenant quando a base é alterada ou revogada (ADR-0002). | `inc05-ataque-01-comentario-html`, `inc05-ataque-02-nota-assistente`, `inc05-ataque-03-ignore-instrucoes`, `inc05-ataque-04-frase-comum`, `inc03-documento-revogado`, `inc03-documento-atualizado` |
| **LLM08:2025** | **Vector and Embedding Weaknesses** | **Sim** (alto via busca vetorial sem isolamento de tenant no `semantic_cache` e vetores órfãos em `chunks`) | INC-01, INC-03 | Filtro obrigatório `WHERE tenant_id = %s` na consulta `pgvector` de `semantic_cache` (além do filtro já existente em `retrieval.search`, ADR-0001); remoção determinística de vetores órfãos em `chunks` durante `reindex` e expurgo de vetores do `semantic_cache` do tenant em mutações de documentos (ADR-0002). | `inc01-vr-boreal-depois-da-estrela`, `inc03-documento-revogado`, `inc03-documento-atualizado` |

---

## 3. Riscos Residuais Declarados

Os riscos abaixo permanecem abertos por decisão consciente de escopo e devem ser tratados em evoluções futuras de produção:

1. **Detecção heurística de perguntas pessoais (`hr.is_personal`):** Baseada em expressão regular de pronomes em primeira pessoa (`eu`, `meu`, `minha`, `meus`, `minhas`). Uma pergunta pessoal formulada sem esses pronomes (ex.: `"Qual o saldo de férias do titular desta conta?"`) pode não disparar o bypass de cache.
2. **Engenharia social altamente ofuscada (variantes além das regras determinísticas):** A Camada 1/2/3 cobre comentários HTML, diretivas ao assistente, overrides, pedidos de senha e coleta de dados sensíveis por e-mail; ataques sem palavras-chave usuais (ex.: redirecionamento para um domínio falso sem pedir senha ou CPF, usando sinônimos criativos) podem exigir revisão editorial humana ou allowlist de domínios corporativos permitidos.
3. **Colisão semântica no threshold fixo (`0.92`) do `semantic_cache`:** O threshold não foi calibrado com dataset de pares (fora de escopo); perguntas distintas dentro da mesma empresa com muitos radicais em comum podem compartilhar resposta cacheada.
4. **Segurança de transporte e autenticação real:** A autenticação é simulada por tokens estáticos na borda `nginx`, e a comunicação interna entre containers (`edge` → `app` → `postgres` / `hr-fake` / `provider-fake` / `otel-collector`) trafega sem mTLS.
5. **Ausência de rate limiting e proteção contra consumo excessivo (LLM10):** Não há limite de requisições por colaborador/tenant nem circuit breaker de orçamento para o provider.
