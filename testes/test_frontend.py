"""
Regras da interface V2 que não precisam de rede nem de banco: busca do diretório,
ficha "Antes de ir", link compartilhado e a apresentação de cada situação do RAG.

    python -m pytest testes/test_frontend.py -v
"""
import datetime as dt
import os
import re
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import diretorio  # noqa: E402
import telas  # noqa: E402

FONTES = {
    "cnes_unidades_352900": {"titulo": "CNES", "url": "https://cnes", "atualizado_em": dt.datetime(2026, 11, 24)},
    "prefeitura_horarios_352900": {"titulo": "Secretaria", "url": "https://sec", "atualizado_em": dt.datetime(2026, 11, 24)},
    "prefeitura_portal_unidades_352900": {"titulo": "Portal", "url": "https://portal", "atualizado_em": dt.datetime(2026, 12, 2)},
    "prefeitura_whatsapp_352900": {"titulo": "WhatsApp", "url": "https://wa", "atualizado_em": dt.datetime(2026, 12, 2)},
}


def _unidade(**extra):
    base = {"codigo_cnes": 2048760, "nome": "UBS NOVA MARILIA", "endereco": "MEM DE SA 360", "bairro": "NOVA MARILIA",
            "telefone": "34511726", "email": "", "turno": "ATENDIMENTOS NOS TURNOS DA MANHA E A TARDE",
            "data_atualizacao": dt.date(2026, 6, 30), "horario": "das 07h às 17h", "horario_divergente": "",
            "whatsapp": "", "latitude": -22.2486, "longitude": -49.9258}
    return {**base, **extra}


def test_busca_ignora_acento_maiuscula_e_o_y_do_cnes():
    assert diretorio.normalizar("Jóquei") == diretorio.normalizar("joquei") == diretorio.normalizar("JÓQUEI") \
        == diretorio.normalizar("JOQUEY") == "joquei"
    lista = [_unidade(codigo_cnes=1, nome="USF JOQUEY CLUBE", bairro="JOQUEY CLUBE"), _unidade(codigo_cnes=2)]
    for termo in ("Jóquei", "joquei", "JÓQUEI", "  jóquei  "):
        assert [u["codigo_cnes"] for u in diretorio.filtrar(lista, termo)] == [1]
    assert diretorio.filtrar(lista, "inexistente") == []


def test_ubs_usf_e_grafia():
    assert diretorio.tipo("UBS ALTO CAFEZAL") == "UBS" and diretorio.tipo("USF TOFOLI") == "USF"
    assert diretorio.tipo("CENTRO DE SAUDE X") == "Unidade"
    assert diretorio.grafia("USF JARDIM AMERICA IV") == "USF Jardim America IV"
    assert diretorio.grafia("USF COSTA E SILVA") == "USF Costa e Silva"


def test_posicao_fora_do_municipio_vai_para_conferir():
    assert diretorio.posicao_valida(_unidade())
    assert not diretorio.posicao_valida(_unidade(latitude=-21.9345, longitude=-50.5205))  # USF Aeroporto no CNES
    assert not diretorio.posicao_valida(_unidade(latitude=None))


def test_link_compartilhado_so_tem_a_ficha():
    url = "http://localhost:8501/unidades?origem=calendario&fase=crianca&marco=2-meses&busca=joquei&modo=mapa&unidade=1"
    assert diretorio.link_da_ficha(url, 2048779) == "http://localhost:8501/unidades?unidade=2048779"
    nuvem = "https://smartfaqfpa.streamlit.app/~/+/unidades?busca=joquei"
    assert diretorio.link_da_ficha(nuvem, 7) == "https://smartfaqfpa.streamlit.app/unidades?unidade=7"
    assert diretorio.link_da_ficha("https://smartfaqfpa.streamlit.app/", 7) == \
        "https://smartfaqfpa.streamlit.app/unidades?unidade=7"


def test_ficha_e_texto_concordam_com_horario_divergente():
    u = _unidade(horario_divergente="das 07h às 17h no site da Secretaria; das 07h às 22h no portal da Prefeitura")
    campos = diretorio.campos_da_ficha(u, FONTES)
    valor = {c["campo"]: c for c in campos}
    assert valor["Atendimento da unidade"]["valor"] == diretorio.HORARIO_DIVERGENTE
    assert valor["Atendimento da unidade"]["fonte"] == "Portal"
    assert valor["Sala de vacinação"]["valor"] == diretorio.SALA_SEM_FONTE
    texto = diretorio.texto_compartilhado(u, campos, "http://x/unidades?unidade=2048760")
    assert "Atendimento da unidade: Horário a confirmar com a unidade (das 07h às 17h" in texto
    assert "22h" in texto and "Sala de vacinação: A confirmar com a unidade" in texto
    for nome in ("Telefone", "Sala de vacinação"):
        assert f"{nome}: {valor[nome]['valor']}" in texto


def test_telefone_e_whatsapp_diferentes_aparecem_como_canais_distintos():
    u = _unidade(nome="USF TOFOLI", telefone="14-34177116", whatsapp="(14) 3425-6800")  # dado fictício
    valor = {c["campo"]: c for c in diretorio.campos_da_ficha(u, FONTES)}
    assert valor["Telefone"]["valor"] == "(14) 3417-7116" and valor["Telefone"]["fonte"] == "CNES"
    assert valor["WhatsApp"]["valor"] == "(14) 3425-6800" and valor["WhatsApp"]["fonte"] == "WhatsApp"
    assert valor["WhatsApp"]["detalhe"] == "Número diferente do telefone."
    texto = diretorio.texto_compartilhado(u, list(valor.values()), "http://x/unidades?unidade=1")
    assert "Telefone: (14) 3417-7116" in texto and "WhatsApp: (14) 3425-6800" in texto
    mesmo = {c["campo"]: c for c in diretorio.campos_da_ficha(_unidade(whatsapp="(14) 3451-1726"), FONTES)}
    assert mesmo["WhatsApp"]["detalhe"] == "Mesmo número do telefone."


def test_sem_horario_publicado():
    valor = {c["campo"]: c for c in diretorio.campos_da_ficha(_unidade(horario=""), FONTES)}
    assert valor["Atendimento da unidade"]["valor"] == diretorio.HORARIO_SEM_FONTE
    assert "Turno no CNES" in valor["Atendimento da unidade"]["detalhe"]


def test_texto_compartilhado_so_com_dados_publicos():
    u = _unidade()
    texto = diretorio.texto_compartilhado(u, diretorio.campos_da_ficha(u, FONTES), "http://x/unidades?unidade=2048760")
    links = re.findall(r"https?://\S+", texto)
    assert all("busca" not in l and "fase" not in l and "origem" not in l for l in links)


def test_separar_fontes_do_texto():
    assert diretorio.separar_fontes("Texto.\n\nFonte(s): A — https://a") == ("Texto.", "A — https://a")
    assert diretorio.separar_fontes("Só texto") == ("Só texto", "")


def test_toda_situacao_do_rag_tem_apresentacao():
    codigo = open(os.path.join(RAIZ, "rag.py"), encoding="utf-8").read()
    situacoes = set(re.findall(r'status="(\w+)"', codigo)) | set(re.findall(r'ResultadoRAG\([^)]*?"(\w+)", "nenhum"', codigo))
    assert situacoes >= {"respondida", "sem_evidencia", "fora_escopo", "erro_busca", "erro_geracao", "erro_modelo"}
    assert situacoes <= set(telas.ESTADOS)
    assert {"em_atualizacao", "indisponivel"} <= set(telas.ESTADOS)
    assert all(e["tom"] in ("normal", "aviso", "erro") and e["titulo"] for e in telas.ESTADOS.values())
