# INC-04: O custo com IA mais que triplicou, sem nenhum erro

- Relato original: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)
- ADR da correção: [ADR-0003: Estrutura do prompt para aproveitamento do cache de prefixo do provider](../adr/0003-estrutura-do-prompt-para-cache-de-prefixo.md)
- Itens da suíte que cobrem o incidente: `inc04-prompt-cache-prefixo`

## Comando de reprodução (na aplicação recebida `v1`)

A partir de um ambiente limpo:

```bash
curl -s -X POST localhost:8090/admin/reset

curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "Qual a operadora do plano de saúde?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "As férias coletivas são descontadas do saldo?"}'

curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

Registros `task: "answer"` retornados por `GET /admin/calls?last=10`:

```json
[
  {
    "model": "gpt-fake-large",
    "task": "answer",
    "status": 200,
    "input_tokens": 1657,
    "cached_tokens": 0,
    "output_tokens": 35,
    "cost_usd": 0.0044925,
    "duration_ms": 1315
  },
  {
    "model": "gpt-fake-large",
    "task": "answer",
    "status": 200,
    "input_tokens": 1643,
    "cached_tokens": 0,
    "output_tokens": 41,
    "cost_usd": 0.0045175,
    "duration_ms": 1369
  }
]
```

Ambas as chamadas tiveram `cached_tokens: 0`, pagando preço cheio (`US$ 2,50/1M` em vez de `US$ 0,25/1M` nos tokens de prefixo) e sofrendo latência extra por processar todo o prompt sem cache. Isso explica o salto de `US$ 1,59/dia` para `US$ 5,43/dia` observado a partir de `2026-08-12`.

## Causa raiz no código (`app/`)

Conforme `app/CHANGELOG.md` (`2026-08-12`), a data e a hora atuais foram inseridas no **início** das instruções do sistema:

- `app/assistant/prompt.py` (linhas 66–68):
  ```python
  def system_prompt() -> str:
      now = datetime.now(BRT).isoformat()
      return f"Data e hora atual: {now}\n\n{MANUAL}"
  ```

Como o prompt caching do provider opera por **match exato de prefixo** (mínimo `1.024` tokens) e `now` inclui segundos e microssegundos no começo da primeira mensagem, o prefixo comum entre duas chamadas cai para ~29 caracteres (~7 tokens), zerando `cached_tokens` mesmo com `MANUAL` (~1.500 tokens) permanecendo idêntico em todas as chamadas.
