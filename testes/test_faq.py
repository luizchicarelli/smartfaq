"""
Catálogo e fluxo rascunho -> revisão -> público do FAQ e do calendário.

Os testes com banco usam o Supabase do projeto, mas só com registros FICTÍCIOS:
itens e fontes "teste-<execução>-...", fora do catálogo público e com fonte de um
município inexistente (999999), que nenhuma tela lê. A limpeza apaga só o que
tem o prefixo da execução, e uma foto das linhas reais confere que nada delas mudou.
Sem DATABASE_URL, são pulados.

    python -m pytest testes/test_faq.py -v
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import banco_dados  # noqa: E402
import faq  # noqa: E402
from rag import ResultadoRAG  # noqa: E402

EXECUCAO = uuid.uuid4().hex[:8]
PREFIXO = f"teste-{EXECUCAO}-"
CHECK_OK = {p: True for p in faq.CHECKLIST}


# ------------------------------------------------------------------ catálogo (sem rede)

def test_catalogo_tem_12_perguntas_2_atalhos_e_19_marcos():
    assert len(faq.FAQ) == 12 and len({i for i, _ in faq.FAQ}) == 12
    assert all(i in faq.ITENS and c in faq.CATEGORIAS for i, c in faq.FAQ)
    assert len(faq.ATALHOS) == 2 and all(i in dict(faq.FAQ) for i, _ in faq.ATALHOS)
    marcos = [(f, m, i) for f, _, _, ms in faq.CALENDARIO for m, _, i in ms]
    assert len(marcos) == 19
    assert len({(f, m) for f, m, _ in marcos}) == 19
    assert all(i in faq.ITENS for _, _, i in marcos)
    assert [len(ms) for _, _, _, ms in faq.CALENDARIO] == [10, 2, 2, 2, 3]


def test_faq_e_calendario_compartilham_o_mesmo_item():
    assert faq.marco_do_item("bebe-2-meses") == ("crianca", "2-meses")
    assert faq.marco_do_item("hpv") == ("jovem", "hpv")
    # 12 + 19 - 2 compartilhados = 29 conteúdos para gerar e revisar
    assert len(faq.ITENS) == 29
    assert set(faq.FASE_DA_PERGUNTA_AMPLA.values()) <= {f for f, *_ in faq.CALENDARIO}


def test_vacinacao_exige_revisao_profissional_e_unidade_nao():
    assert "crianca-ao-nascer" in faq.EXIGE_REVISAO_PROFISSIONAL
    assert "gestante" in faq.EXIGE_REVISAO_PROFISSIONAL
    assert "joquei" not in faq.EXIGE_REVISAO_PROFISSIONAL


def test_versao_muda_com_texto_ou_fonte():
    base = {"pergunta": "p", "resposta": "r", "status": "respondida", "pergunta_reformulada": None,
            "fontes_versao": {"f": "2026-01-01"}}
    assert faq.versao_do_rascunho(base) != faq.versao_do_rascunho({**base, "resposta": "r2"})
    assert faq.versao_do_rascunho(base) != faq.versao_do_rascunho({**base, "fontes_versao": {"f": "2026-01-02"}})


def test_vigencia_por_fonte():
    assert faq.vigente({"a": "1"}, {"a": "1", "b": "2"})
    assert not faq.vigente({"a": "1"}, {"a": "9"})
    assert not faq.vigente({}, {"a": "1"})
    assert not faq.vigente({"?": ""}, {"a": "1"})


# ------------------------------------------------------------------ banco (registros fictícios)

def _conectar():
    return banco_dados.conectar()


@pytest.fixture(scope="module")
def conexao():
    try:
        banco_dados.database_url()
    except RuntimeError:
        pytest.skip("DATABASE_URL não configurado")
    with _conectar() as c:
        foto = _foto_real(c)
        yield c
        _limpar(c, PREFIXO)
        assert _foto_real(c) == foto, "uma linha real mudou durante os testes"


def _foto_real(c):
    """Tudo que não é de teste em respostas_faq e revisoes_faq."""
    return (
        c.execute("select * from respostas_faq where item is null or item not like 'teste-%' order by pergunta").fetchall(),
        c.execute("select * from revisoes_faq where item not like 'teste-%' order by id").fetchall(),
    )


def _limpar(c, prefixo):
    """Apaga só o que começa com o prefixo daquela execução."""
    filtro = prefixo.replace("_", r"\_") + "%"
    for tabela, coluna in (("rascunhos_faq", "item"), ("respostas_faq", "item"), ("revisoes_faq", "item"),
                           ("fontes", "nome")):
        c.execute(f"delete from {tabela} where {coluna} like %s", (filtro,))


def _fonte(c, nome):
    c.execute(
        "insert into fontes (nome, titulo, url, orgao, codigo_ibge, hash_conteudo, coletado_em, atualizado_em) "
        "values (%s, 'Fonte fictícia de teste', 'https://exemplo.invalid', 'teste', '999999', 'x', now(), now())",
        (nome,),
    )


def _mudar_fonte(c, nome):
    c.execute("update fontes set atualizado_em = atualizado_em + interval '1 second' where nome = %s", (nome,))


def _responder(fonte, texto="Resposta fictícia"):
    return lambda pergunta: ResultadoRAG(f"{texto} {EXECUCAO}", [fonte], "respondida", "hibrido", True)


def _novo_item(c, nome, prefixo=PREFIXO):
    item, fonte = f"{prefixo}{nome}", f"{prefixo}{nome}-fonte"
    _fonte(c, fonte)
    return item, f"Pergunta fictícia {item}", fonte


def _ler(c, item):
    return faq.versao_do_rascunho(faq._rascunho(c, item))


def test_rascunho_nunca_e_publico(conexao):
    item, pergunta, fonte = _novo_item(conexao, "rascunho")
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte)) == "gerado"
    assert faq.respostas_publicas(conexao, [item]) == {}
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte)) == "pendente"  # não gera de novo


def test_aprova_so_a_versao_lida(conexao):
    item, pergunta, fonte = _novo_item(conexao, "versao")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Versão A"))
    versao_a = _ler(conexao, item)                       # o revisor leu A
    _mudar_fonte(conexao, fonte)                         # a fonte mudou...
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Versão B")) == "gerado"  # ...job gera B
    assert faq.aprovar(conexao, item, versao_a, "Revisor Fictício", CHECK_OK) == "versao_mudou"
    assert faq.respostas_publicas(conexao, [item]) == {}
    assert faq._publicada(conexao, item) is None
    assert "Versão B" in faq._rascunho(conexao, item)["resposta"]  # B segue pendente
    assert conexao.execute("select count(*) from revisoes_faq where item = %s", (item,)).fetchone()[0] == 0


def test_aprovacao_publica_e_registra_junto(conexao):
    item, pergunta, fonte = _novo_item(conexao, "aprova")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    assert faq.aprovar(conexao, item, _ler(conexao, item), "", CHECK_OK) == "sem_revisor"
    assert faq.aprovar(conexao, item, _ler(conexao, item), "Revisor", {**CHECK_OK, faq.CHECKLIST[0]: False}) \
        == "checklist_incompleto"
    versao = _ler(conexao, item)
    assert faq.aprovar(conexao, item, versao, "Revisor Fictício", CHECK_OK) == "publicada"
    publica = faq.respostas_publicas(conexao, [item])[item]
    assert publica["resposta"].endswith(EXECUCAO) and publica["fontes"][0]["nome"] == fonte
    historico = conexao.execute("select acao, versao, revisor from revisoes_faq where item = %s", (item,)).fetchall()
    assert historico == [("aprovada", versao, "Revisor Fictício")]
    assert faq._rascunho(conexao, item) is None


def test_revisao_profissional_separada(conexao):
    item, pergunta, fonte = _novo_item(conexao, "profissional")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    versao = _ler(conexao, item)
    assert faq.registrar_revisao_profissional(conexao, item, versao, "Dra. Fictícia") == "falta_aprovacao_editorial"
    assert faq.aprovar(conexao, item, versao, "Revisor Fictício", CHECK_OK, exige_profissional=True) \
        == "aguardando_profissional"
    assert faq.respostas_publicas(conexao, [item]) == {}  # aprovado só pelo grupo: invisível
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte)) == "pendente"
    assert faq.registrar_revisao_profissional(conexao, item, versao, "Dra. Fictícia, CRM 0") == "publicada"
    publica = faq.respostas_publicas(conexao, [item])[item]
    assert publica["revisao_profissional_em"] is not None


def test_mudar_uma_fonte_so_invalida_quem_a_usou(conexao):
    marco, p1, f1 = _novo_item(conexao, "marco")
    unidade, p2, f2 = _novo_item(conexao, "unidade")
    for item, pergunta, fonte in ((marco, p1, f1), (unidade, p2, f2)):
        faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
        faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    _mudar_fonte(conexao, f2)  # ex.: mudou o WhatsApp de uma UBS
    publicas = faq.respostas_publicas(conexao, [marco, unidade])
    assert marco in publicas and unidade not in publicas  # unidade: "Resposta em atualização"
    assert faq.garantir_rascunho(conexao, marco, p1, _responder(f1)) == "publicada"  # o marco não é gerado de novo
    assert faq.garantir_rascunho(conexao, unidade, p2, _responder(f2, "Nova")) == "gerado"
    assert faq._publicada(conexao, unidade)["resposta"].startswith("Resposta fictícia")  # publicada intacta


_SCRIPT_JOB = """
import sys, time
sys.path.insert(0, {raiz!r})
import banco_dados, faq
from rag import ResultadoRAG
def responder(p):
    open({contador!r}, "a").write("job\\n")
    time.sleep({espera})
    return ResultadoRAG("Resposta fictícia do job", [{fonte!r}], "respondida", "hibrido", True)
with banco_dados.conectar() as c:
    print(faq.garantir_rascunho(c, {item!r}, {pergunta!r}, responder))
"""


def _job(tmp_path, item, pergunta, fonte, espera):
    contador = str(tmp_path / f"{item}.txt")
    codigo = _SCRIPT_JOB.format(raiz=RAIZ, contador=contador, espera=espera, fonte=fonte, item=item, pergunta=pergunta)
    return subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True), contador


def test_duas_sessoes_e_o_job_geram_uma_vez_so(conexao, tmp_path):
    item, pergunta, fonte = _novo_item(conexao, "concorrencia")
    job, contador = _job(tmp_path, item, pergunta, fonte, espera=4)
    resultados = []

    def sessao():
        def responder(p):
            open(contador, "a").write("sessao\n")
            time.sleep(4)
            return ResultadoRAG("Resposta fictícia da sessão", [fonte], "respondida", "hibrido", True)
        with _conectar() as c:
            resultados.append(faq.garantir_rascunho(c, item, pergunta, responder))

    sessoes = [threading.Thread(target=sessao) for _ in range(2)]
    for s in sessoes:
        s.start()
    for s in sessoes:
        s.join()
    resultados.append(job.communicate(timeout=60)[0].strip())
    chamadas = open(contador).read().split()
    assert len(chamadas) == 1, (chamadas, resultados)
    assert resultados.count("gerado") == 1
    assert set(resultados) <= {"gerado", "em_geracao", "pendente"}


def test_geracao_interrompida_nao_grava_nada_e_retoma(conexao, tmp_path):
    item, pergunta, fonte = _novo_item(conexao, "interrompe")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    publicada_antes = faq._publicada(conexao, item)
    _mudar_fonte(conexao, fonte)  # a publicada vence: precisa de rascunho novo
    job, contador = _job(tmp_path, item, pergunta, fonte, espera=60)
    for _ in range(50):  # espera o job entrar na geração (ele anota antes de dormir)
        if os.path.exists(contador):
            break
        time.sleep(0.3)
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte)) == "em_geracao"
    job.kill()
    job.wait()
    assert faq._rascunho(conexao, item) is None                    # nada parcial
    assert faq._publicada(conexao, item) == publicada_antes        # publicada intacta
    for _ in range(30):  # o Postgres solta o lock quando a conexão do processo morto cai
        estado = faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Retomada"))
        if estado != "em_geracao":
            break
        time.sleep(1)
    assert estado == "gerado"
    assert "Retomada" in faq._rascunho(conexao, item)["resposta"]


def test_limpeza_so_apaga_a_propria_execucao(conexao):
    outra = f"teste-{EXECUCAO}x-"  # outra execução: aprovação "legítima" já existente
    legit, p_legit, f_legit = _novo_item(conexao, "legitima", prefixo=outra)
    faq.garantir_rascunho(conexao, legit, p_legit, _responder(f_legit))
    faq.aprovar(conexao, legit, _ler(conexao, legit), "Revisora Legítima", CHECK_OK)
    antes = (faq._publicada(conexao, legit),
             conexao.execute("select * from revisoes_faq where item = %s", (legit,)).fetchall())

    deste, p, f = _novo_item(conexao, "descartavel")
    faq.garantir_rascunho(conexao, deste, p, _responder(f))
    _limpar(conexao, PREFIXO)

    depois = (faq._publicada(conexao, legit),
              conexao.execute("select * from revisoes_faq where item = %s", (legit,)).fetchall())
    assert depois == antes  # texto, revisor, data e histórico intactos
    assert antes[0]["revisado_por"] == "Revisora Legítima" and len(antes[1]) == 1
    assert faq._rascunho(conexao, deste) is None
    _limpar(conexao, outra)


def test_leitura_publica_ignora_item_fora_do_catalogo(conexao):
    item, pergunta, fonte = _novo_item(conexao, "fora")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    assert item in faq.respostas_publicas(conexao, [item])
    assert item not in faq.respostas_publicas(conexao)  # a tela só pede itens do catálogo
    publicas = json.dumps(faq.respostas_publicas(conexao), default=str)
    assert EXECUCAO not in publicas


def test_aprovacao_em_lote_registra_o_lote_e_respeita_a_revisao_profissional(conexao, monkeypatch):
    comum, p1, f1 = _novo_item(conexao, "lote-comum")
    vacina, p2, f2 = _novo_item(conexao, "lote-vacina")
    sem_rascunho = f"{PREFIXO}lote-vazio"
    for item, pergunta, fonte in ((comum, p1, f1), (vacina, p2, f2)):
        faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    monkeypatch.setattr(faq, "EXIGE_REVISAO_PROFISSIONAL", faq.EXIGE_REVISAO_PROFISSIONAL | {vacina})
    itens = [comum, vacina, sem_rascunho]
    assert faq.aprovar_em_lote(conexao, "", "motivo", itens=itens) == {"sem_revisor_ou_motivo": 1}
    assert faq.aprovar_em_lote(conexao, "Revisor Fictício", "teste", itens=itens) == \
        {"publicada": 1, "aguardando_profissional": 1, "sem_rascunho": 1}
    assert set(faq.respostas_publicas(conexao, itens)) == {comum}
    # Dispensa explícita: a vacina vai ao público e a nota registra a dispensa
    assert faq.aprovar_em_lote(conexao, "Revisor Fictício", "teste", dispensar_profissional=True, itens=[vacina]) \
        == {"publicada": 1}
    assert set(faq.respostas_publicas(conexao, itens)) == {comum, vacina}
    notas = [n for (n,) in conexao.execute("select nota from revisoes_faq where item = %s order by id", (vacina,))]
    assert all("Aprovação em lote" in n for n in notas) and "Revisão profissional dispensada." in notas[-1]


def test_refazer_gera_novo_rascunho_sem_mexer_na_publicada(conexao):
    item, pergunta, fonte = _novo_item(conexao, "refazer")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Antiga"))
    faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Nova")) == "publicada"
    assert faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte, "Nova"), refazer=True) == "gerado"
    assert faq.respostas_publicas(conexao, [item])[item]["resposta"].startswith("Antiga")  # até aprovar a nova
    faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    assert faq.respostas_publicas(conexao, [item])[item]["resposta"].startswith("Nova")


def test_pergunta_trocada_no_catalogo_vira_em_atualizacao(conexao, monkeypatch):
    item, pergunta, fonte = _novo_item(conexao, "troca")
    faq.garantir_rascunho(conexao, item, pergunta, _responder(fonte))
    faq.aprovar(conexao, item, _ler(conexao, item), "Revisor Fictício", CHECK_OK)
    monkeypatch.setitem(faq.ITENS, item, pergunta)
    assert item in faq.respostas_publicas(conexao, [item])
    monkeypatch.setitem(faq.ITENS, item, pergunta + " (nova redação)")
    assert faq.respostas_publicas(conexao, [item]) == {}
    assert faq.garantir_rascunho(conexao, item, faq.ITENS[item], _responder(fonte)) == "gerado"
