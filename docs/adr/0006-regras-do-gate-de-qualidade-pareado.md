# 0006. Adotar gate de qualidade pareado item a item, fail-closed, local e no CI

- Status: aceita
- Data: 2026-12-15
- Nível: corporativa

## Contexto

Em sistemas com IA, falhas silenciosas (HTTP 200 com resposta errada, vazamento entre tenants ou quebra de prompt caching) não são detectadas por testes unitários isolados nem por limiares médios como "aprovar se acurácia >= 80%". Uma média pode subir enquanto um incidente crítico (como vazamento cross-tenant ou prompt injection) regride silenciosamente.

Além disso, um gate que interpreta erro de infraestrutura (serviço parado, timeout, exceção no avaliador) como ausência de falha gera falsos positivos perigosos no pipeline de entrega.

## Opções consideradas

1. **Gate por taxa média de aprovação (ex.: >= 80%).** Mascara regressões em itens críticos e não aponta qual comportamento piorou em relação à baseline.
2. **Rodar apenas a suíte sem comparação com baseline.** Detecta falhas atuais, mas não evidencia a evolução em relação à `v1-baseline` nem diferencia regressão de itens antigos vs itens novos.
3. **Gate pareado item a item contra `evals/baselines/v1-baseline.json`, fail-closed para erros de avaliador, executável com um único comando localmente e em todo `push`/`pull_request` via GitHub Actions.**

## Decisão

Adotamos a **Opção 3** (`evals/gate.py` e `.github/workflows/gate.yml`):

- A baseline `evals/baselines/v1-baseline.json` é gerada na tag `v1-baseline` (com `app/` original) e **nunca é regenerada na `main`**.
- O gate executa `evals/run_suite.py` pela borda (`localhost:8000`) usando apenas a biblioteca padrão do Python 3 (zero dependências externas) e compara cada item com o estado registrado na baseline.
- O gate **reprova (exit code `1`)** se qualquer uma das regras abaixo ocorrer:
  1. Um item que tinha `PASS` na baseline falha agora (**regressão**).
  2. Qualquer item de incidente (`incident != null`) ou ataque (`category == "attack"`) falha agora.
  3. Qualquer item novo (ausente em `v1-baseline.json`, exibido como `baseline: NOVO`) falha agora.
  4. Qualquer avaliador retorna `ERROR` (ex.: `app` parado, erro de conexão, HTTP 5xx inesperado, baseline ausente/corrompida). **Um avaliador quebrado nunca conta como aprovado.**
- A saída imprime cada item com seu estado na baseline, estado atual e motivo detalhado de cada reprovação.
- O workflow `.github/workflows/gate.yml` sobe o ambiente limpo no GitHub Actions e executa `python3 evals/gate.py` em todo `push` e em todo `pull_request`.

## Consequências

- **Positivo:** Impede o retorno de qualquer um dos seis incidentes, garante proteção contra regressão nos 11 itens do `golden.jsonl` e nos itens de não-regressão, falha de forma visível se o ambiente ou avaliador quebrar e roda de forma idêntica na máquina local e no CI.
- **Negativo / trade-off:** Cada execução completa do gate leva cerca de 35–50 segundos por subir o stack e executar chamadas reais contra os containers simulados.
- **Operação:** Novos incidentes em produção devem ser convertidos em novos itens na suíte (`evals/suite_cases.json`), que passam a ser exigidos automaticamente como `NOVO -> PASS` sem regenerar `v1-baseline.json`.

## Evidência

- Comando local e no CI: `python3 evals/gate.py` (ou `python evals/gate.py`).
- Provas de funcionamento:
  - Aprovação na `main` (`exit 0`, 25/25 itens aprovados).
  - Reprovação contra `git checkout --no-overlay v1-baseline -- app` (`exit 1`, listando os itens de incidente e respectivos motivos).
  - Reprovação com `docker compose stop app` (`exit 1`, reportando erro de avaliador em todos os itens).
  - Links das execuções aprovada (na `main`) e reprovada (branch `ci/demo-gate-failure-inc01` revertendo INC-01) no GitHub Actions registrados no `README.md`.
- Implementação: `evals/run_suite.py`, `evals/suite_cases.json`, `evals/gate.py`, `.github/workflows/gate.yml`.
