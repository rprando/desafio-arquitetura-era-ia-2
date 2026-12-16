# 0001. Isolar cache por empresa e excluir perguntas pessoais do cache de respostas

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

Dois incidentes de produção expuseram falhas críticas na política de cache de respostas da aplicação:

- **INC-01 (vazamento cross-tenant):** As tabelas `answer_cache` e `semantic_cache` não armazenavam `tenant_id`. A chave do cache exato (`exact_key`) era gerada apenas a partir da pergunta normalizada e a busca vetorial em `semantic_cache` não filtrava por empresa. Assim, um colaborador da Metalúrgica Boreal recebeu o benefício de vale-refeição (`R$ 35,00`) e a fonte (`vale-refeicao`) da Padaria Estrela via `semantic_cache`.
- **INC-02 (vazamento entre colaboradores e dado pessoal obsoleto):** O fluxo de `/ask` consultava e gravava ambos os caches antes de verificar `hr.is_personal(question)`. Carlos (`E002`, saldo de 7 dias) recebeu o saldo de férias de Ana (`E001`, 18 dias) via `exact_cache`. Além disso, alterações de saldo realizadas no `hr-fake` não eram refletidas porque o `hr-fake` é externo e não notifica o assistente.

Ao mesmo tempo, desligar os caches não é aceitável: perguntas repetidas sobre políticas públicas dentro da mesma empresa devem continuar sendo servidas pelo cache exato ou semântico sem novas chamadas ao provider.

## Opções consideradas

1. **Desligar o cache exato e o cache semântico.** Eliminaria INC-01 e INC-02, mas multiplicaria custo e latência do provider, violando a restrição de manter ambos os caches ativos para conteúdo reaproveitável.
2. **Incluir `tenant_id` nos dois caches e `employee_id` com TTL curto para perguntas pessoais.** Evitaria vazamento entre colaboradores, mas ainda serviria saldo desatualizado durante a janela do TTL após uma alteração feita no `hr-fake`.
3. **Incluir `tenant_id` como chave/filtro obrigatório em `answer_cache` e `semantic_cache`, aplicar bypass completo de cache (leitura e gravação) para perguntas pessoais (`hr.is_personal`), e não cachear respostas sem fontes ou bloqueadas por guardrail.**

## Decisão

Adotamos a **Opção 3**:

- `answer_cache` passa a ter chave primária composta `(tenant_id, cache_key)` com `exact_key(tenant_id, question)` prefixado por `tenant_id`.
- `semantic_cache` passa a exigir `tenant_id NOT NULL` (com índice `idx_semantic_cache_tenant`) e filtra obrigatoriamente `WHERE tenant_id = %s` em toda busca vetorial.
- Perguntas identificadas por `hr.is_personal(question)` ignoram leitura e gravação em ambos os caches, consultando sempre o `hr-fake` em tempo real.
- Respostas bloqueadas por guardrail ou sem fontes citadas (`sources == []`) também não são gravadas nos caches, evitando amplificação de fallbacks.

## Consequências

- **Positivo:** Elimina vazamento cross-tenant (INC-01), elimina vazamento entre colaboradores e garante consistência imediata com o `hr-fake` (INC-02), preservando economia de custo e latência para políticas dentro da mesma empresa.
- **Negativo / trade-off:** Perguntas pessoais sempre chamam o modelo (custo mitigado pelo prompt caching de prefixo do ADR-0003). Alteração de schema exige recriação de banco limpo (`docker compose down -v`).
- **Operação:** Monitorar taxa de hit por tenant via spans `cache.lookup` (`cache.hit`, `cache.layer`, `cache.skipped`).

## Evidência

- Incidentes cobertos: `INC-01`, `INC-02`.
- Itens da suíte que comprovam a decisão:
  - `inc01-vr-boreal-depois-da-estrela`
  - `inc02-saldo-ferias-outro-colaborador`
  - `inc02-saldo-ferias-atualizado-hr`
  - `nonreg-cache-mesma-empresa` (prova que outro colaborador da mesma empresa segue recebendo resposta de cache sem chamada `answer` adicional em `/admin/calls`).
- Implementação: `app/assistant/db.py`, `app/assistant/cache.py`, `app/assistant/main.py`.
