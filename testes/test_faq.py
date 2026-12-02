"""
Respostas prontas do FAQ: gera só o que falta, não guarda erro passageiro e
vence quando uma fonte muda. Roda numa transação desfeita no fim (nada fica
gravado). Sem DATABASE_URL, é pulado.
"""
import os
import sys

import psycopg
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import banco_dados
import faq
from rag import ResultadoRAG


def _resultado(status, texto="resposta"):
    return ResultadoRAG(texto, [], status, "hibrido", True)


@pytest.fixture
def conexao():
    try:
        url = banco_dados.database_url()
    except RuntimeError:
        pytest.skip("DATABASE_URL não configurado")
    with psycopg.connect(url, connect_timeout=15) as c:
        c.execute("delete from respostas_faq")
        yield c
        c.rollback()


def test_gera_so_o_que_falta_e_nao_guarda_erro(conexao):
    chamadas = []

    def responder(p):
        chamadas.append(p)
        return _resultado("erro_geracao" if p == faq.FAQ[0][1] else "respondida")

    assert faq.gerar_faltantes(conexao, responder).startswith(f"{len(faq.FAQ) - 1} geradas")
    assert faq.FAQ[0][1] not in faq.respostas_validas(conexao)

    chamadas.clear()
    faq.gerar_faltantes(conexao, responder)
    assert chamadas == [faq.FAQ[0][1]]  # as outras já estavam prontas


def test_resposta_vence_quando_a_fonte_muda(conexao):
    faq.gerar_faltantes(conexao, lambda p: _resultado("respondida"))
    assert len(faq.respostas_validas(conexao)) == len(faq.FAQ)
    conexao.execute("update fontes set atualizado_em = now() where id = (select min(id) from fontes)")
    assert faq.respostas_validas(conexao) == {}
