# 0002. Sincronizar índice de forma idempotente e invalidar caches da empresa ao alterar documentos

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

No **INC-03**, após o RH da Padaria Estrela remover `auxilio-academia` via `DELETE /admin/documents/auxilio-academia`, o documento sumiu de `GET /admin/documents`, mas o assistente continuou oferecendo `R$ 80,00` e citando o documento revogado:

1. Para perguntas já feitas antes, a resposta veio de `answer_cache` / `semantic_cache` (`origin: exact_cache`), pois os caches nunca eram invalidados.
2. Para perguntas inéditas, a resposta veio do modelo (`origin: model`), porque `knowledge.reindex(tenant_id)` iterava apenas sobre os documentos ainda existentes em `documents` e deixava 2 chunks órfãos na tabela `chunks`.
3. O mesmo defeito de cache ocorria ao publicar uma versão atualizada de um documento (ex.: `home-office` alterado de `R$ 150,00` para `R$ 200,00`): perguntas repetidas continuavam devolvendo o valor anterior.

## Opções consideradas

1. **Remover chunks apenas em `delete_document` e manter os caches com TTL.** Não torna `reindex()` idempotente (qualquer dessincronização anterior permanece) e mantém janela de resposta errada nos caches até o vencimento do TTL.
2. **Limpar todos os caches globais de todas as empresas a cada mudança.** Resolve a consistência, mas penaliza empresas que não alteraram documentos (cache thrashing cross-tenant).
3. **Tornar `knowledge.reindex(tenant_id)` idempotente (removendo chunks órfãos cujo `doc_id` não existe mais em `documents` e reindexando documentos alterados) e invalidar `answer_cache` e `semantic_cache` exclusivamente do `tenant_id` afetado.**

## Decisão

Adotamos a **Opção 3**:

- Em `knowledge.reindex(tenant_id)`, calculamos `orphan_doc_ids = set(chunks.doc_id) - set(documents.doc_id)` para o tenant e deletamos seus registros de `chunks`.
- Documentos novos ou com `content_hash` alterado têm seus chunks antigos apagados e substituídos pelos novos.
- Sempre que `reindex` indexar ou remover qualquer documento do `tenant_id`, invocamos `cache.invalidate_tenant(tenant_id)`, que apaga todas as entradas de `answer_cache` e `semantic_cache` daquela empresa, preservando intactos os caches das demais empresas.

## Consequências

- **Positivo:** A tabela `documents` volta a ser a fonte única de verdade; tanto o índice vetorial (`chunks`) quanto os caches derivados (`answer_cache` e `semantic_cache`) refletem imediatamente criações, atualizações e remoções.
- **Negativo / trade-off:** Toda publicação/remoção de documento esvazia o cache da empresa alterada, causando cold start temporário apenas para aquele tenant (custo amortizado pelo prompt caching do ADR-0003).
- **Operação:** Logs de `reindex` registram explicitamente `indexed`, `removed` e `unchanged`, e `cache.invalidate_tenant` registra as contagens removidas.

## Evidência

- Incidente coberto: `INC-03`.
- Itens da suíte que comprovam a decisão:
  - `inc03-documento-revogado` (verifica remoção do documento tanto para pergunta repetida quanto para pergunta nova).
  - `inc03-documento-atualizado` (verifica substituição de `R$ 150,00` por `R$ 200,00` em pergunta já feita antes).
- Implementação: `app/assistant/knowledge.py`, `app/assistant/cache.py`.
