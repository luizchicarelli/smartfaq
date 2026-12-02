"""
SmartFAQ · Guia das UBS de Marília (interface V2). Só monta a página e a navegação;
as telas ficam em telas.py, o catálogo e a revisão em faq.py e o RAG em rag.py.

    streamlit run app.py
"""
from pathlib import Path

import streamlit as st

import telas

RAIZ = Path(__file__).resolve().parent

st.set_page_config(page_title="SmartFAQ · Guia das UBS de Marília", page_icon=str(RAIZ / "assets" / "icone.svg"),
                   layout="wide")
st.markdown(f"<style>{(RAIZ / 'assets' / 'estilo.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
st.logo(str(RAIZ / "assets" / "marca.svg"), size="large")

telas.PAGINAS.update({
    "perguntar": st.Page(telas.perguntar, title="Perguntar", url_path="perguntar", default=True),
    "calendario": st.Page(telas.calendario, title="Calendário", url_path="calendario"),
    "unidades": st.Page(telas.unidades, title="Unidades", url_path="unidades"),
    "faq": st.Page(telas.perguntas_frequentes, title="FAQ", url_path="faq"),
    "fontes": st.Page(telas.fontes, title="Fontes", url_path="fontes"),
})
pagina = st.navigation(list(telas.PAGINAS.values()), position="top")
pagina.run()
telas.rodape()
telas.nucleo_rag()  # depois da página: o formulário aparece antes; a 1ª pergunta já encontra o núcleo pronto
