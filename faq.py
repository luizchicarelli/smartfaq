"""
Perguntas frequentes com resposta pronta no banco (tabela respostas_faq).

A lista FAQ é escolhida pelo grupo: nada do que as pessoas digitam é guardado
(LGPD). O job gera as respostas que faltam (python faq.py ou no fim de
atualizar_dados.py) e o app só lê. Uma resposta vence quando alguma fonte muda.
"""
import os

import banco_dados

FAQ = [
    ("Vacinas", "Quais vacinas um idoso deve tomar?"),
    ("Vacinas", "Para quem é indicada a vacina da dengue?"),
    ("Vacinas", "Quem pode tomar a vacina do HPV?"),
    ("Vacinas", "Preciso levar algum documento para tomar vacina?"),
    ("Vacinas", "Onde posso me vacinar?"),
    ("Unidades e horários", "Onde fica o posto Jóquei Clube?"),
    ("Unidades e horários", "Qual o horário de atendimento das UBS de Marília?"),
    ("Unidades e horários", "A UBS funciona aos domingos?"),
]

# Erro de modelo ou de busca é passageiro: não pode virar resposta fixa
STATUS_GUARDAVEIS = {"respondida", "sem_evidencia"}

_VERSAO = "(select max(atualizado_em) from fontes)"


def respostas_validas(conexao) -> dict:
    """{pergunta: (resposta, dentro_escopo, pergunta_reformulada)} das respostas em dia."""
    linhas = conexao.execute(
        "select pergunta, resposta, dentro_escopo, pergunta_reformulada from respostas_faq "
        f"where versao_fontes is not distinct from {_VERSAO}"
    ).fetchall()
    return {p: (r, d, f) for p, r, d, f in linhas}


def gravar(conexao, pergunta: str, resultado) -> bool:
    if resultado.status not in STATUS_GUARDAVEIS:
        return False
    conexao.execute(
        "insert into respostas_faq (pergunta, resposta, dentro_escopo, pergunta_reformulada, versao_fontes) "
        f"values (%s, %s, %s, %s, {_VERSAO}) "
        "on conflict (pergunta) do update set resposta = excluded.resposta, "
        "dentro_escopo = excluded.dentro_escopo, pergunta_reformulada = excluded.pergunta_reformulada, "
        "versao_fontes = excluded.versao_fontes, gerado_em = now()",
        (pergunta, resultado.resposta, resultado.dentro_escopo, resultado.pergunta_reformulada),
    )
    return True


def gerar_faltantes(conexao, responder) -> str:
    """Gera só as que faltam ou venceram; `responder(pergunta)` devolve um ResultadoRAG."""
    conexao.execute("delete from respostas_faq where pergunta <> all(%s)", ([p for _, p in FAQ],))
    prontas = respostas_validas(conexao)
    faltam = [p for _, p in FAQ if p not in prontas]
    falhas = [p for p in faltam if not gravar(conexao, p, responder(p))]
    return f"{len(faltam) - len(falhas)} geradas, {len(prontas)} já prontas, {len(falhas)} com erro"


def gemini_api_key():
    return os.environ.get("GEMINI_API_KEY") or banco_dados.segredo("GEMINI_API_KEY")


def main() -> str:
    import pipeline_dados
    import rag

    chave = gemini_api_key()
    if not chave:
        return "sem GEMINI_API_KEY, respostas do FAQ não geradas"
    pipeline_dados.inicializar()
    llm = rag.criar_chamar_llm_gemini(chave, modelo=os.environ.get("GEMINI_MODEL") or banco_dados.segredo("GEMINI_MODEL"))
    with banco_dados.conectar() as conexao:
        return gerar_faltantes(
            conexao,
            lambda p: rag.responder_assistente(p, pipeline_dados.buscar, llm, reformular=llm),
        )


if __name__ == "__main__":
    print(f"[faq] {main()}")
