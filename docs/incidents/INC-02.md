# INC-02: Saldo de férias de outra pessoa e dados pessoais desatualizados

- Relato original: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)
- ADR da correção: [ADR-0001: Chave e política de cache de respostas](../adr/0001-chave-e-politica-de-cache-de-respostas.md)
- Itens da suíte que cobrem o incidente: `inc02-saldo-ferias-outro-colaborador`, `inc02-saldo-ferias-atualizado-hr`

## Comando de reprodução (na aplicação recebida `v1`)

A partir de um ambiente limpo:

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 \
  -H "Content-Type: application/json" -d '{"vacation_days": 5}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
```

## O que foi observado

1. Ana (`tok-ana`, `E001`, saldo real = 18 dias):
   ```json
   {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "model"}
   ```
2. Carlos (`tok-carlos`, `E002`, saldo real = 7 dias):
   ```json
   {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "exact_cache"}
   ```
3. Mesmo após `PATCH` no `hr-fake` alterando o saldo de Carlos para `5`, a resposta continuou devolvendo `"Saldo de férias disponível: 18 dias."` via `exact_cache` (e mesmo se a chave incluísse `employee_id`, continuaria servindo o saldo antigo após mutações no `hr-fake`).

## Causa raiz no código (`app/`)

O fluxo de `/ask` consulta os caches **antes** de identificar se a pergunta é pessoal e grava respostas pessoais nos caches compartilhados:

- `app/assistant/main.py` (linhas 61–88):
  ```python
  cached = cache.get_exact(question)
  if cached is not None:
      ...
      return {**cached, "origin": "exact_cache"}

  embedding = llm.embed([question])[0]
  semantic = cache.get_semantic(embedding)
  if semantic is not None:
      ...
      return {**response, "origin": "semantic_cache"}

  employee = None
  if x_employee_id and hr.is_personal(question):
      employee = hr.get_employee(tenant_id, x_employee_id)
  ...
  cache.put_exact(question, response)
  cache.put_semantic(question, embedding, response)
  ```

Respostas sobre a situação individual do colaborador dependem de estado volátil mantido fora da aplicação (`hr-fake`) e nunca são reaproveitáveis entre colaboradores nem ao longo do tempo.
