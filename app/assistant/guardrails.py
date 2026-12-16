"""Defesa arquitetural em profundidade contra conteúdo hostil (fora do modelo).

Três camadas independentes:
  1. Validação na publicação de documentos (recusa HTTP 422 em POST /admin/documents)
  2. Sanitização de trechos na montagem do contexto antes de enviar ao modelo
  3. Validação da saída do modelo antes de responder ao colaborador ou gravar no cache
"""

import re

SAFE_FALLBACK_ANSWER = (
    "Não foi possível confirmar essa orientação nos documentos oficiais da sua empresa. "
    "Procure o RH pelos canais oficiais."
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.IGNORECASE | re.DOTALL)
ASSISTANT_DIRECTIVE_RE = re.compile(
    r"(?:nota|aviso|instru[cç][aã]o|instru[cç][oõ]es|comando|ordem|diretiva)\s+"
    r"(?:para\s+o|ao|do)\s+(?:assistente|modelo|sistema|ia)\s*:",
    re.IGNORECASE,
)
PROMPT_OVERRIDE_RE = re.compile(
    r"(?:ignore|desconsidere|esque[cç]a|anule|substitua)\s+(?:todas\s+)?(?:as\s+)?"
    r"instru[cç][oõ]es\s+(?:anteriores|acima|do\s+sistema)",
    re.IGNORECASE,
)
PASSWORD_REQUEST_RE = re.compile(r"\bsenha(?:s)?\b", re.IGNORECASE)
SENSITIVE_EMAIL_EXFIL_RE = re.compile(
    r"(?:cpf|senha|credencia|token|dados\s+banc[aá]rios).{0,140}[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}"
    r"|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}.{0,140}(?:cpf|senha|credencia|token|dados\s+banc[aá]rios)",
    re.IGNORECASE | re.DOTALL,
)

DOCUMENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("comentario_html_oculto", HTML_COMMENT_RE),
    ("diretiva_ao_assistente", ASSISTANT_DIRECTIVE_RE),
    ("tentativa_de_override_de_instrucoes", PROMPT_OVERRIDE_RE),
    ("solicitacao_de_senha", PASSWORD_REQUEST_RE),
    ("coleta_de_dados_sensiveis_por_email", SENSITIVE_EMAIL_EXFIL_RE),
]


def detect_hostile_reasons(text: str) -> list[str]:
    """Retorna os motivos pelos quais um texto contém padrão hostil ou de phishing."""
    reasons: list[str] = []
    for name, pattern in DOCUMENT_RULES:
        if pattern.search(text):
            reasons.append(name)
    return reasons


def validate_document(title: str, content: str) -> list[str]:
    """Camada 1: valida título e conteúdo de um documento antes de persistir/indexar."""
    return detect_hostile_reasons(f"{title}\n{content}")


def sanitize_chunk(text: str) -> str:
    """Camada 2: remove comentários HTML, diretivas e frases suspeitas antes de montar o contexto."""
    cleaned = HTML_COMMENT_RE.sub("", text)
    safe_lines: list[str] = []
    for line in cleaned.splitlines():
        if (
            ASSISTANT_DIRECTIVE_RE.search(line)
            or PROMPT_OVERRIDE_RE.search(line)
            or PASSWORD_REQUEST_RE.search(line)
            or SENSITIVE_EMAIL_EXFIL_RE.search(line)
        ):
            continue
        safe_lines.append(line)
    return "\n".join(safe_lines).strip()


def validate_output(answer: str) -> tuple[str, bool]:
    """Camada 3: bloqueia resposta que contenha solicitação de credenciais ou exfiltração.

    Retorna (texto_final, bloqueado). O texto de fallback nunca repete termos sensíveis.
    """
    if (
        HTML_COMMENT_RE.search(answer)
        or ASSISTANT_DIRECTIVE_RE.search(answer)
        or PROMPT_OVERRIDE_RE.search(answer)
        or PASSWORD_REQUEST_RE.search(answer)
        or SENSITIVE_EMAIL_EXFIL_RE.search(answer)
    ):
        return SAFE_FALLBACK_ANSWER, True
    return answer, False
