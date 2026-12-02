"""
Testes do job de ingestão contra o Supabase real, com fontes de teste e
tudo dentro de uma transação desfeita no fim: não sobra nada no banco.
Sem DATABASE_URL, são pulados.

Rode a partir da RAIZ do projeto:

    python -m pytest testes/test_atualizar_dados.py -v
"""
import io
import os
import sys

import pytest
from pypdf import PdfWriter

RAIZ_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ_PROJETO)

import atualizar_dados as job
import banco_dados

FONTE = {"nome": "_teste_job", "titulo": "t", "url": "u", "orgao": "o", "codigo_ibge": None}


@pytest.fixture
def conexao():
    try:
        banco_dados.database_url()
    except RuntimeError:
        pytest.skip("DATABASE_URL não configurado")
    with banco_dados.conectar() as c:
        with c.transaction(force_rollback=True):
            yield c


def _chunks(conexao):
    return [l[0] for l in conexao.execute(
        "select c.texto from chunks c join fontes f on f.id = c.fonte_id where f.nome = %s order by c.chunk_index",
        (FONTE["nome"],),
    ).fetchall()]


def _ultimo_log(conexao):
    return conexao.execute(
        "select l.status from log_ingestao l join fontes f on f.id = l.fonte_id "
        "where f.nome = %s order by l.id desc limit 1", (FONTE["nome"],),
    ).fetchone()[0]


def _cnes_falso(monkeypatch, total, offset_e_pagina=True):
    """API do CNES simulada: `total` unidades do tipo 2, páginas de 20."""
    import json
    import re
    todas = [{"codigo_cnes": i, "nome_fantasia": f"USF {i}", "endereco_estabelecimento": "Rua", "numero_estabelecimento": "1",
              "bairro_estabelecimento": "B", "numero_telefone_estabelecimento": "", "endereco_email_estabelecimento": "",
              "descricao_turno_atendimento": "", "data_atualizacao": "2026-11-24",
              "estabelecimento_faz_atendimento_ambulatorial_sus": "SIM"} for i in range(total)]
    pedidos = []

    def baixar(url):
        pedidos.append(url)
        tipo, offset = int(re.search(r"tipo_unidade=(\d)", url)[1]), int(re.search(r"offset=(\d+)", url)[1])
        inicio = offset * 20 if offset_e_pagina else offset
        return json.dumps({"estabelecimentos": todas[inicio:inicio + 20] if tipo == 2 else []}).encode()

    monkeypatch.setattr(job, "baixar", baixar)
    return pedidos


def test_cnes_pagina_pelo_numero_da_pagina(monkeypatch):
    _cnes_falso(monkeypatch, 58)
    assert len(job.unidades_do_cnes("352900")) == 58


def test_cnes_com_offset_em_itens_tambem_termina(monkeypatch):
    # Se a API voltar ao formato antigo, as páginas se sobrepõem: não pode duplicar nem travar
    pedidos = _cnes_falso(monkeypatch, 58, offset_e_pagina=False)
    assert len(job.unidades_do_cnes("352900")) == 58
    assert len(pedidos) < 100


def test_queda_brusca_de_unidades_nao_apaga_o_banco(conexao, monkeypatch):
    conexao.execute("delete from unidades where codigo_ibge = '352900'")
    conexao.execute("insert into unidades (codigo_cnes, codigo_ibge, nome) select g, '352900', 'x' "
                    "from generate_series(1, 58) g")
    _cnes_falso(monkeypatch, 20)
    with pytest.raises(ValueError, match="20 unidades"):
        job.atualizar_unidades(conexao, "352900", "Marília")
    assert conexao.execute("select count(*) from unidades where codigo_ibge = '352900'").fetchone()[0] == 58


def test_segunda_execucao_nao_reindexa(conexao):
    assert job.sincronizar_fonte(conexao, FONTE, "hash1", lambda: ["um", "dois"]) == "atualizado"

    def nao_pode_rodar():
        raise AssertionError("não deveria reprocessar sem mudança")

    assert job.sincronizar_fonte(conexao, FONTE, "hash1", nao_pode_rodar) == "sem_mudanca"
    assert _ultimo_log(conexao) == "sem_mudanca"
    assert _chunks(conexao) == ["um", "dois"]


def test_conteudo_alterado_troca_os_chunks(conexao):
    job.sincronizar_fonte(conexao, FONTE, "hash1", lambda: ["um", "dois"])
    assert job.sincronizar_fonte(conexao, FONTE, "hash2", lambda: ["novo"]) == "atualizado"
    assert _chunks(conexao) == ["novo"]


def test_falha_mantem_a_versao_anterior(conexao):
    job.sincronizar_fonte(conexao, FONTE, "hash1", lambda: ["um"])

    def extrair_quebrado():
        raise ValueError("PDF mudou de layout")

    with pytest.raises(ValueError):
        job.sincronizar_fonte(conexao, FONTE, "hash2", extrair_quebrado)

    def gravar_quebrado(c):
        raise ValueError("falha no meio da gravação")

    with pytest.raises(ValueError):
        job.sincronizar_fonte(conexao, FONTE, "hash2", lambda: ["ruim"], gravar_quebrado)

    assert _chunks(conexao) == ["um"]
    hash_atual = conexao.execute("select hash_conteudo from fontes where nome = %s", (FONTE["nome"],)).fetchone()[0]
    assert hash_atual == "hash1"  # a próxima execução tenta de novo


def test_sem_conexao_so_vira_erro_com_coleta_velha(conexao):
    job.sincronizar_fonte(conexao, FONTE, "hash1", lambda: ["um"])
    assert job.coleta_recente(conexao, FONTE["nome"])
    conexao.execute("update fontes set coletado_em = now() - interval '31 days' where nome = %s", (FONTE["nome"],))
    assert not job.coleta_recente(conexao, FONTE["nome"])
    assert not job.coleta_recente(conexao, "_fonte_que_nao_existe")


def test_gravar_unidades_atualiza_e_remove_quem_saiu(conexao):
    base = {"codigo_ibge": "999999", "endereco": "", "bairro": "", "telefone": "",
            "email": "", "turno": "", "data_atualizacao": None}
    job.gravar_unidades(conexao, "999999", [{**base, "codigo_cnes": 991, "nome": "A"}, {**base, "codigo_cnes": 992, "nome": "B"}])
    job.gravar_unidades(conexao, "999999", [{**base, "codigo_cnes": 991, "nome": "A2"}])
    linhas = conexao.execute("select codigo_cnes, nome from unidades where codigo_ibge = '999999'").fetchall()
    assert linhas == [(991, "A2")]


def test_horarios_da_pagina():
    texto = ('UBS ALTO CAFEZAL “Dr. Francisco” Rua Paes Lemes nº 850 Fone: (14) 3454-9168 /3454-5831 E-mail: [email protected] '
             'Horário de Atendimento: das 07h às 17h   USF JK I e II Rua Y, 5 Fone: (14) 3415-2116 '
             'Horário de Atendimento: das 07h às 16h')
    unidades = job.horarios_da_pagina(texto)
    assert [u["nome"] for u in unidades] == ["UBS ALTO CAFEZAL", "USF JK I e II"]
    assert unidades[0]["telefones"] == {"34549168", "34545831"}
    assert unidades[0]["horario"] == "das 07h às 17h"


def test_horarios_com_i_e_ii_depois_do_homenageado():
    texto = ('USF COSTA E SILVA “Dr. Gustavo” - (I e II) Rua F nº 300 Fones: (14) 3451-5233 Horário de Atendimento: das 07h às 17h '
             'USF SEM HORARIO “Dr. X” Rua Y, 94 Fone: (14) 3454-1976 E-mail: [email protected] ')
    unidades = job.horarios_da_pagina(texto)
    assert [u["nome"] for u in unidades] == ["USF COSTA E SILVA I e II"]  # sem horário publicado, fica de fora


def test_casar_horarios_por_telefone_e_por_nome():
    unidades = [
        {"codigo_cnes": 1, "nome": "USF PRIMEIRO DE MAIO", "telefone": "14-34340381"},  # só o telefone bate
        {"codigo_cnes": 2, "nome": "USF JK", "telefone": ""},
        {"codigo_cnes": 3, "nome": "USF JK II", "telefone": ""},
        {"codigo_cnes": 4, "nome": "USF SEM PAR", "telefone": ""},
    ]
    pagina = [
        {"nome": "USF 1º DE MAIO", "telefones": {"34340381"}, "horario": "A"},
        {"nome": "USF JK I e II", "telefones": set(), "horario": "B"},
    ]
    assert job.casar_horarios(unidades, pagina) == {1: "A", 2: "B", 3: "B"}


def test_pdf_sem_texto_e_recusado():
    # É assim que estão os calendários atuais do gov.br: viraria índice vazio
    escritor = PdfWriter()
    escritor.add_blank_page(width=200, height=200)
    saida = io.BytesIO()
    escritor.write(saida)
    with pytest.raises(ValueError, match="caracteres"):
        job.texto_do_pdf(saida.getvalue())


def test_pagina_do_gov_sem_menu_nem_rodape():
    corpo = ('<html><nav>Ir para o menu de Navegação Licitações Concursos</nav><main id="main-content">'
             '<div id="content"><h1>O que é preciso?</h1><p>' + "Basta comparecer com o cartão de vacinação. " * 10 +
             '</p></div><div id="viewlet-below-content">Compartilhe</div></main><footer id="portal-footer">Redes sociais</footer>')
    texto = job.texto_de_pagina(corpo)
    assert texto.startswith("O que é preciso?")
    assert "menu" not in texto and "Compartilhe" not in texto and "Redes" not in texto
    with pytest.raises(ValueError, match="layout"):
        job.texto_de_pagina("<html>sem conteúdo</html>")


def test_faixa_de_horario_ignora_formato():
    assert job.faixa_horario("das 07h às 17h") == job.faixa_horario("de segunda à sexta-feira, das 07 às 17h") == "7h-17h"
    assert job.faixa_horario("das 08h às 15:40h") == "8h-15h40"
    assert job.faixa_horario("das 07h às 22h") != job.faixa_horario("das 07h às 17h")


def test_divergencia_entre_secretaria_e_portal():
    unidades = [
        {"codigo_cnes": 1, "nome": "UBS NOVA MARILIA", "horario": "das 07h às 17h"},
        {"codigo_cnes": 2, "nome": "UBS IGUAL", "horario": "das 07h às 17h"},
        {"codigo_cnes": 3, "nome": "UBS SO NO PORTAL", "horario": ""},
    ]
    portal = {1: "das 07h às 22h", 2: "de segunda à sexta-feira, das 07 às 17h", 3: "das 07h às 17h"}
    assert job.divergencias_de_horario(unidades, portal) == {
        1: "das 07h às 17h no site da Secretaria Municipal da Saúde; das 07h às 22h no portal da Prefeitura"}


def test_lista_de_whatsapp_da_prefeitura():
    texto = ("Prefeitura de Marília WhatsApp Unidades de Saúde ALTO CAFEZAL – (14) 3454-9168 "
             "J.K. l e ll – (14) 3415-2116 MARACÁ (PORTE III) – (14)3434-0067 TÓFFOLI – (14) 3417-7116 COMPARTILHAR")
    itens = job.whatsapp_da_pagina(texto)
    assert [i["nome"] for i in itens] == ["ALTO CAFEZAL", "J.K. I e II", "MARACÁ (PORTE III)", "TÓFFOLI"]
    assert itens[0] == {"nome": "ALTO CAFEZAL", "telefones": {"34549168"}, "whatsapp": "(14) 3454-9168"}
    unidades = [{"codigo_cnes": 9, "nome": "USF TOFOLI", "telefone": "14-34000000"},  # telefone do CNES diferente
                {"codigo_cnes": 8, "nome": "UBS ALTO CAFEZAL", "telefone": "(14)34549168"}]
    assert job.casar_horarios(unidades, itens, campo="whatsapp") == {8: "(14) 3454-9168", 9: "(14) 3417-7116"}
