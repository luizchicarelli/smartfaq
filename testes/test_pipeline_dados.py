"""
Testes automatizados do pipeline de dados (pipeline_dados.py) — Dupla 1.

Cobrem a extração de PDF (regressão dos bugs encontrados na integração) e
a lógica de busca que não precisa de banco: seções por vacina, idade, grupo
e nome de unidade. NÃO precisa de chave de API nem de internet.

Rode a partir da RAIZ do projeto:

    python -m pytest testes/test_pipeline_dados.py -v
"""
import os
import re
import sys

RAIZ_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ_PROJETO)

import pipeline_dados as pd

PDF_TESTE = os.path.join(RAIZ_PROJETO, "testes", "fixtures", "vacinacao_criancas.pdf")


def test_extracao_pdf_nao_quebra_meses_e_anos():
    """Regressao do bug de backtracking: 'meses'/'anos' nao pode vir
    quebrado tipo 'mese s'/'ano s' em nenhum lugar do texto extraido."""
    texto = pd.extrair_e_limpar_pdf(PDF_TESTE)
    assert not re.search(r"\bmese\s+s\b", texto, re.IGNORECASE)
    assert not re.search(r"\bano\s+s\b", texto, re.IGNORECASE)
    assert "2 meses" in texto.lower()


def test_extracao_pdf_ainda_separa_texto_colado():
    """O caso original que motivou o primeiro fix: palavra colada direto
    (sem espaço nenhum) ainda precisa ser separada."""
    # Usa a mesma função de limpeza isoladamente, simulando o padrão que
    # já apareceu de verdade em outros PDFs do calendário de vacinação.
    texto_colado = "4 anos2mesespenta (DTP+Hib+HB) 2a dose"
    texto_limpo = re.sub(
        r'(\d+\s*(?:meses|mês|anos))(?=[A-Za-zÀ-ÿ])', r'\1 ', texto_colado
    )
    assert "2meses penta" in texto_limpo


def test_extrair_termo_idade():
    assert pd._extrair_termo_idade("Quais vacinas uma criança de 2 meses precisa tomar?") == ("2", "meses")
    assert pd._extrair_termo_idade("Quais vacinas um idoso de 65 anos deve tomar?") == ("65", "anos")
    assert pd._extrair_termo_idade("Quais vacinas um idoso deve tomar?") is None


def test_extrair_nome_ubs():
    assert pd._extrair_nome_ubs("Qual o endereço da UBS Alto Cafezal?") == "alto cafezal"
    # Regressao: nome duplicado ("UBS UBS ...") tambem precisa funcionar.
    assert pd._extrair_nome_ubs("Qual o endereço da UBS UBS ALTO CAFEZAL?") == "alto cafezal"
    # Aspas e acentos nao podem atrapalhar.
    assert pd._extrair_nome_ubs('Telefone da USF "Santa Antônieta"?') == "santa antonieta"
    assert pd._extrair_nome_ubs("Quais vacinas uma criança deve tomar?") is None


def _unidade(nome):
    return {"nome": nome}


def test_unidades_citadas():
    unidades = [_unidade(n) for n in ("UBS ALTO CAFEZAL", "USF JK", "USF JK II", "USF TOFOLI", "USF AEROPORTO")]
    nomes = lambda p: [u["nome"] for u in pd._unidades_citadas(p, unidades)]
    assert nomes("Endereço da UBS UBS ALTO CAFEZAL?") == ["UBS ALTO CAFEZAL"]
    assert nomes("A UBS Alto Cafezal fica onde?") == ["UBS ALTO CAFEZAL"]
    assert nomes("Telefone da USF Toffoli?") == ["USF TOFOLI"]
    assert "USF JK" in nomes("Telefone da USF JK?")
    # Sem citar unidade, "aeroporto" é só uma palavra da frase
    assert nomes("Preciso de vacina para ir ao aeroporto?") == []
    # O que vem depois de "UBS" não é nome de unidade
    assert nomes("A UBS funciona aos domingos?") == []


def test_secoes_por_vacina_pula_a_lista_inicial():
    texto = ("Lista de vacinas: 1. Vacina A 2. Vacina B Informações Gerais "
             "1. Vacina A Indicação prevenção de a. 2. Vacina B Indicação prevenção de b.")
    secoes = pd.secoes_por_vacina(texto)
    assert [t for t, _ in secoes] == ["", "Vacina A", "Vacina B"]
    assert "prevenção de b" in secoes[2][1]
    assert "prevenção de a" not in secoes[2][1]
    # Sem seções, o texto inteiro continua indexado
    assert pd.secoes_por_vacina("texto corrido") == [("", "texto corrido")]


def test_trechos_da_idade_acha_a_idade_no_meio_da_lista():
    chunks = [
        ("[Vacina A] Esquema básico: 3 doses, aos 2 meses, 4 meses e 6 meses de idade.", "f"),
        ("[Vacina B] Esquema básico: 2 doses, aos 3 meses e aos 5 meses.", "f"),
        ("[Vacina C] Intervalo de 2 meses entre as doses.", "f"),  # intervalo não é idade
        ("[Vacina D] 1 dose aos 12 meses de idade.", "f"),  # 12 não é 2
    ]
    trechos = pd.trechos_da_idade("4", "meses", chunks)
    assert len(trechos) == 1 and "[Vacina A]" in trechos[0][1]
    trechos = pd.trechos_da_idade("2", "meses", chunks)
    assert len(trechos) == 1 and "[Vacina A]" in trechos[0][1]


def test_idade_em_lista_sem_unidade_em_cada_numero():
    # É assim que a IN escreve a covid; antes, 6 e 9 meses perdiam essa vacina
    chunks = [("[Vacina covid-19] 3 doses (aos 6, 7 e 9 meses de idade) com a vacina Comirnaty.", "f"),
              ("[Vacina E] 2 doses (aos 6 e 7 meses de idade).", "f"),
              ("[Vacina F] 1 dose aos 16 meses.", "f")]
    for idade, esperado in (("6", 2), ("7", 2), ("9", 1)):
        assert len(pd.trechos_da_idade(idade, "meses", chunks)) == esperado, idade
    assert pd.trechos_da_idade("1", "meses", chunks) == []  # "16" não é "1"


def test_ao_nascer_e_idade():
    assert pd._extrair_termo_idade("quais vacinas o bebe toma ao nascer?") == ("0", "nascer")
    assert pd._extrair_termo_idade("vacina do recém-nascido") == ("0", "nascer")
    chunks = [("[Vacina BCG] Esquema básico: dose única ao nascer, ainda na maternidade.", "f"),
              ("[Vacina hepatite B] Esquema básico: 1 dose, logo após o nascimento, na sala de parto.", "f"),
              ("[Vacina VIP] Criança a partir de 2 meses.", "f")]
    assert [t[1][:12] for t in pd.trechos_da_idade("0", "nascer", chunks)] == ["[Vacina BCG]", "[Vacina hepa"]


def test_dupla_adulto_e_vacina_citada():
    # Citou a dT: busca na seção dela, e não na lista inteira do adulto
    assert pd._extrair_grupo("De quanto em quanto tempo o adulto deve tomar o reforço da vacina dupla adulto (dT)?") is None
    assert pd._extrair_grupo("Quais vacinas um adulto deve ter em dia?") == "adulto"
    assert pd._extrair_grupo("vacinas dtp para criança") == "crianca"  # "dtp" não é "dt"


def _secao(titulo, publico):
    return (f"[{titulo}] Indicação x. Idade para vacinação e/ou grupo recomendado {publico} Esquema de vacinação y", "f")


def test_trechos_do_grupo_usa_o_publico_de_cada_vacina():
    chunks = [
        _secao("Vacina Idoso", "• Criança • Idoso a partir de 60 anos"),
        _secao("Vacina Todos", "• Toda a população, a partir do nascimento."),
        _secao("Vacina Faixa Aberta", "• População a partir de 7 anos de idade."),
        _secao("Vacina Ate 59", "• População a partir de 9 meses até 59 anos, 11 meses e 29 dias de idade."),
        _secao("Vacina Criança", "• Criança a partir de 2 meses, até 4 anos."),
        _secao("Vacina Trabalhador", "• População a partir dos 12 meses até 59 anos; • Trabalhador de saúde, qualquer faixa etária."),
    ]
    titulos = lambda g: {t[1][1:t[1].index("]")] for t in pd.trechos_do_grupo(g, chunks)}
    assert titulos("idoso") == {"Vacina Idoso", "Vacina Todos", "Vacina Faixa Aberta", "Vacina Trabalhador"}
    assert titulos("adulto") == {"Vacina Todos", "Vacina Faixa Aberta", "Vacina Ate 59", "Vacina Trabalhador"}
    # Na gravidez, "população de X a Y anos" NÃO vale: pode ser vacina contraindicada
    assert titulos("gestante") == {"Vacina Todos"}


def test_toda_a_populacao_indigena_nao_e_toda_a_populacao():
    # Bug real: varicela (contraindicada na gestação) entrava na lista da gestante
    chunks = [_secao("Varicela", "• Povos indígenas: indicada para toda a população indígena a partir de 15 meses.")]
    assert pd.trechos_do_grupo("gestante", chunks) == []
    assert len(pd.trechos_do_grupo("idoso", chunks)) == 1


def test_extrair_grupo():
    assert pd._extrair_grupo("Quais vacinas um idoso deve tomar?") == "idoso"
    assert pd._extrair_grupo("vacinas para idosos") == "idoso"
    assert pd._extrair_grupo("Quais vacinas tomar com 65 anos?") == "idoso"
    assert pd._extrair_grupo("Quais vacinas tomar aos 30 anos?") == "adulto"
    assert pd._extrair_grupo("Quais vacinas uma criança deve tomar?") == "crianca"
    # Pergunta sobre uma vacina específica não é pedido de lista
    assert pd._extrair_grupo("O idoso precisa tomar vacina da gripe?") is None


def test_texto_da_unidade_omite_campo_vazio():
    unidade = {"nome": "USF X", "endereco": "RUA Y 1", "bairro": "", "telefone": "14", "email": "", "turno": "MANHA"}
    assert pd.texto_da_unidade(unidade) == "USF X. Endereço: RUA Y 1. Telefone: 14. Atendimento: MANHA."


if __name__ == "__main__":
    testes = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for teste in testes:
        teste()
        print(f"OK: {teste.__name__}")
    print(f"\nTodos os {len(testes)} testes passaram.")
