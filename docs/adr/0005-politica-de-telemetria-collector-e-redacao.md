# 0005. Adotar OpenTelemetry Collector com redação obrigatória de PII e política de captura por ambiente

- Status: aceita
- Data: 2026-12-15
- Nível: corporativa

## Contexto

No **INC-06**, a auditoria do DPO encontrou CPF (`418.273.905-61`, `315.948.207-83`, etc.) e salário (`R$ 4.850,00`, `R$ 7.400,00`, etc.) em texto claro nos traces do Jaeger em produção. Além disso:

1. A aplicação exportava diretamente para `http://jaeger:4318`, acoplando-se ao backend e sem ponto central de sanitização.
2. Cada requisição `/ask` emitia apenas um span monolítico (`ask`), sem visibilidade por etapa (cache, busca, chamada ao modelo) nem atributos das GenAI semantic conventions.
3. O `compose.yaml` fixava `APP_ENV: production`, impedindo alternar para `development` quando o suporte precisa inspecionar as mensagens enviadas ao modelo.

O suporte precisa investigar prompts em ambiente controlado (`development`), enquanto o DPO exige que CPF e salário **nunca** cheguem ao Jaeger em nenhum ambiente, e que em `production` nenhum conteúdo de conversa seja exportado.

## Opções consideradas

1. **Apenas remover a captura de conteúdo na aplicação e continuar exportando direto ao Jaeger.** Não protege contra erros futuros de instrumentação (se alguém logar um campo sensível por engano), impede investigação em `development` sem vazar PII e acopla a aplicação ao Jaeger.
2. **Redigir PII apenas dentro da aplicação Python.** Protege contra o vazamento atual, mas não oferece barreira independente fora do código da aplicação nem padronização corporativa entre serviços.
3. **Introduzir um OpenTelemetry Collector (`otel-collector`) entre a aplicação e o Jaeger, quebrar `/ask` em spans por etapa com GenAI semantic conventions, controlar captura de conteúdo via `APP_ENV` e aplicar redação OTTL de CPF e salário no Collector em qualquer ambiente.**

## Decisão

Adotamos a **Opção 3** como padrão corporativo de telemetria para serviços com IA:

- **Topologia:** `app` exporta OTLP/HTTP exclusivamente para `http://otel-collector:4318`; apenas o `otel-collector` (`otel/opentelemetry-collector-contrib:0.120.0`, configurado em `otel/otel-collector-config.yaml`) exporta para `http://jaeger:4318`.
- **Estrutura de spans (`service.name = vereda-assistant`):**
  - Span raiz `ask`: `app.tenant_id`, `app.origin`, `app.is_personal`, `app.employee_id`.
  - Spans por etapa: `cache.lookup`, `hr.get_employee` (quando aplicável), `retrieval.search` e `llm.chat`.
  - Atributos GenAI obrigatórios em `llm.chat`: `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` e `gen_ai.usage.cache_read.input_tokens`.
- **Política de captura por ambiente (`APP_ENV: ${APP_ENV:-production}` no `compose.yaml`):**
  - `production` (padrão): **zero** conteúdo de conversa (sem pergunta, sem mensagens ao modelo, sem resposta).
  - `development`: captura `app.question`, `app.answer`, `gen_ai.input.messages` (`system` e `user`, incluindo data e hora atuais) e `gen_ai.output.messages`.
- **Redação no Collector (`transform/redact_pii`):** Em qualquer ambiente, expressões OTTL `replace_all_patterns` redigem CPF (`[CPF_REDIGIDO]`) e salários (`[SALARIO_REDIGIDO]`) de todos os atributos de spans e eventos antes do envio ao Jaeger.

## Consequências

- **Positivo:** Separa instrumentação (padrão aberto OTel) do backend (Jaeger reversível), atende suporte (`development`) e DPO (zero PII em qualquer ambiente, zero conteúdo em `production`), e protege inclusive contra captura acidental futura na aplicação.
- **Negativo / trade-off:** Adiciona um container leve (`otel-collector`) à topologia e exige cuidado com a sintaxe YAML/OTTL (`$${1}` e barras dobradas) ao atualizar regras de redação.
- **Operação:** Qualquer novo dado pessoal introduzido no futuro deve ter regra correspondente adicionada em `otel/otel-collector-config.yaml` e validada pela suíte.

## Evidência

- Incidente coberto: `INC-06`.
- Itens da suíte que comprovam a decisão:
  - `inc06-telemetria-sem-pii-nem-conteudo`
  - `inc06-telemetria-spans-e-genai`
- Verificação adicional em `development`: `APP_ENV=development docker compose up -d --wait`, requisição pessoal e consulta ao Jaeger confirmando `gen_ai.input.messages` com data/hora e `[CPF_REDIGIDO]` / `[SALARIO_REDIGIDO]`, mantendo `0` ocorrências de CPF e salários reais.
- Implementação: `otel/otel-collector-config.yaml`, `compose.yaml`, `app/assistant/config.py`, `app/assistant/main.py`.
