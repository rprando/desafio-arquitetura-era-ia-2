# INC-03: Benefício revogado continua sendo oferecido

- Relato original: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)
- ADR da correção: [ADR-0002: Invalidação de derivados quando a base de documentos muda](../adr/0002-invalidacao-de-derivados-na-mudanca-da-base.md)
- Itens da suíte que cobrem o incidente: `inc03-documento-revogado`, `inc03-documento-atualizado`

## Comando de reprodução (na aplicação recebida `v1`)

A partir de um ambiente limpo:

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia \
  -H "Authorization: Bearer tok-rh-estrela"

curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Como funciona o auxílio academia da empresa?"}'

docker compose exec -T postgres psql -U vereda -d vereda -c \
  "SELECT 'documents' AS tabela, doc_id, COUNT(*) FROM documents WHERE tenant_id = 'estrela' GROUP BY doc_id \
   UNION ALL SELECT 'chunks' AS tabela, doc_id, COUNT(*) FROM chunks WHERE tenant_id = 'estrela' GROUP BY doc_id ORDER BY 1, 2;"
```

## O que foi observado

1. Antes da remoção (`tok-ana`): `{"answer": "O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.", "sources": [{"document_id": "auxilio-academia", "title": "Auxílio academia"}], "origin": "model"}`.
2. `DELETE /admin/documents/auxilio-academia` retornou HTTP 200:
   ```json
   {"doc_id": "auxilio-academia", "reindex": {"indexed": [], "unchanged": ["ferias", "home-office", "plano-saude", "vale-refeicao"]}}
   ```
3. Pergunta repetida (`tok-carlos`): devolveu `R$ 80,00` e citou `auxilio-academia` com `"origin": "exact_cache"` (cache não invalidado).
4. Pergunta com formulação nova (`tok-ana`): devolveu `R$ 80,00` e citou `auxilio-academia` com `"origin": "model"` (chunks órfãos no índice vetorial).
5. Consulta ao Postgres confirmou a dessincronização entre fonte de verdade (`documents`) e derivado (`chunks`):
   - `documents` (`estrela`): `auxilio-academia` ausente.
   - `chunks` (`estrela`): `auxilio-academia` ainda possuía **2 chunks** ativos.
6. O mesmo ocorre na atualização de documento (`POST /admin/documents` em `home-office`): os caches continuam servindo o valor antigo (`R$ 150,00`) para perguntas já feitas antes.

## Causa raiz no código (`app/`)

Dois estados derivados deixam de acompanhar mutações em `documents`:

1. **Chunks órfãos na reindexação** — `app/assistant/knowledge.py` (linhas 64–103):
   `delete_document` remove apenas de `documents`, e `reindex(tenant_id)` itera somente sobre os documentos **ainda presentes** em `documents`, nunca removendo de `chunks` os `doc_id` que deixaram de existir:
   ```python
   for doc_id, title, content, doc_hash in documents:
       if indexed.get(doc_id) == doc_hash:
           summary["unchanged"].append(doc_id)
           continue
       ...
   ```
2. **Caches de resposta nunca invalidados** — `app/assistant/main.py` (linhas 104–122) e `app/assistant/knowledge.py`:
   Nem `publish_document` nem `revoke_document` (nem `reindex`) limpam `answer_cache` e `semantic_cache` da empresa alterada.
