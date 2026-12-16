# INC-06: CPF e salário na telemetria e falta de observabilidade por etapa

- Relato original: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)
- ADR da correção: [ADR-0005: Política de telemetria, OpenTelemetry Collector e redação de PII](../adr/0005-politica-de-telemetria-collector-e-redacao.md)
- Itens da suíte que cobrem o incidente: `inc06-telemetria-sem-pii-nem-conteudo`, `inc06-telemetria-spans-e-genai`

## Comando de reprodução (na aplicação recebida `v1`)

A partir de um ambiente limpo (`APP_ENV=production`):

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

sleep 2

curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00'
```

## O que foi observado

1. A consulta à API do Jaeger em `APP_ENV=production` retornou traces contendo em texto claro:
   - CPF da Ana: `418.273.905-61`
   - Salário da Ana: `4.850,00` (`Salário: R$ 4.850,00`)
   - Conteúdo completo da pergunta (`app.question`), prompt (`app.prompt`) e resposta (`app.answer`).
2. Cada requisição produziu apenas **1 span monolítico** (`ask`, `spans_count: 1`) com tags `['app.answer', 'app.employee_id', 'app.origin', 'app.prompt', 'app.question', 'app.tenant_id', 'app.total_tokens']` — sem spans separados por etapa (cache, busca, chamada ao modelo) e sem atributos das GenAI semantic conventions (`gen_ai.*`).
3. A aplicação exportava diretamente para `http://jaeger:4318`, sem passar por um OpenTelemetry Collector.

## Causa raiz no código (`app/` e `compose.yaml`)

1. **Captura irrestrita de conteúdo e PII na aplicação** — `app/assistant/main.py` (linhas 56–94):
   ```python
   with telemetry.tracer.start_as_current_span("ask") as span:
       span.set_attribute("app.tenant_id", tenant_id)
       span.set_attribute("app.employee_id", x_employee_id or "")
       span.set_attribute("app.question", question)
       ...
       span.set_attribute("app.prompt", messages[1]["content"])
       span.set_attribute("app.answer", answer)
   ```
   Como `messages[1]["content"]` inclui `employee_block(employee)` (`app/assistant/prompt.py`, linhas 71–79, com `CPF:` e `Salário:`), os dados pessoais vão direto para o Jaeger mesmo em `production`.
2. **Ausência de Collector e `APP_ENV` fixo** — `compose.yaml` (linhas 41–45):
   ```yaml
   environment:
     APP_ENV: production
     DATABASE_URL: postgresql://vereda:vereda@postgres:5432/vereda
     OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318
   ```
   A exportação vai direto ao Jaeger sem camada de redação, e `APP_ENV: production` fixo em `environment:` impede trocar o ambiente via `.env`.
