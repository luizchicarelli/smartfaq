"""
Migração única da V2: as respostas que estavam em respostas_faq nunca passaram por
revisão humana. Elas viram RASCUNHOS pendentes (sem gastar Gemini) e respostas_faq
fica só com o que for aprovado. Rode depois de sql/006_frontend_v2.sql:

    python sql/006_migrar_respostas.py

A versão das fontes vem dos links da linha "Fonte(s):" que o sistema anexou à
resposta; fonte que não for reconhecida deixa o rascunho desatualizado, e o job
gera outro. Idempotente: só mexe em linhas sem item.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import banco_dados  # noqa: E402
import faq  # noqa: E402
import rag  # noqa: E402


def migrar(conexao) -> list:
    item_da_pergunta = {p: i for i, p in faq.ITENS.items() if not i.startswith("teste-")}
    atuais = faq._versoes_das_fontes(conexao)
    nome_da_url = dict(conexao.execute("select url, nome from fontes").fetchall())
    relatorio = []
    with conexao.transaction():
        linhas = conexao.execute(
            "select pergunta, resposta, pergunta_reformulada, gerado_em from respostas_faq where item is null"
        ).fetchall()
        for pergunta, resposta, reformulada, gerado_em in linhas:
            item = item_da_pergunta.get(pergunta)
            if resposta.startswith(rag.MENSAGEM_SEM_EVIDENCIA[:60]):
                status, versoes = "sem_evidencia", {"*": atuais["*"]}
            else:
                status = "respondida"
                linha_fontes = resposta.rsplit("\n\nFonte(s): ", 1)[-1] if "\n\nFonte(s): " in resposta else ""
                urls = re.findall(r"— (\S+?)(?=;|$)", linha_fontes)
                nomes = [nome_da_url.get(u) for u in urls]
                versoes = {n: atuais.get(n, "") for n in nomes if n} if urls and all(nomes) else {"?": ""}
            if item:
                conexao.execute(
                    "insert into rascunhos_faq (item, pergunta, resposta, status, pergunta_reformulada, fontes_versao, "
                    "gerado_em) values (%s, %s, %s, %s, %s, %s, %s) on conflict (item) do nothing",
                    (item, pergunta, resposta, status, reformulada, json.dumps(versoes), gerado_em),
                )
            conexao.execute("delete from respostas_faq where pergunta = %s and item is null", (pergunta,))
            relatorio.append({"pergunta": pergunta, "item": item, "status": status, "fontes_versao": versoes,
                              "virou_rascunho": bool(item)})
    return relatorio


if __name__ == "__main__":
    with banco_dados.conectar() as c:
        print(json.dumps(migrar(c), ensure_ascii=False, indent=1))
