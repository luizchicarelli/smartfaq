"""
As páginas do SmartFAQ V2: Perguntar (com FAQ e fontes), Calendário, Unidades (com a
ficha "Antes de ir"), Perguntas frequentes e Fontes. app.py só monta a navegação.

- Conteúdo editorial (FAQ, atalhos, calendário) vem só de faq.respostas_publicas:
  aprovado, vigente e do catálogo. Esta tela nunca gera nem lê rascunho.
- A consulta livre passa pelo RAG na hora. O texto digitado fica só na sessão de
  quem perguntou: não vai para cache compartilhado, log nem URL (LGPD).
- O estado de calendário e unidades fica na URL (?fase=&marco=, ?busca=&modo=&unidade=),
  para o Voltar do navegador e o link aberto em outra aba funcionarem.
"""
import os
import re
import threading
import time
from urllib.parse import quote

import streamlit as st

import banco_dados
import diretorio
import faq

PAGINAS = {}  # preenchido pelo app.py: {"perguntar": st.Page, ...}
INICIO_PROCESSO = time.perf_counter()

URL_CALENDARIO_MS = "https://www.gov.br/saude/pt-br/vacinacao/calendario"
URL_SECRETARIA = "https://saude.marilia.sp.gov.br/-unidades-basicas-de-saude/"
AVISO_PRIVACIDADE = ("Evite incluir nome, CPF ou dados pessoais de saúde. Sua pergunta pode ser enviada ao "
                     "Gemini, do Google, para gerar a resposta.")

# Como cada situação do RAG aparece (seção 4 do plano V2). tom: normal | aviso | erro
ESTADOS = {
    "respondida": {"tom": "normal", "titulo": "Resposta à sua pergunta", "texto": None, "acoes": []},
    "sem_evidencia": {"tom": "aviso", "titulo": "As fontes consultadas não confirmam essa informação.",
                      "texto": None, "acoes": ["diretorio", "editar"]},
    "fora_escopo": {"tom": "aviso", "titulo": "O SmartFAQ responde só sobre os serviços das UBS",
                    "texto": None, "acoes": []},
    "bloqueada_pos_geracao": {"tom": "aviso", "titulo": "Orientação de segurança", "texto": None, "acoes": []},
    "erro_busca": {"tom": "erro", "titulo": "A fonte de dados está indisponível no momento.",
                   "texto": "Tente novamente em instantes ou consulte o portal oficial da Secretaria da Saúde.",
                   "acoes": ["tentar", "portal"]},
    "erro_geracao": {"tom": "erro", "titulo": "A consulta livre está indisponível agora.",
                     "texto": "O serviço que escreve as respostas não respondeu. As perguntas frequentes, o "
                              "calendário e o diretório de unidades continuam disponíveis.",
                     "acoes": ["tentar", "areas"]},
    "indisponivel": {"tom": "erro", "titulo": "A consulta livre está indisponível neste momento.",
                     "texto": "As perguntas frequentes, o calendário e o diretório de unidades continuam "
                              "disponíveis.", "acoes": ["areas"]},
    "entrada_invalida": {"tom": "aviso", "titulo": "Escreva uma pergunta para continuar.", "texto": None,
                         "acoes": []},
    "em_atualizacao": {"tom": "aviso", "titulo": "Resposta em atualização",
                       "texto": "A equipe está revisando esta resposta a partir das fontes oficiais. "
                                "Enquanto isso, consulte a fonte oficial.", "acoes": ["oficial"]},
}
ESTADOS["erro_modelo"] = ESTADOS["erro_geracao"]


# ------------------------------------------------------------------ dados

def _consultar(sql: str, parametros=()):
    with banco_dados.conectar() as conexao:
        cursor = conexao.execute(sql, parametros)
        colunas = [c.name for c in cursor.description]
        return [dict(zip(colunas, l)) for l in cursor.fetchall()]


@st.cache_data(ttl=600, show_spinner=False)
def carregar_fontes():
    try:
        return {f["nome"]: f for f in _consultar(
            "select nome, titulo, url, orgao, codigo_ibge, atualizado_em, coletado_em from fontes")}
    except Exception:
        return None


@st.cache_data(ttl=600, show_spinner=False)
def carregar_unidades():
    """Só Marília; com outra cidade, filtrar pelo município escolhido na tela."""
    try:
        return _consultar(
            "select codigo_cnes, nome, endereco, bairro, telefone, email, turno, data_atualizacao, horario, "
            "horario_divergente, whatsapp, latitude, longitude from unidades where codigo_ibge = '352900' order by nome")
    except Exception:
        return None


@st.cache_data(ttl=120, show_spinner=False)
def carregar_publicas():
    """Respostas aprovadas e vigentes. Nova aprovação aparece em até 2 minutos."""
    try:
        with banco_dados.conectar() as conexao:
            return faq.respostas_publicas(conexao)
    except Exception:
        return None


# ------------------------------------------------------------------ núcleo RAG

@st.cache_resource(show_spinner=False)
def _estado_nucleo():
    return {"nucleo": None, "falhou_em": None, "trava": threading.Lock()}


def _montar_nucleo():
    try:
        import pipeline_dados
        import rag
    except ImportError:
        return None
    try:  # no Streamlit Cloud a conexão e a chave vêm dos secrets
        for nome in ("DATABASE_URL", "GEMINI_API_KEY", "GEMINI_MODEL"):
            if st.secrets.get(nome):
                os.environ.setdefault(nome, st.secrets[nome])
    except Exception:
        pass
    chave = os.environ.get("GEMINI_API_KEY")
    if not chave:
        return None
    try:
        pipeline_dados.inicializar()
        llm = rag.criar_chamar_llm_gemini(chave, modelo=os.environ.get("GEMINI_MODEL"))
    except Exception:
        return None  # sem detalhe técnico nem credencial na tela
    return pipeline_dados.buscar, rag.responder_assistente, llm


def nucleo_rag():
    """Montado uma vez por processo. Se falhar, só tenta de novo depois de 5 min (não a cada pergunta)."""
    estado = _estado_nucleo()

    def precisa():
        return estado["nucleo"] is None and (estado["falhou_em"] is None or time.time() - estado["falhou_em"] > 300)

    if precisa():
        with estado["trava"]:
            if precisa():
                inicio = time.perf_counter()
                estado["nucleo"] = _montar_nucleo()
                estado["falhou_em"] = None if estado["nucleo"] else time.time()
                print(f"[tempo] núcleo RAG {'pronto' if estado['nucleo'] else 'indisponível'} "
                      f"em {time.perf_counter() - inicio:.1f}s")
    return estado["nucleo"]


# ------------------------------------------------------------------ navegação

def ir(pagina: str, destino: dict = None):
    """Troca de página levando o estado (st.switch_page não aceita parâmetros de URL no 1.50)."""
    if destino is not None:
        st.session_state[f"destino_{pagina}"] = {k: str(v) for k, v in destino.items() if v}
    st.switch_page(PAGINAS[pagina])


def _aplicar_destino(pagina: str):
    destino = st.session_state.pop(f"destino_{pagina}", None)
    if destino is not None:
        st.query_params.from_dict(destino)


def _sincronizar(chave_widget: str, valor, obrigatorio=False):
    """
    Leva o valor da URL para o widget ANTES de desenhá-lo: quando a URL muda (Voltar do
    navegador, link), quando o Streamlit apagou o widget (ele some ao trocar de tela) ou
    quando um controle obrigatório (fase, Lista/Mapa) foi desmarcado.
    """
    if (st.session_state.get(f"_url_{chave_widget}") != valor or chave_widget not in st.session_state
            or (obrigatorio and not st.session_state[chave_widget])):
        st.session_state[chave_widget] = valor
        st.session_state[f"_url_{chave_widget}"] = valor


def _mudar_parametro(nome: str, chave_widget: str, apagar=()):
    valor = st.session_state.get(chave_widget)
    if valor is None:  # controle desmarcado: a URL fica como está e _sincronizar restaura
        return
    st.session_state[f"_url_{chave_widget}"] = valor
    if valor:
        st.query_params[nome] = valor
    elif nome in st.query_params:
        del st.query_params[nome]
    for outro in apagar:
        if outro in st.query_params:
            del st.query_params[outro]


# ------------------------------------------------------------------ peças comuns

def _data(valor) -> str:
    return valor.strftime("%d/%m/%Y") if valor else ""


def linha_fontes(nomes_ou_fontes):
    """Fontes de uma resposta: título com link e data em que mudaram na origem."""
    fontes = carregar_fontes() or {}
    itens = []
    for f in nomes_ou_fontes or []:
        f = f if isinstance(f, dict) else fontes.get(f)
        if f:
            itens.append(f"[{f['titulo']}]({f['url']}) · atualizado na fonte em {_data(f['atualizado_em'])}")
    if itens:
        st.caption("**Fonte" + ("s" if len(itens) > 1 else "") + ":** " + " — ".join(itens))


def _vigencia(fontes) -> str:
    for f in fontes or []:
        f = f if isinstance(f, dict) else (carregar_fontes() or {}).get(f, {})
        ano = re.search(r"vacinacao-(\d{4})", f.get("url") or "")
        if ano:
            return f"Documento de origem: Calendário Nacional de Vacinação {ano.group(1)} (Ministério da Saúde)."
    return ""


def conteudo_editorial(item: str, publicas, chave: str):
    """Resposta aprovada de um item do catálogo, ou o aviso de que está em atualização."""
    if publicas is None:
        st.info("**As respostas prontas estão indisponíveis no momento.** Tente de novo em instantes.")
        return
    publica = publicas.get(item)
    if not publica:
        _estado("em_atualizacao", None, item=item, chave=chave)
        return
    corpo, _ = diretorio.separar_fontes(publica["resposta"])
    if publica["status"] == "sem_evidencia":
        st.markdown(f"**{ESTADOS['sem_evidencia']['titulo']}**")
    st.markdown(corpo)
    linha_fontes(publica["fontes"])
    vigencia = _vigencia(publica["fontes"])
    revisao = f"Publicada pela equipe do projeto em {_data(publica['revisado_em'])}"
    if publica["revisao_profissional_em"]:
        revisao += f" e revisada por profissional de saúde em {_data(publica['revisao_profissional_em'])}"
    elif item in faq.EXIGE_REVISAO_PROFISSIONAL:
        # Vacinação publicada sem profissional (aprovação em lote do protótipo): quem lê precisa saber
        revisao += ", ainda sem revisão de um profissional de saúde. Confirme na UBS"
    st.caption(" ".join(p for p in (vigencia, revisao + ".") if p))


def _botoes_de_acao(acoes, item=None, chave=""):
    with st.container(horizontal=True):
        for acao in acoes:
            if acao == "diretorio" and st.button("Buscar uma unidade →", key=f"{chave}-dir", type="tertiary"):
                ir("unidades", {"origem": "perguntar"})
            elif acao == "areas":
                if st.button("Perguntas frequentes", key=f"{chave}-faq", type="tertiary"):
                    ir("faq")
                if st.button("Calendário", key=f"{chave}-cal", type="tertiary"):
                    ir("calendario")
                if st.button("Unidades", key=f"{chave}-uni", type="tertiary"):
                    ir("unidades", {"origem": "perguntar"})
            elif acao == "portal":
                st.link_button("Portal da Secretaria ↗", URL_SECRETARIA, type="tertiary")
            elif acao == "oficial":
                if item and faq.marco_do_item(item) or item in faq.EXIGE_REVISAO_PROFISSIONAL:
                    st.link_button("Calendário do Ministério da Saúde ↗", URL_CALENDARIO_MS, type="tertiary")
                else:
                    if st.button("Buscar uma unidade →", key=f"{chave}-of", type="tertiary"):
                        ir("unidades", {"origem": "perguntar"})


def _estado(status, consulta, item=None, chave="res"):
    e = ESTADOS.get(status, ESTADOS["erro_geracao"])
    with st.container(key=f"aviso-{e['tom']}-{chave}"):
        st.markdown(f"**{e['titulo']}**")
        if e["texto"]:
            st.markdown(e["texto"])
        elif consulta and consulta.get("corpo") and status != "respondida":
            st.markdown(consulta["corpo"])
        acoes = [a for a in e["acoes"] if a not in ("tentar", "editar")]
        if "tentar" in e["acoes"] and consulta and st.button("Tentar novamente", key=f"{chave}-tentar"):
            st.session_state["refazer"] = consulta["pergunta"]
            st.rerun()
        if acoes:
            _botoes_de_acao(acoes, item, chave)


# ------------------------------------------------------------------ consulta

def _unidades_citadas(*textos):
    import pipeline_dados

    unidades = carregar_unidades() or []
    achadas = []
    for texto in textos:
        if not texto:
            continue
        for u in pipeline_dados._unidades_citadas(pipeline_dados.interpretar(texto), unidades):
            if u["codigo_cnes"] not in achadas:
                achadas.append(u["codigo_cnes"])
    return achadas[:3]


def _item_do_catalogo(pergunta: str):
    alvo = diretorio.normalizar(pergunta)
    return next((i for i, p in faq.ITENS.items() if diretorio.normalizar(p) == alvo), None)


def consultar(pergunta: str) -> dict:
    """Pergunta do catálogo com resposta aprovada sai pronta; o resto vai ao RAG na hora."""
    item = _item_do_catalogo(pergunta)
    publicas = carregar_publicas() or {}
    if item in publicas:
        p = publicas[item]
        corpo, _ = diretorio.separar_fontes(p["resposta"])
        return {"pergunta": pergunta, "status": p["status"], "corpo": corpo, "fontes": p["fontes"],
                "reformulada": None, "unidades": _unidades_citadas(pergunta), "item": item}
    nucleo = nucleo_rag()
    if nucleo is None:
        return {"pergunta": pergunta, "status": "indisponivel", "corpo": "", "fontes": [], "reformulada": None,
                "unidades": []}
    cache = st.session_state.setdefault("cache_da_sessao", {})  # só desta sessão
    chave = diretorio.normalizar(pergunta)
    if chave in cache:
        return cache[chave]
    buscar, responder_assistente, llm = nucleo
    inicio = time.perf_counter()
    try:
        r = responder_assistente(pergunta, buscar, llm, reformular=llm)
        status, corpo, fontes, reform = r.status, diretorio.separar_fontes(r.resposta)[0], r.fontes, \
            r.pergunta_reformulada
    except Exception:
        status, corpo, fontes, reform = "erro_busca", "", [], None
    primeira = not st.session_state.get("ja_consultou")
    st.session_state["ja_consultou"] = True
    # Só tempo e situação vão para o log, nunca o texto da pergunta
    print(f"[tempo] consulta livre ({'primeira' if primeira else 'seguinte'} da sessão) "
          f"{time.perf_counter() - inicio:.1f}s status={status}")
    consulta = {"pergunta": pergunta, "status": status, "corpo": corpo, "fontes": fontes, "reformulada": reform,
                "unidades": _unidades_citadas(pergunta, reform) if status == "respondida" else []}
    if status == "respondida":
        cache[chave] = consulta
    return consulta


def _usar_atalho(item: str):
    publicas = carregar_publicas()
    p = (publicas or {}).get(item)
    pergunta = faq.ITENS[item]
    if p:
        corpo, _ = diretorio.separar_fontes(p["resposta"])
        consulta = {"pergunta": pergunta, "status": p["status"], "corpo": corpo, "fontes": p["fontes"],
                    "reformulada": None, "unidades": _unidades_citadas(pergunta), "item": item}
    else:
        consulta = {"pergunta": pergunta, "status": "em_atualizacao" if publicas is not None else "erro_busca",
                    "corpo": "", "fontes": [], "reformulada": None, "unidades": [], "item": item}
    st.session_state["consulta"] = consulta
    st.session_state.pop("erro_campo", None)


def mostrar_resultado(consulta: dict):
    status = consulta["status"]
    e = ESTADOS.get(status, ESTADOS["erro_geracao"])
    with st.container(key=f"sf-res-{e['tom']}"):
        st.caption(f"Sua pergunta: {consulta['pergunta']}")
        if consulta.get("reformulada"):
            st.caption(f"Entendemos sua pergunta como: “{consulta['reformulada']}”")
        if status == "respondida":
            st.markdown(f"#### {e['titulo']}")
            st.markdown(consulta["corpo"])
            linha_fontes(consulta["fontes"])
            if consulta.get("item"):
                st.caption("Resposta pronta, publicada pela equipe do projeto.")
        else:
            _estado(status, consulta, item=consulta.get("item"), chave="res")
        unidades = {u["codigo_cnes"]: u for u in carregar_unidades() or []}
        citadas = [unidades[c] for c in consulta.get("unidades", []) if c in unidades]
        with st.container(horizontal=True):
            for u in citadas:
                rotulo = "Ver ficha da unidade →" if len(citadas) == 1 else f"Ficha: {diretorio.grafia(u['nome'])} →"
                if st.button(rotulo, key=f"ficha-{u['codigo_cnes']}", type="secondary"):
                    ir("unidades", {"unidade": u["codigo_cnes"], "origem": "perguntar"})
            st.button("Limpar resultado", key="limpar", type="tertiary", on_click=_limpar)


def _limpar():
    # Em callback: o campo só pode ser mudado antes de ser desenhado de novo
    st.session_state.pop("consulta", None)
    st.session_state["campo_pergunta"] = ""


def _enviar():
    texto = (st.session_state.get("campo_pergunta") or "").strip()
    if not texto:
        st.session_state["erro_campo"] = "Escreva uma pergunta para continuar."  # o resultado anterior fica
        return
    st.session_state.pop("erro_campo", None)
    st.session_state["pendente"] = texto


# ------------------------------------------------------------------ páginas

def perguntar():
    st.html('<a class="sf-pular" href="#consulta">Ir para a consulta</a>')
    principal, lateral = st.columns([1.65, 1], gap="large")
    with principal:
        st.html('<p class="sf-eyebrow">Saúde em Marília</p>'
                '<h1 id="consulta" class="sf-titulo">Guia das UBS <em>de Marília.</em></h1>'
                '<p class="sf-lead">Tire dúvidas sobre vacinação, documentos e horários de atendimento '
                'nas unidades de saúde da cidade.</p>')
        with st.form("form_consulta", border=False, enter_to_submit=True):
            with st.container(key="sf-busca"):
                st.text_input("Qual é a sua pergunta?", key="campo_pergunta", max_chars=500,
                              placeholder="Ex.: Que horas abre o posto do Alto Cafezal?")
                st.form_submit_button("Perguntar →", type="primary", on_click=_enviar)
        if st.session_state.get("erro_campo"):
            st.markdown(f":red[{st.session_state['erro_campo']}]")
        st.caption(AVISO_PRIVACIDADE)
        with st.container(horizontal=True, key="sf-atalhos"):
            for item, rotulo in faq.ATALHOS:
                st.button(rotulo, key=f"atalho-{item}", type="tertiary", on_click=_usar_atalho, args=(item,))
        if not st.session_state.get("_formulario_medido"):
            st.session_state["_formulario_medido"] = True
            print(f"[tempo] formulário pronto {time.perf_counter() - INICIO_PROCESSO:.1f}s após o início do processo")

        pergunta = st.session_state.pop("pendente", None) or st.session_state.pop("refazer", None)
        if pergunta:
            if pergunta == (st.session_state.get("consulta") or {}).get("pergunta"):
                st.session_state.get("cache_da_sessao", {}).pop(diretorio.normalizar(pergunta), None)
            with st.spinner("Consultando as fontes…"):
                st.session_state["consulta"] = consultar(pergunta)
        if st.session_state.get("consulta"):
            mostrar_resultado(st.session_state["consulta"])

    with lateral:
        with st.container(key="sf-lateral"):
            st.html('<p class="sf-eyebrow sf-claro">Diretório local</p><h2 class="sf-h2-claro">Encontre uma '
                    'unidade.</h2><p class="sf-claro">Endereço, telefone e horário pelo nome da unidade ou pelo '
                    'bairro.</p>')
            for nome, cnes in (("UBS Alto Cafezal", 2070839), ("USF Jóquei Clube", None)):
                alvo = cnes or next((u["codigo_cnes"] for u in carregar_unidades() or []
                                     if diretorio.normalizar(u["nome"]).endswith("joquei clube")), None)
                if alvo and st.button(f"{nome} ↗", key=f"lat-{alvo}", type="tertiary"):
                    ir("unidades", {"unidade": alvo, "origem": "perguntar"})
            if st.button("Buscar unidade →", key="lat-buscar", type="primary", use_container_width=True):
                ir("unidades", {"origem": "perguntar"})

    with st.container(key="sf-faixa-cal", horizontal=True, vertical_alignment="center"):
        st.html('<h2 class="sf-h2">Calendário de vacinação</h2>'
                '<p class="sf-muted">Consulte as vacinas por idade ou etapa da gestação.</p>')
        if st.button("Explorar calendário →", key="ir-cal", type="tertiary"):
            ir("calendario")
    secao_faq("inicio")
    secao_fontes(resumida=True)


def secao_faq(chave: str):
    publicas = carregar_publicas()
    st.html('<h2 class="sf-h2" id="perguntas">Perguntas frequentes</h2>'
            '<p class="sf-muted">Escolha um assunto e abra a pergunta para ler a resposta.</p>')
    categoria = st.segmented_control("Filtrar perguntas por assunto", faq.CATEGORIAS, default="Todos",
                                     key=f"faq-cat-{chave}", label_visibility="collapsed") or "Todos"
    itens = [i for i, c in faq.FAQ if categoria in ("Todos", c)]
    todas = st.session_state.get(f"faq-todas-{chave}", False)
    for item in itens if todas else itens[:6]:
        with st.expander(faq.ITENS[item]):
            conteudo_editorial(item, publicas, chave=f"{chave}-{item}")
            marco = faq.marco_do_item(item)
            fase = marco[0] if marco else faq.FASE_DA_PERGUNTA_AMPLA.get(item)
            if fase:
                nomes = {f: (n, ms) for f, n, _, ms in faq.CALENDARIO}
                if st.button(f"Explorar {nomes[fase][0].lower()} no calendário →", key=f"{chave}-{item}-cal",
                             type="tertiary"):
                    ir("calendario", {"fase": fase, "marco": marco[1] if marco else None})
            elif dict(faq.FAQ)[item] == faq.UNIDADES and st.button("Buscar uma unidade →",
                                                                    key=f"{chave}-{item}-uni", type="tertiary"):
                ir("unidades", {"origem": "perguntar"})
    if len(itens) > 6 and st.button("Mostrar menos perguntas" if todas else f"Ver todas as {len(itens)} perguntas",
                                    key=f"faq-mais-{chave}", type="tertiary"):
        st.session_state[f"faq-todas-{chave}"] = not todas
        st.rerun()


def secao_fontes(resumida: bool = False):
    fontes = carregar_fontes() or {}

    def data(nome):
        f = fontes.get(nome)
        return f" · atualizado em {_data(f['atualizado_em'])}" if f else ""

    in_url = (fontes.get("instrucao_normativa_vacinacao") or {}).get("url", URL_CALENDARIO_MS)
    st.html('<h2 class="sf-h2" id="fontes">De onde vêm as informações?</h2>')
    a, b, c = st.columns(3)
    with a.container(key="fonte-ms"):
        st.markdown("**Vacinação**\n\nCalendário nacional e orientações do Ministério da Saúde.")
        st.markdown(f"[Calendário de vacinação ↗]({URL_CALENDARIO_MS})  \n"
                    f"[Instrução Normativa 2026 ↗]({in_url}){data('instrucao_normativa_vacinacao')}")
    with b.container(key="fonte-cnes"):
        st.markdown("**Cadastro de unidades**\n\nO CNES identifica os estabelecimentos de saúde e reúne endereço, "
                    "telefone e posição aproximada.")
        st.markdown(f"[Consultar CNES ↗](https://cnes.datasus.gov.br/){data('cnes_unidades_352900')}")
    with c.container(key="fonte-pm"):
        st.markdown("**Atendimento em Marília**\n\nA Secretaria Municipal da Saúde publica os horários; a "
                    "Prefeitura, o portal das unidades e a lista de WhatsApp.")
        st.markdown(f"[Horários da Secretaria ↗]({URL_SECRETARIA}){data('prefeitura_horarios_352900')}  \n"
                    f"[Portal da Prefeitura ↗](https://www.marilia.sp.gov.br/portal/secretarias-paginas/16/"
                    f"unidades-de-saude---marilia-e-regiao/){data('prefeitura_portal_unidades_352900')}  \n"
                    f"[WhatsApp das unidades ↗](https://www.marilia.sp.gov.br/whatsapp-unidades-de-saude/)"
                    f"{data('prefeitura_whatsapp_352900')}")
    st.caption("Os links gerais complementam a fonte exata citada em cada resposta. A cobertura depende do que "
               "as fontes publicam: dias da semana, feriados e horário das salas de vacinação não são publicados.")
    if not resumida:
        st.markdown("**Privacidade.** " + AVISO_PRIVACIDADE + " O SmartFAQ não guarda o texto das perguntas.")
        st.markdown("**Revisão.** As respostas das perguntas frequentes e do calendário são geradas a partir das "
                    "fontes oficiais e só aparecem depois de revisadas pela equipe; as de vacinação, também por "
                    "um profissional de saúde.")


def perguntas_frequentes():
    secao_faq("pagina")


def fontes():
    secao_fontes(resumida=False)


def calendario():
    _aplicar_destino("calendario")
    fases = {f: (n, intro, marcos) for f, n, intro, marcos in faq.CALENDARIO}
    fase = st.query_params.get("fase")
    fase = fase if fase in fases else "crianca"
    nome_fase, intro, marcos = fases[fase]
    ids = [m for m, _, _ in marcos]
    marco = st.query_params.get("marco")
    marco = marco if marco in ids else ids[0]
    _sincronizar("fase_cal", fase, obrigatorio=True)
    _sincronizar("marco_cal", marco, obrigatorio=True)

    if st.button("← Voltar à consulta", key="cal-voltar", type="tertiary"):
        ir("perguntar")
    st.html('<h1 class="sf-titulo">Calendário de <em>vacinação.</em></h1><p class="sf-lead">Escolha uma fase da '
            'vida e explore os marcos de vacinação. As respostas vêm do calendário nacional e passam pela revisão '
            'da equipe.</p>')
    st.segmented_control("Fase da vida", list(fases), format_func=lambda f: fases[f][0], key="fase_cal",
                         on_change=_mudar_parametro, args=("fase", "fase_cal", ("marco",)))
    esquerda, direita = st.columns([1, 1.7], gap="large")
    with esquerda:
        st.html(f'<h2 class="sf-h2">{nome_fase}</h2><p class="sf-muted">{intro}</p>')
        st.radio("Marcos desta fase", ids, format_func=lambda m: next(n for i, n, _ in marcos if i == m),
                 key="marco_cal", on_change=_mudar_parametro, args=("marco", "marco_cal"))
    item = next(i for m, _, i in marcos if m == marco)
    with direita, st.container(key="sf-marco"):
        nome_marco = next(n for m, n, _ in marcos if m == marco)
        st.html(f'<p class="sf-eyebrow">{nome_fase}</p><h2 class="sf-h2" id="marco">{nome_marco}</h2>')
        conteudo_editorial(item, carregar_publicas(), chave=f"cal-{item}")
        if item in dict(faq.FAQ):
            st.caption(f"A mesma resposta aparece em Perguntas frequentes: “{faq.ITENS[item]}”")
        if st.button("Encontrar unidade →", key="cal-unidade", type="primary"):
            ir("unidades", {"origem": "calendario", "fase": fase, "marco": marco})


def unidades():
    _aplicar_destino("unidades")
    lista = carregar_unidades()
    if lista is None:
        st.html('<h1 class="sf-titulo">Unidades de saúde</h1>')
        st.error("**O diretório está indisponível no momento.** A fonte de dados não respondeu. Tente de novo em "
                 "instantes ou ligue para a Secretaria da Saúde, (14) 3402-6500.")
        return
    cnes = st.query_params.get("unidade")
    unidade = next((u for u in lista if str(u["codigo_cnes"]) == cnes), None)
    if unidade:
        ficha(unidade)
    elif cnes:
        st.warning("Não encontramos essa unidade no cadastro atual.")
        _voltar_da_ficha()
    else:
        diretorio_de_unidades(lista)


def _voltar_da_ficha():
    # Veio direto da consulta (sem passar pela lista): volta para a consulta
    da_consulta = st.query_params.get("origem") == "perguntar" and not {"busca", "modo"} & set(st.query_params)
    if st.button("← Voltar à consulta" if da_consulta else "← Voltar às unidades", key="ficha-voltar",
                 type="tertiary"):
        if da_consulta:
            ir("perguntar")
        del st.query_params["unidade"]
        st.rerun()


def _voltar_do_diretorio():
    origem = st.query_params.get("origem")
    if origem == "calendario":
        if st.button("← Voltar ao calendário", key="dir-voltar", type="tertiary"):
            ir("calendario", {"fase": st.query_params.get("fase"), "marco": st.query_params.get("marco")})
    elif st.button("← Voltar à consulta", key="dir-voltar", type="tertiary"):
        ir("perguntar")


def diretorio_de_unidades(lista):
    _voltar_do_diretorio()
    st.html('<h1 class="sf-titulo">Unidades de saúde</h1><p class="sf-lead">Encontre uma das unidades de Marília '
            'pelo nome, bairro ou endereço.</p>')
    _sincronizar("busca_unidade", st.query_params.get("busca", ""))
    _sincronizar("modo_unidades", st.query_params.get("modo", "lista"), obrigatorio=True)
    st.text_input("Buscar unidade", key="busca_unidade", placeholder="Ex.: Jóquei Clube",
                  on_change=_mudar_parametro, args=("busca", "busca_unidade"))
    with st.container(horizontal=True, vertical_alignment="center"):
        st.segmented_control("Visualização das unidades", ["lista", "mapa"], key="modo_unidades",
                             format_func=lambda m: m.capitalize(), label_visibility="collapsed",
                             on_change=_mudar_parametro, args=("modo", "modo_unidades"))
        if st.session_state.get("busca_unidade"):
            st.button("Limpar busca", key="limpar-busca", type="tertiary", on_click=_limpar_busca)
    achadas = diretorio.filtrar(lista, st.session_state.get("busca_unidade", ""))
    if not achadas:
        st.info("Nenhuma unidade encontrada. Tente outro nome ou bairro, ou limpe a busca.")
        return
    if st.session_state.get("modo_unidades") == "mapa":
        mapa(achadas)
        return
    chave_limite = f"limite-{diretorio.normalizar(st.session_state.get('busca_unidade', ''))}"
    limite = st.session_state.get(chave_limite, 6)
    st.caption(f"Exibindo {min(limite, len(achadas))} de {len(achadas)} "
               f"{'unidade' if len(achadas) == 1 else 'unidades'}")
    for inicio in range(0, min(limite, len(achadas)), 3):
        for coluna, u in zip(st.columns(3), achadas[inicio:inicio + 3]):
            with coluna, st.container(border=True, key=f"cartao-{u['codigo_cnes']}"):
                cartao(u)
    if len(achadas) > limite and st.button("Mostrar mais unidades", key="mais-unidades", type="tertiary"):
        st.session_state[chave_limite] = limite + 6
        st.rerun()


def _limpar_busca():
    st.session_state["busca_unidade"] = ""  # em callback: antes de o campo ser desenhado
    _mudar_parametro("busca", "busca_unidade")


def _horario_curto(u) -> str:
    if u.get("horario_divergente"):
        return diretorio.HORARIO_DIVERGENTE
    return f"Atendimento {u['horario']}" if u.get("horario") else diretorio.HORARIO_SEM_FONTE


def cartao(u):
    st.html(f'<span class="sf-selo">{diretorio.tipo(u["nome"])}</span>'
            f'<h3 class="sf-h3">{diretorio.grafia(u["nome"])}</h3>'
            f'<p class="sf-muted">{diretorio.endereco(u)}</p><p class="sf-muted">{_horario_curto(u)}</p>')
    with st.container(horizontal=True):
        if u.get("telefone"):
            st.link_button(f"Ligar {diretorio.formatar_telefone(u['telefone'])}",
                           f"tel:+55{diretorio.digitos_telefone(u['telefone'])}", type="tertiary")
        if st.button("Antes de ir →", key=f"ir-{u['codigo_cnes']}", type="tertiary",
                     help=f"Antes de ir à {diretorio.grafia(u['nome'])}"):
            st.query_params["unidade"] = str(u["codigo_cnes"])
            st.rerun()


def mapa(achadas):
    import pydeck as pdk

    no_mapa = [u for u in achadas if diretorio.posicao_valida(u)]
    sem_posicao = [u for u in achadas if not diretorio.posicao_valida(u)]
    st.caption(f"{len(no_mapa)} com posição no mapa · {len(achadas)} na busca")
    selecionada = st.session_state.get("mapa_sel")
    if selecionada not in [u["codigo_cnes"] for u in no_mapa]:
        selecionada = no_mapa[0]["codigo_cnes"] if no_mapa else None
    if no_mapa:
        esquerda, direita = st.columns([1.6, 1], gap="medium")
        with esquerda:
            dados = [{"cnes": u["codigo_cnes"], "nome": diretorio.grafia(u["nome"]), "lat": u["latitude"],
                      "lon": u["longitude"], "cor": [227, 239, 154] if u["codigo_cnes"] == selecionada else [17, 63, 56]}
                     for u in no_mapa]
            lat = sum(d["lat"] for d in dados) / len(dados)
            lon = sum(d["lon"] for d in dados) / len(dados)
            camada = pdk.Layer("ScatterplotLayer", data=dados, id="unidades", get_position="[lon, lat]",
                               get_fill_color="cor", get_line_color=[17, 63, 56], line_width_min_pixels=2,
                               stroked=True, get_radius=120, radius_min_pixels=8, radius_max_pixels=16,
                               pickable=True)
            deck = pdk.Deck(layers=[camada], map_provider="carto", map_style="light", tooltip={"text": "{nome}"},
                            initial_view_state=pdk.ViewState(latitude=lat, longitude=lon,
                                                             zoom=15 if len(dados) == 1 else 11.5))
            evento = st.pydeck_chart(deck, on_select="rerun", selection_mode="single-object", key="mapa",
                                     height=430)
            objetos = (evento.selection.get("objects") or {}).get("unidades") if evento else None
            if objetos and objetos[0]["cnes"] != selecionada:
                st.session_state["mapa_sel"] = objetos[0]["cnes"]
                st.rerun()
            st.caption("Posições aproximadas, informadas ao CNES e não conferidas no local. Para chegar, use a rota "
                       "da ficha. O mapa de ruas precisa de internet; sem ela, os pontos continuam visíveis.")
        with direita:
            nomes = {u["codigo_cnes"]: diretorio.grafia(u["nome"]) for u in no_mapa}
            escolha = st.selectbox("Unidade no mapa", list(nomes), index=list(nomes).index(selecionada),
                                   format_func=nomes.get, key=f"mapa-nome-{selecionada}")
            if escolha != selecionada:
                st.session_state["mapa_sel"] = escolha
                st.rerun()
            u = next(x for x in no_mapa if x["codigo_cnes"] == selecionada)
            with st.container(key="sf-resumo-mapa"):
                st.html(f'<h3 class="sf-h3">{nomes[selecionada]}</h3><p>{diretorio.endereco(u)}</p>'
                        f'<p class="sf-muted">{_horario_curto(u)}</p>')
                with st.container(horizontal=True):
                    if st.button("Antes de ir →", key="mapa-antes", type="primary"):
                        st.query_params["unidade"] = str(selecionada)
                        st.rerun()
                    st.link_button("Abrir rota ↗", diretorio.url_rota(u), type="tertiary")
    if sem_posicao:
        st.markdown("**Localização a conferir** · estas unidades não têm posição utilizável no cadastro, mas "
                    "têm ficha e rota pelo endereço:")
        with st.container(horizontal=True):
            for u in sem_posicao:
                if st.button(f"{diretorio.grafia(u['nome'])} — abrir ficha", key=f"semgeo-{u['codigo_cnes']}",
                             type="tertiary"):
                    st.query_params["unidade"] = str(u["codigo_cnes"])
                    st.rerun()


def ficha(u):
    _voltar_da_ficha()
    fontes_tab = carregar_fontes() or {}
    campos = diretorio.campos_da_ficha(u, fontes_tab)
    link = diretorio.link_da_ficha(st.context.url, u["codigo_cnes"])
    texto = diretorio.texto_compartilhado(u, campos, link)
    valor = {c["campo"]: c for c in campos}
    st.html(f'<p class="sf-eyebrow">Antes de ir · {diretorio.tipo(u["nome"])}</p>'
            f'<h1 class="sf-titulo">{diretorio.grafia(u["nome"])}</h1>'
            f'<p class="sf-lead">{diretorio.endereco(u)} · Marília, SP</p>')
    esquerda, direita = st.columns([1.6, 1], gap="large")
    with esquerda, st.container(key="sf-visita"):
        st.html('<h2 class="sf-h2">Planeje sua visita</h2>')
        a, b = st.columns(2)
        for coluna, nome in ((a, "Atendimento da unidade"), (b, "Sala de vacinação")):
            c = valor[nome]
            with coluna, st.container(key=f"hora-{'unidade' if 'unidade' in nome else 'sala'}"):
                st.markdown(f"**{nome}**  \n{c['valor']}")
                st.caption(" · ".join(p for p in (c["estado"], c["detalhe"]) if p))
        st.markdown("Confirme o horário da sala e a disponibilidade da vacina antes de sair.")
        with st.container(horizontal=True):
            if u.get("telefone"):
                st.link_button(f"Ligar {valor['Telefone']['valor']}",
                               f"tel:+55{diretorio.digitos_telefone(u['telefone'])}", type="primary")
            if u.get("whatsapp"):
                st.link_button(f"WhatsApp {valor['WhatsApp']['valor']} ↗",
                               f"https://wa.me/55{diretorio.digitos_telefone(u['whatsapp'])}", type="secondary")
            st.link_button("Abrir rota ↗", diretorio.url_rota(u), type="secondary")
        st.markdown("**De onde vem cada informação**")
        for c in campos:
            fonte = f"[{c['fonte']}]({c['url']})" if c["url"] else (c["fonte"] or "sem fonte específica")
            situacao = " · ".join(p for p in (c["estado"], c["detalhe"], fonte,
                                              f"atualizado em {c['data']}" if c["data"] else "") if p)
            st.markdown(f"**{c['campo']}:** {c['valor']}  \n:gray[{situacao}]")
    with direita, st.container(key="sf-compartilhar"):
        st.html('<h2 class="sf-h2">Leve a ficha com você</h2><p>Compartilhe o endereço, os horários e o contato '
                'público da unidade. Você escolhe se envia e para quem.</p>')
        st.link_button("Abrir no WhatsApp ↗", "https://wa.me/?text=" + quote(texto), type="primary",
                       use_container_width=True)
        st.caption("Ou copie o texto abaixo (botão de copiar no canto):")
        st.code(texto, language=None, wrap_lines=True)
        st.caption("O link leva só à ficha desta unidade, sem a sua busca nem o caminho que você fez no app.")


def rodape():
    st.html('<footer class="sf-rodape"><div><b>SmartFAQ · Marília</b><p>Projeto acadêmico da Universidade de '
            'Marília (UNIMAR) · Bacharelado em Inteligência Artificial · Fábrica de Projetos Ágeis</p></div>'
            '<p>Informação sobre serviços das UBS e USF. Não faz diagnóstico nem recomenda medicamentos: '
            'isso exige avaliação profissional.<br>Em emergência médica, ligue <b>192 (SAMU)</b>.</p></footer>')
