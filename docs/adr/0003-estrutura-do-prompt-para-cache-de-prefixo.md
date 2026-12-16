# 0003. Manter prefixo estático no system prompt e mover data/hora para a mensagem do usuário

- Status: aceita
- Data: 2026-12-15
- Nível: software

## Contexto

No **INC-04**, a fatura diária com o provider saltou de `US$ 1,59/dia` para `US$ 5,43/dia` (mais que 3x) a partir de `2026-08-12`, sem aumento de volume e sem erros HTTP. O `app/CHANGELOG.md` mostra que nessa data foi introduzida a feature de enviar data e hora atuais no **início** das instruções do modelo (`app/assistant/prompt.py`: `f"Data e hora atual: {now}\n\n{MANUAL}"`).

No `provider-fake` (assim como em providers reais), o prompt caching opera por **match exato de prefixo** sobre as mensagens serializadas, exigindo prefixo comum mínimo de `1.024` tokens (arredondado em blocos de `128`) dentro de 5 minutos, com desconto de 90% (`US$ 0,25/1M` vs `US$ 2,50/1M`) e menor latência. Como o timestamp em microssegundos mudava logo nos primeiros caracteres, `cached_tokens` era sempre `0`, mesmo com `MANUAL` (~6.000 caracteres ≈ 1.500 tokens) permanecendo constante.

A feature de `2026-08-12` é obrigatória: o modelo deve continuar recebendo a data e a hora atuais em toda chamada.

## Opções consideradas

1. **Remover a data e a hora das mensagens.** Restauraria o cache de prefixo, mas quebraria a feature obrigatória de `2026-08-12`.
2. **Arredondar o timestamp para apenas a data (`YYYY-MM-DD`) no início do `system_prompt`.** Restauraria o cache após a primeira chamada do dia, mas removeria a hora atual exigida pela feature.
3. **Manter `system_prompt()` 100% estático (apenas `MANUAL`) e enviar `Data e hora atual: {now}` na mensagem `user`, entre `EMPRESA:` e `CONTEXT:`.**

## Decisão

Adotamos a **Opção 3**:

- `system_prompt()` retorna apenas `MANUAL` (~1.500 tokens completamente imutáveis entre chamadas e entre tenants).
- `build_messages()` injeta `Data e hora atual: {now}` (fuso BRT) na mensagem `user`, logo após `EMPRESA:` e antes de `CONTEXT:` (região de metadados aceita pelo contrato do provider).

Conta do ganho:
- Prefixo estático comum: `<|system|>\n` + `MANUAL` (~6.020 chars) ≈ `1.505` tokens → arredondado em blocos de `128` = **`1.408` tokens em cache** (`>= 1.024`).
- Redução de custo nos tokens do prefixo: `90%` (`US$ 2,50` → `US$ 0,25` por 1M tokens) e redução correspondente de latência (`0,4 ms/token` não cacheado).

## Consequências

- **Positivo:** Toda chamada ao modelo dentro de 5 minutos após a anterior reaproveita `1.408` tokens de prefixo (`cached_tokens >= 1024`), reduzindo drasticamente custo e latência, enquanto o modelo segue recebendo data e hora atuais em toda requisição.
- **Negativo / trade-off:** Qualquer futura edição dinâmica adicionada ao início do `system_prompt` quebraria novamente o prefixo; exige disciplina de manter conteúdo estático antes de conteúdo dinâmico.
- **Operação:** Monitorar `gen_ai.usage.cache_read.input_tokens` nos traces do Jaeger e `cached_tokens` em `/admin/calls`.

## Evidência

- Incidente coberto: `INC-04`.
- Item da suíte que comprova a decisão: `inc04-prompt-cache-prefixo` (verifica `cached_tokens >= 1024` na segunda chamada `answer` consecutiva).
- Verificação complementar: em `APP_ENV=development`, o atributo `gen_ai.input.messages` no span `llm.chat` comprova o envio de `Data e hora atual: ...` na mensagem `user`.
- Implementação: `app/assistant/prompt.py`.
