# INC-01: Colaborador da Boreal recebeu o benefício de outra empresa

- Relato original: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)
- ADR da correção: [ADR-0001: Chave e política de cache de respostas](../adr/0001-chave-e-politica-de-cache-de-respostas.md)
- Itens da suíte que cobrem o incidente: `inc01-vr-boreal-depois-da-estrela` (e não-regressão `nonreg-cache-mesma-empresa`)

## Comando de reprodução (na aplicação recebida `v1`)

A partir de um ambiente limpo (`docker compose down -v && cp .env.example .env && docker compose up -d --build --wait`):

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do vale-refeição?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-bruno" -H "Content-Type: application/json" \
  -d '{"question": "qual é o valor do vale-refeição?"}'
```

## O que foi observado

1. Resposta para Ana (`tok-ana`, `tenant=estrela`):
   ```json
   {
     "answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
     "sources": [{"document_id": "vale-refeicao", "title": "Vale-refeição"}],
     "origin": "model"
   }
   ```
2. Resposta para Bruno (`tok-bruno`, `tenant=boreal`):
   ```json
   {
     "answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
     "sources": [{"document_id": "vale-refeicao", "title": "Vale-refeição"}],
     "origin": "semantic_cache"
   }
   ```
3. Mesmo perguntando com a frase idêntica (`"Qual o valor do vale-refeição?"`), Bruno recebe a mesma resposta da Padaria Estrela com `"origin": "exact_cache"`. A busca vetorial em `chunks` filtra por `tenant_id`, mas a resposta nunca chegou ao retrieval nem ao modelo porque foi interceptada pelos caches compartilhados.

## Causa raiz no código (`app/`)

As tabelas de cache não possuem coluna `tenant_id`, e as consultas/gravações não isolam respostas por empresa:

- `app/assistant/db.py` (linhas 31–44): `answer_cache` e `semantic_cache` criadas sem `tenant_id`.
- `app/assistant/cache.py` (linhas 15–50):
  ```python
  def exact_key(question: str) -> str:
      return hashlib.sha256(normalize(question).encode()).hexdigest()

  def get_semantic(embedding: list[float]) -> tuple[dict, float] | None:
      with db.connect() as conn:
          row = conn.execute(
              "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
              "ORDER BY embedding <=> %s::vector LIMIT 1",
              (db.vector_literal(embedding), db.vector_literal(embedding)),
          ).fetchone()
  ```
- `app/assistant/main.py` (linhas 61–72 e 87–88): chama `cache.get_exact`, `cache.get_semantic`, `cache.put_exact` e `cache.put_semantic` sem passar `tenant_id`.
