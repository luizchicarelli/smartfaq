"""
Funções puras do diretório de unidades e da ficha "Antes de ir" (sem Streamlit,
testadas em testes/test_frontend.py). A ficha e o texto compartilhado saem dos
mesmos campos, para nunca discordarem.
"""
import re
import unicodedata
from urllib.parse import quote, urlsplit

# Município de Marília com os distritos (Amadeu Amaral, Dirceu, Lácio, Padre Nóbrega, Rosália...).
# Ponto fora disso é erro de cadastro: a unidade vai para "Localização a conferir".
LIMITES_MARILIA = (-22.45, -21.85, -50.25, -49.65)  # lat mín, lat máx, lon mín, lon máx

SALA_SEM_FONTE = "A confirmar com a unidade"
HORARIO_SEM_FONTE = "Horário não informado pela fonte"
HORARIO_DIVERGENTE = "Horário a confirmar com a unidade"
_MINUSCULAS = {"de", "da", "do", "das", "dos", "e"}
_SIGLAS = {"UBS", "USF", "II", "III", "IV", "JK", "CEO", "SAE", "CS"}


def normalizar(texto) -> str:
    """Sem acento, minúsculo e com espaços simples: 'Jóquei', 'joquei' e 'JÓQUEI' viram 'joquei'.
    'y' vira 'i': o CNES grava 'USF JOQUEY CLUBE'."""
    texto = unicodedata.normalize("NFD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower().replace("y", "i")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", texto).split())


def filtrar(unidades: list, busca: str) -> list:
    termo = normalizar(busca)
    return [u for u in unidades if termo in normalizar(f"{u['nome']} {u['bairro']} {u['endereco']}")]


def tipo(nome: str) -> str:
    prefixo = (nome or "").split(" ", 1)[0].upper()
    return prefixo if prefixo in ("UBS", "USF") else "Unidade"


def grafia(texto: str) -> str:
    """O CNES grava em maiúsculas; para ler, 'USF JARDIM AMERICA IV' vira 'USF Jardim America IV'."""
    palavras = []
    for i, p in enumerate((texto or "").split()):
        if p.upper() in _SIGLAS or re.fullmatch(r"[\d/.,º-]+|[A-Z]\.([A-Z]\.)*", p.upper()):
            palavras.append(p.upper())
        elif i and p.lower() in _MINUSCULAS:
            palavras.append(p.lower())
        else:
            palavras.append(p[:1].upper() + p[1:].lower())
    return " ".join(palavras)


def posicao_valida(u: dict) -> bool:
    lat, lon = u.get("latitude"), u.get("longitude")
    if lat is None or lon is None:
        return False
    lat_min, lat_max, lon_min, lon_max = LIMITES_MARILIA
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def digitos_telefone(telefone: str) -> str:
    """Só os números, com o DDD 14 quando faltar."""
    d = re.sub(r"\D", "", telefone or "")
    return d if len(d) >= 10 else (f"14{d}" if len(d) in (8, 9) else d)


def formatar_telefone(telefone: str) -> str:
    d = digitos_telefone(telefone)
    if len(d) not in (10, 11):
        return (telefone or "").strip()
    return f"({d[:2]}) {d[2:-4]}-{d[-4:]}"


def endereco(u: dict) -> str:
    partes = [grafia(u["endereco"]), grafia(u["bairro"])]
    return ", ".join(p for p in partes if p)


def url_rota(u: dict) -> str:
    destino = f"{u['endereco']}, {u['bairro']}, Marília, SP, Brasil"
    return "https://www.google.com/maps/dir/?api=1&destination=" + quote(destino)


def link_da_ficha(url_atual: str, codigo_cnes) -> str:
    """Link limpo para compartilhar: só a rota pública da ficha e o CNES. Busca, modo,
    origem e fase do calendário ficam de fora."""
    partes = urlsplit(url_atual or "")
    caminho = partes.path
    # No Streamlit Cloud a página roda dentro de /~/+/; o link público é sem esse trecho
    base = caminho.split("/~/+", 1)[0].rstrip("/")
    for pagina in ("/unidades", "/calendario", "/perguntar", "/faq", "/fontes"):
        if base.endswith(pagina):
            base = base[: -len(pagina)]
    return f"{partes.scheme}://{partes.netloc}{base}/unidades?unidade={codigo_cnes}"


def _quando(data) -> str:
    return data.strftime("%d/%m/%Y") if data else ""


def campos_da_ficha(u: dict, fontes: dict) -> list:
    """
    Cada campo com valor, fonte, data e estado de confirmação. `fontes` = {nome: {titulo, url,
    atualizado_em, coletado_em}} da tabela fontes.
    """
    cnes = fontes.get("cnes_unidades_352900", {})
    secretaria = fontes.get("prefeitura_horarios_352900", {})
    portal = fontes.get("prefeitura_portal_unidades_352900", {})
    whatsapp = fontes.get("prefeitura_whatsapp_352900", {})

    def campo(nome, valor, fonte, estado, data=None, detalhe=""):
        return {"campo": nome, "valor": valor, "fonte": fonte.get("titulo", ""), "url": fonte.get("url", ""),
                "data": _quando(data or fonte.get("atualizado_em")), "estado": estado, "detalhe": detalhe}

    campos = [campo("Endereço", endereco(u), cnes, "Cadastro nacional (CNES)", u.get("data_atualizacao"))]
    if u.get("horario_divergente"):
        campos.append(campo("Atendimento da unidade", HORARIO_DIVERGENTE, portal,
                            "Publicações da Prefeitura divergem", detalhe=f"{u['horario_divergente']}."))
    elif u.get("horario"):
        campos.append(campo("Atendimento da unidade", u["horario"], secretaria, "Publicado pela Secretaria",
                            detalhe="Dias da semana e feriados não informados pela fonte."))
    else:
        campos.append(campo("Atendimento da unidade", HORARIO_SEM_FONTE, cnes, "Sem informação da Secretaria",
                            u.get("data_atualizacao"),
                            detalhe=f"Turno no CNES: {u['turno'].capitalize()}." if u.get("turno") else ""))
    campos.append({"campo": "Sala de vacinação", "valor": SALA_SEM_FONTE, "fonte": "", "url": "", "data": "",
                   "estado": "Nenhuma fonte publica esse horário", "detalhe": ""})
    if u.get("telefone"):
        campos.append(campo("Telefone", formatar_telefone(u["telefone"]), cnes, "Cadastro nacional (CNES)",
                            u.get("data_atualizacao")))
    if u.get("whatsapp"):
        mesmo = digitos_telefone(u["whatsapp"]) == digitos_telefone(u.get("telefone"))
        campos.append(campo("WhatsApp", formatar_telefone(u["whatsapp"]), whatsapp, "Lista da Prefeitura",
                            detalhe="Mesmo número do telefone." if mesmo else "Número diferente do telefone."))
    if u.get("email"):
        campos.append(campo("E-mail", u["email"].lower(), cnes, "Cadastro nacional (CNES)", u.get("data_atualizacao")))
    campos.append(campo("Posição no mapa",
                        "Aproximada, informada ao CNES" if posicao_valida(u) else "Localização a conferir",
                        cnes, "Não confirmada no local", u.get("data_atualizacao")))
    return campos


def texto_compartilhado(u: dict, campos: list, link: str) -> str:
    """Só dados públicos da unidade, tirados dos mesmos campos da ficha. Nada da pergunta,
    da fase do calendário ou da navegação de quem compartilha."""
    valor = {c["campo"]: c for c in campos}
    linhas = ["SmartFAQ · Antes de ir", grafia(u["nome"]), f"{valor['Endereço']['valor']} · Marília/SP"]
    for nome in ("Atendimento da unidade", "Sala de vacinação", "Telefone", "WhatsApp"):
        if nome in valor:
            extra = f" ({valor[nome]['detalhe'].rstrip('.')})" if nome == "Atendimento da unidade" and \
                valor[nome]["valor"] == HORARIO_DIVERGENTE else ""
            linhas.append(f"{nome}: {valor[nome]['valor']}{extra}")
    linhas += [f"Rota: {url_rota(u)}", f"Ficha: {link}"]
    fontes = sorted({(c["fonte"], c["data"]) for c in campos if c["fonte"]})
    linhas.append("Fontes: " + "; ".join(f"{f} (atualizado em {d})" if d else f for f, d in fontes))
    return "\n".join(linhas)


def separar_fontes(resposta: str):
    """O RAG anexa '\\n\\nFonte(s): ...' ao texto; a tela mostra as fontes em lista própria."""
    corpo, _, fontes = (resposta or "").partition("\n\nFonte(s): ")
    return corpo.strip(), fontes.strip()
