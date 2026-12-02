"""
Job de ingestão: baixa as fontes oficiais, compara o hash e só reindexa o
que mudou. Idempotente; rodar de novo sem mudança não regrava nada. Se uma
fonte falhar, a versão anterior continua no banco e o erro fica em
log_ingestao (a saída do script é 1, para o GitHub Actions avisar). Falha
de conexão só conta como erro depois de DIAS_SEM_COLETA sem coleta boa.

Rode a partir da RAIZ do projeto:

    python atualizar_dados.py
    python atualizar_dados.py --forcar   # reindexa mesmo sem mudança (ex.: mudou o chunking)
"""
import collections
import difflib
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.request

import banco_dados
import faq
import pipeline_dados

# Para adicionar uma cidade: incluir o código IBGE de 6 dígitos aqui.
MUNICIPIOS = {"352900": "Marília"}

URL_CNES = "https://apidadosabertos.saude.gov.br/cnes/estabelecimentos"
TIPOS_UNIDADE = (1, 2)  # 1 = Posto de Saúde, 2 = Centro de Saúde/Unidade Básica
TAMANHO_PAGINA_CNES = 20

# Página oficial com os horários; o CNES só informa o turno. robots.txt sem
# restrição em 03/11/2026. Uma coleta por execução, sem pedir nada além destas.
PAGINAS_HORARIOS = {
    "352900": [
        "https://saude.marilia.sp.gov.br/-unidades-basicas-de-saude/",
        "https://saude.marilia.sp.gov.br/-unidades-de-saude-da-familia/",
    ],
}
MINIMO_HORARIOS = 20  # menos que isso: a página mudou de layout

# O portal da Prefeitura também publica horários. A Secretaria segue como fonte oficial;
# o portal só serve para avisar quando as duas publicações divergem (ex.: Nova Marília).
PAGINAS_PORTAL = {
    "352900": "https://www.marilia.sp.gov.br/portal/secretarias-paginas/16/unidades-de-saude---marilia-e-regiao/",
}
# Lista de WhatsApp das unidades, publicada pela Prefeitura
PAGINAS_WHATSAPP = {"352900": "https://www.marilia.sp.gov.br/whatsapp-unidades-de-saude/"}
MINIMO_WHATSAPP = 20

# Páginas do Ministério sobre o que é preciso para se vacinar
PAGINAS_NACIONAIS = {
    "gov_vacina_na_aps": ("Vacina na Atenção Primária à Saúde",
                          "https://www.gov.br/saude/pt-br/composicao/saps/vacina-na-aps"),
    "gov_faq_como_se_vacinar": ("O que é preciso ser feito para me vacinar?",
                                "https://www.gov.br/saude/pt-br/vacinacao/faq/vacinas/o-que-e-preciso-ser"),
}
MINIMO_CARACTERES_PAGINA = 200

URL_PUBLICACOES = "https://www.gov.br/saude/pt-br/vacinacao/publicacoes"
PADRAO_IN = r"instrucao-normativa-que-instrui-o-calendario-nacional-de-vacinacao-(\d{4})\.pdf"

# PDF abaixo disso não tem camada de texto (os calendários atuais do gov.br
# são assim) ou mudou de layout: melhor falhar e manter a versão anterior.
MINIMO_CARACTERES_PDF = 20000

FORCAR = "--forcar" in sys.argv

# Sem conexão com uma fonte, o job só fica vermelho depois de tantos dias sem
# coleta boa: é o lembrete para rodar do computador (o gov.br bloqueia o GitHub).
DIAS_SEM_COLETA = 30


def baixar(url: str, tentativas: int = 3) -> bytes:
    pedido = urllib.request.Request(url, headers={"User-Agent": "SmartFAQ-UBS/0.1 (projeto academico)"})
    for tentativa in range(tentativas):
        try:
            with urllib.request.urlopen(pedido, timeout=90) as resposta:
                return resposta.read()
        except OSError:
            if tentativa == tentativas - 1:
                raise
            time.sleep(2 ** tentativa)


def _sha256(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def unidades_do_cnes(codigo_ibge: str) -> list:
    """Unidades básicas do município que atendem pelo SUS (tira penitenciária etc.)."""
    por_codigo = {}
    for tipo in TIPOS_UNIDADE:
        numero_pagina = 0
        while True:
            # Desde nov/2026, offset é o número da página (0, 1, 2...), não de itens a pular
            url = (f"{URL_CNES}?codigo_municipio={codigo_ibge}&codigo_tipo_unidade={tipo}"
                   f"&limit={TAMANHO_PAGINA_CNES}&offset={numero_pagina}")
            pagina = json.loads(baixar(url))["estabelecimentos"]
            novos = {r["codigo_cnes"]: r for r in pagina if r["codigo_cnes"] not in por_codigo}
            por_codigo.update(novos)
            # Sem nada novo: a API ignorou o offset ou repetiu a página; parar evita laço infinito
            if len(pagina) < TAMANHO_PAGINA_CNES or not novos:
                break
            numero_pagina += 1
    registros = list(por_codigo.values())

    # E-mail repetido em várias unidades ou com domínio inválido é cadastro genérico: melhor não informar
    repeticoes = collections.Counter(r["endereco_email_estabelecimento"] for r in registros)

    def email_valido(email):
        return bool(email) and repeticoes[email] < 3 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}(?:\.[a-z]{2})?", email)

    unidades = []
    for r in registros:
        if r["estabelecimento_faz_atendimento_ambulatorial_sus"] != "SIM":
            continue
        endereco = " ".join(p for p in (r["endereco_estabelecimento"], r["numero_estabelecimento"]) if p)
        unidades.append({
            "codigo_cnes": r["codigo_cnes"],
            "codigo_ibge": codigo_ibge,
            "nome": (r["nome_fantasia"] or "").strip(),
            "endereco": endereco.strip(),
            "bairro": r["bairro_estabelecimento"] or "",
            "telefone": r["numero_telefone_estabelecimento"] or "",
            "email": r["endereco_email_estabelecimento"] if email_valido(r["endereco_email_estabelecimento"]) else "",
            "turno": r["descricao_turno_atendimento"] or "",
            "data_atualizacao": r["data_atualizacao"],
            # Posição informada ao CNES: aproximada, a tela avisa
            "latitude": r.get("latitude_estabelecimento_decimo_grau"),
            "longitude": r.get("longitude_estabelecimento_decimo_grau"),
        })
    return sorted(unidades, key=lambda u: u["codigo_cnes"])


def _texto_html(corpo: str) -> str:
    texto = re.sub(r"<(script|style)\b.*?</\1>|<[^>]+>", " ", corpo, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(texto)).strip()


def horarios_da_pagina(texto: str) -> list:
    """Cada unidade da página: nome, telefones (8 dígitos) e horário de atendimento."""
    unidades = []
    for bloco in re.split(r"(?=\b(?:UBS|USF) [A-ZÀ-Ÿ0-9])", texto):
        horario = re.search(r"Hor[áa]rio de Atendimento:\s*(das\s+[\d:h]+\s+às\s+[\d:h]+)", bloco, re.I)
        # Cada palavra do nome termina em espaço/aspas, para não comer o "R" de "Rua" nem o "A" de "Av."
        nome = re.match(r"(?:UBS|USF)(?: (?:[A-ZÀ-Ÿ0-9º.()]+|e)(?=[\s“\"]|$))+", bloco)
        if horario and nome:
            telefones = {re.sub(r"\D", "", t) for t in re.findall(r"\b\d{4}-?\d{4}\b", bloco[:horario.start()])}
            # "USF J.K. “D. Maria” (I e II)": o "I e II" vem depois do homenageado, antes do telefone
            cabecalho = re.split(r"Fones?:", bloco)[0]
            sufixo = " I e II" if re.search(r"\bI e II\b", cabecalho) and "I e II" not in nome.group(0) else ""
            unidades.append({"nome": nome.group(0).strip() + sufixo, "telefones": telefones, "horario": horario.group(1).strip()})
    return unidades


def _decodificar(corpo: bytes) -> str:
    # O portal da Prefeitura não é UTF-8: com "replace", "MARÍLIA" virava "MAR?LIA" e o nome não casava
    try:
        return corpo.decode("utf-8")
    except UnicodeDecodeError:
        return corpo.decode("latin-1")


def faixa_horario(texto: str) -> str:
    """'das 07h às 17h' e 'das 07 às 17h' viram '7h-17h': só para comparar publicações."""
    m = re.search(r"(\d{1,2})(?:[:h](\d{2}))?\s*h?\s*(?:às|as|a)\s*(\d{1,2})(?:[:h](\d{2}))?", texto or "")
    if not m:
        return (texto or "").strip().lower()
    hora = lambda h, mi: f"{int(h)}h{mi if mi and mi != '00' else ''}"  # noqa: E731
    return f"{hora(m[1], m[2])}-{hora(m[3], m[4])}"


def whatsapp_da_pagina(texto: str) -> list:
    """Cada linha "NOME – (14) 3417-7116" da lista da Prefeitura: nome, telefones e o número."""
    itens, fim_anterior = [], 0
    for m in re.finditer(r"\s[–—-]\s\((\d{2})\)\s*(\d{4,5})-?(\d{4})\b", texto):
        nome = []
        for palavra in reversed(texto[fim_anterior:m.start()].split()):
            # Nome em maiúsculas; "l e ll" é como a página escreve "I e II"
            if palavra in ("l", "ll", "e") or (palavra == palavra.upper() and re.search(r"[A-ZÀ-Ÿ0-9]", palavra)):
                nome.insert(0, {"l": "I", "ll": "II"}.get(palavra, palavra))
            else:
                break
        fim_anterior = m.end()
        if nome:
            numero = f"({m[1]}) {m[2]}-{m[3]}"
            itens.append({"nome": " ".join(nome), "telefones": {(m[2] + m[3])[-8:]}, "whatsapp": numero})
    return itens


def _nomes_possiveis(nome: str) -> list:
    # A Secretaria junta "USF JK I e II" em uma linha só; o CNES tem "USF JK" e "USF JK II"
    base = pipeline_dados._normalizar(nome)
    base = re.sub(r"^(?:ubs|usf|uas)\s+", "", base).strip()
    junto = re.fullmatch(r"(.+?) i e ii", base)
    return [junto.group(1), f"{junto.group(1)} ii"] if junto else [base]


def casar_horarios(unidades: list, pagina: list, campo: str = "horario") -> dict:
    """{codigo_cnes: item[campo]}. Casa pelo telefone, que é exato; o que sobrar, por nome parecido."""
    por_telefone = {re.sub(r"\D", "", u["telefone"])[-8:]: u for u in unidades if u["telefone"]}
    por_nome = {pipeline_dados._nome_base_unidade(u["nome"]): u for u in unidades}
    casados = {}
    for item in pagina:
        achou = [por_telefone[t] for t in item["telefones"] if t in por_telefone]
        for nome in _nomes_possiveis(item["nome"]):
            parecido = difflib.get_close_matches(nome, list(por_nome), n=1, cutoff=0.8)
            if parecido:
                achou.append(por_nome[parecido[0]])
        for unidade in achou:
            casados[unidade["codigo_cnes"]] = item[campo]
    return casados


def texto_de_pagina(corpo: str) -> str:
    # gov.br: o conteúdo fica entre id="content" e o que vem abaixo dele. Antes procurava
    # id="footer", que o gov.br não tem (é portal-footer): entrava o menu inteiro do site
    inicio = corpo.find('id="content"')
    fim = next((f for f in (corpo.find(m, inicio) for m in ('id="viewlet-below-content"', 'id="portal-footer"'))
                if f != -1), -1) if inicio != -1 else -1
    if inicio == -1 or fim == -1:
        raise ValueError("Página sem id=content: layout mudou")
    texto = _texto_html(corpo[corpo.find(">", inicio) + 1:corpo.rfind("<", 0, fim)])
    if len(texto) < MINIMO_CARACTERES_PAGINA:
        raise ValueError(f"Página com só {len(texto)} caracteres: layout mudou")
    return texto


def url_instrucao_normativa() -> str:
    """Acha a IN mais recente na página oficial (o nome muda todo ano)."""
    pagina = baixar(URL_PUBLICACOES).decode("utf-8", "replace")
    anos = re.findall(PADRAO_IN, pagina)
    if not anos:
        raise ValueError("Instrução Normativa não encontrada na página de publicações")
    ano = max(anos)
    return (f"{URL_PUBLICACOES}/instrucao-normativa-que-instrui-o-calendario-nacional-de-vacinacao-{ano}.pdf"
            "/@@download/file")


def texto_do_pdf(conteudo: bytes) -> str:
    with tempfile.TemporaryDirectory() as pasta:
        caminho = os.path.join(pasta, "documento.pdf")
        with open(caminho, "wb") as f:
            f.write(conteudo)
        texto = pipeline_dados.extrair_e_limpar_pdf(caminho)
    if len(texto) < MINIMO_CARACTERES_PDF:
        raise ValueError(f"PDF com só {len(texto)} caracteres de texto: sem camada de texto ou layout mudou")
    return texto


def _registrar_log(conexao, nome: str, status: str, detalhe: str = "") -> None:
    conexao.execute(
        "insert into log_ingestao (fonte_id, status, detalhe) "
        "values ((select id from fontes where nome = %s), %s, %s)",
        (nome, status, detalhe[:500]),
    )


def sincronizar_fonte(conexao, fonte: dict, hash_conteudo: str, gerar_textos, gravar_extra=None) -> str:
    """
    Compara o hash; se mudou, troca os chunks da fonte numa transação só
    (falhou no meio = nada muda). `gerar_textos` só roda se houver mudança,
    porque extrair e gerar embeddings é o trabalho caro.
    """
    linha = conexao.execute("select hash_conteudo from fontes where nome = %s", (fonte["nome"],)).fetchone()
    if linha and linha[0] == hash_conteudo and not FORCAR:
        with conexao.transaction():
            conexao.execute("update fontes set coletado_em = now() where nome = %s", (fonte["nome"],))
            _registrar_log(conexao, fonte["nome"], "sem_mudanca")
        return "sem_mudanca"

    textos = gerar_textos()
    embeddings = pipeline_dados.gerar_embeddings(textos)

    with conexao.transaction():
        fonte_id = conexao.execute(
            """
            insert into fontes (nome, titulo, url, orgao, codigo_ibge, hash_conteudo, coletado_em, atualizado_em)
            values (%(nome)s, %(titulo)s, %(url)s, %(orgao)s, %(codigo_ibge)s, %(hash)s, now(), now())
            on conflict (nome) do update set
              titulo = excluded.titulo, url = excluded.url, orgao = excluded.orgao,
              codigo_ibge = excluded.codigo_ibge, hash_conteudo = excluded.hash_conteudo,
              coletado_em = now(), atualizado_em = now()
            returning id
            """,
            {**fonte, "hash": hash_conteudo},
        ).fetchone()[0]
        conexao.execute("delete from chunks where fonte_id = %s", (fonte_id,))
        with conexao.cursor() as cursor:
            cursor.executemany(
                "insert into chunks (fonte_id, chunk_index, texto, embedding) "
                "values (%s, %s, %s, %s::extensions.vector)",
                [(fonte_id, i, t, str(e)) for i, (t, e) in enumerate(zip(textos, embeddings))],
            )
        if gravar_extra:
            gravar_extra(conexao)
        _registrar_log(conexao, fonte["nome"], "atualizado", f"{len(textos)} chunks")
    return "atualizado"


def gravar_unidades(conexao, codigo_ibge: str, unidades: list) -> None:
    with conexao.cursor() as cursor:
        cursor.executemany(
            """
            insert into unidades (codigo_cnes, codigo_ibge, nome, endereco, bairro, telefone, email, turno, data_atualizacao)
            values (%(codigo_cnes)s, %(codigo_ibge)s, %(nome)s, %(endereco)s, %(bairro)s, %(telefone)s,
                    %(email)s, %(turno)s, %(data_atualizacao)s)
            on conflict (codigo_cnes) do update set
              codigo_ibge = excluded.codigo_ibge, nome = excluded.nome, endereco = excluded.endereco,
              bairro = excluded.bairro, telefone = excluded.telefone, email = excluded.email,
              turno = excluded.turno, data_atualizacao = excluded.data_atualizacao
            """,
            unidades,
        )
    # Unidade que saiu do CNES sai daqui também
    conexao.execute(
        "delete from unidades where codigo_ibge = %s and not (codigo_cnes = any(%s))",
        (codigo_ibge, [u["codigo_cnes"] for u in unidades]),
    )


def atualizar_vacinacao(conexao) -> str:
    url = url_instrucao_normativa()
    conteudo = baixar(url)
    fonte = {
        "nome": "instrucao_normativa_vacinacao",
        "titulo": "Instrução Normativa do Calendário Nacional de Vacinação",
        "url": url.removesuffix("/@@download/file"),
        "orgao": "Ministério da Saúde",
        "codigo_ibge": None,
    }

    def gerar_textos():
        nome = fonte["nome"]
        return [c["texto"] for c in pipeline_dados.chunkar_documentos({nome: texto_do_pdf(conteudo)})]

    return sincronizar_fonte(conexao, fonte, _sha256(conteudo), gerar_textos)


def atualizar_unidades(conexao, codigo_ibge: str, municipio: str) -> str:
    unidades = unidades_do_cnes(codigo_ibge)
    if not unidades:  # API vazia não pode apagar as unidades que já temos
        raise ValueError(f"CNES não devolveu nenhuma unidade para {codigo_ibge}")
    # Queda brusca costuma ser mudança na API (em nov/2026 vieram 20 de 58 e o resto foi apagado)
    atuais = conexao.execute("select count(*) from unidades where codigo_ibge = %s", (codigo_ibge,)).fetchone()[0]
    if len(unidades) < 0.8 * atuais and not FORCAR:
        raise ValueError(f"CNES trouxe {len(unidades)} unidades e o banco tem {atuais}: "
                         "confira a API; se o fechamento for real, rode com --forcar")
    fonte = {
        "nome": f"cnes_unidades_{codigo_ibge}",
        "titulo": f"CNES: unidades básicas de saúde de {municipio}",
        "url": f"{URL_CNES}?codigo_municipio={codigo_ibge}",
        "orgao": "Ministério da Saúde",
        "codigo_ibge": codigo_ibge,
    }
    # A posição fica fora do hash: ela não entra no texto do RAG, e mudar só a posição
    # não pode invalidar as respostas do FAQ que usaram o CNES
    sem_posicao = [{k: v for k, v in u.items() if k not in ("latitude", "longitude")} for u in unidades]
    hash_conteudo = _sha256(json.dumps(sem_posicao, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    situacao = sincronizar_fonte(
        conexao, fonte, hash_conteudo,
        lambda: [pipeline_dados.texto_da_unidade(u, municipio) for u in unidades],
        lambda c: gravar_unidades(c, codigo_ibge, unidades),
    )
    with conexao.transaction(), conexao.cursor() as cursor:
        cursor.executemany(
            "update unidades set latitude = %(latitude)s, longitude = %(longitude)s where codigo_cnes = %(codigo_cnes)s",
            unidades,
        )
    return situacao


def atualizar_pagina_nacional(conexao, nome: str, titulo: str, url: str) -> str:
    texto = texto_de_pagina(baixar(url).decode("utf-8", "replace"))
    fonte = {"nome": nome, "titulo": titulo, "url": url, "orgao": "Ministério da Saúde", "codigo_ibge": None}
    return sincronizar_fonte(
        conexao, fonte, _sha256(texto.encode("utf-8")),
        lambda: [c["texto"] for c in pipeline_dados.chunkar_documentos({nome: texto})],
    )


def atualizar_horarios(conexao, codigo_ibge: str, municipio: str) -> str:
    pagina = []
    for url in PAGINAS_HORARIOS[codigo_ibge]:
        pagina += horarios_da_pagina(_texto_html(baixar(url).decode("utf-8", "replace")))
    if len(pagina) < MINIMO_HORARIOS:
        raise ValueError(f"Só {len(pagina)} horários na página da Secretaria: layout mudou")

    colunas = ("codigo_cnes", "nome", "telefone")
    unidades = [dict(zip(colunas, l)) for l in conexao.execute(
        "select codigo_cnes, nome, telefone from unidades where codigo_ibge = %s", (codigo_ibge,)
    ).fetchall()]
    casados = casar_horarios(unidades, pagina)
    nomes = {u["codigo_cnes"]: u["nome"] for u in unidades}
    fonte = {
        "nome": f"prefeitura_horarios_{codigo_ibge}",
        "titulo": f"Secretaria Municipal da Saúde de {municipio}: horários das unidades",
        "url": PAGINAS_HORARIOS[codigo_ibge][0],
        "orgao": f"Secretaria Municipal da Saúde de {municipio}",
        "codigo_ibge": codigo_ibge,
    }

    def gravar_horarios(c):
        c.execute("update unidades set horario = '' where codigo_ibge = %s", (codigo_ibge,))
        with c.cursor() as cursor:
            cursor.executemany(
                "update unidades set horario = %s where codigo_cnes = %s",
                [(h, cnes) for cnes, h in casados.items()],
            )

    # Quem pergunta sem citar a unidade também precisa de resposta
    horario_comum, quantas = collections.Counter(casados.values()).most_common(1)[0]
    resumo = (f"Horário de funcionamento das UBS e USF de {municipio}: {quantas} de {len(unidades)} unidades "
              f"atendem {horario_comum}. A página da Secretaria não informa os dias da semana nem feriados.")

    hash_conteudo = _sha256(json.dumps(sorted(casados.items()), ensure_ascii=False).encode("utf-8"))
    print(f"[ingestao] horários: {len(casados)} de {len(unidades)} unidades")
    return sincronizar_fonte(
        conexao, fonte, hash_conteudo,
        lambda: [resumo] + [f"{nomes[c]}: horário de atendimento {h}. Município: {municipio}." for c, h in casados.items()],
        gravar_horarios,
    )


def _unidades_do_banco(conexao, codigo_ibge: str) -> list:
    colunas = ("codigo_cnes", "nome", "telefone", "horario")
    return [dict(zip(colunas, l)) for l in conexao.execute(
        "select codigo_cnes, nome, telefone, horario from unidades where codigo_ibge = %s", (codigo_ibge,)
    ).fetchall()]


def divergencias_de_horario(unidades: list, casados_portal: dict) -> dict:
    """{codigo_cnes: texto} quando o portal publica outro horário que a Secretaria."""
    divergentes = {}
    for u in unidades:
        portal = casados_portal.get(u["codigo_cnes"])
        if portal and u["horario"] and faixa_horario(portal) != faixa_horario(u["horario"]):
            divergentes[u["codigo_cnes"]] = (f"{u['horario']} no site da Secretaria Municipal da Saúde; "
                                             f"{portal} no portal da Prefeitura")
    return divergentes


def atualizar_portal(conexao, codigo_ibge: str, municipio: str) -> str:
    url = PAGINAS_PORTAL[codigo_ibge]
    pagina = horarios_da_pagina(_texto_html(_decodificar(baixar(url))))
    if len(pagina) < MINIMO_HORARIOS:
        raise ValueError(f"Só {len(pagina)} horários no portal da Prefeitura: layout mudou")
    unidades = _unidades_do_banco(conexao, codigo_ibge)
    divergentes = divergencias_de_horario(unidades, casar_horarios(unidades, pagina))
    nomes = {u["codigo_cnes"]: u["nome"] for u in unidades}
    fonte = {
        "nome": f"prefeitura_portal_unidades_{codigo_ibge}",
        "titulo": f"Prefeitura de {municipio}: unidades de saúde (portal)",
        "url": url,
        "orgao": f"Prefeitura de {municipio}",
        "codigo_ibge": codigo_ibge,
    }

    def gravar(c):
        c.execute("update unidades set horario_divergente = '' where codigo_ibge = %s", (codigo_ibge,))
        with c.cursor() as cursor:
            cursor.executemany("update unidades set horario_divergente = %s where codigo_cnes = %s",
                               [(t, cnes) for cnes, t in divergentes.items()])

    textos = [f"{nomes[c]}: horário a confirmar com a unidade. As publicações divergem: {t}. Município: {municipio}."
              for c, t in divergentes.items()] or [
        f"As publicações de horário da Secretaria e do portal da Prefeitura de {municipio} conferem."]
    print(f"[ingestao] portal: {len(divergentes)} horário(s) divergente(s)")
    hash_conteudo = _sha256(json.dumps(sorted(divergentes.items()), ensure_ascii=False).encode("utf-8"))
    return sincronizar_fonte(conexao, fonte, hash_conteudo, lambda: textos, gravar)


def atualizar_whatsapp(conexao, codigo_ibge: str, municipio: str) -> str:
    url = PAGINAS_WHATSAPP[codigo_ibge]
    pagina = whatsapp_da_pagina(_texto_html(_decodificar(baixar(url))))
    if len(pagina) < MINIMO_WHATSAPP:
        raise ValueError(f"Só {len(pagina)} números na lista de WhatsApp: layout mudou")
    unidades = _unidades_do_banco(conexao, codigo_ibge)
    casados = casar_horarios(unidades, pagina, campo="whatsapp")
    nomes = {u["codigo_cnes"]: u["nome"] for u in unidades}
    fonte = {
        "nome": f"prefeitura_whatsapp_{codigo_ibge}",
        "titulo": f"Prefeitura de {municipio}: WhatsApp das unidades de saúde",
        "url": url,
        "orgao": f"Prefeitura de {municipio}",
        "codigo_ibge": codigo_ibge,
    }

    def gravar(c):
        c.execute("update unidades set whatsapp = '' where codigo_ibge = %s", (codigo_ibge,))
        with c.cursor() as cursor:
            cursor.executemany("update unidades set whatsapp = %s where codigo_cnes = %s",
                               [(w, cnes) for cnes, w in casados.items()])

    print(f"[ingestao] whatsapp: {len(casados)} de {len(unidades)} unidades")
    hash_conteudo = _sha256(json.dumps(sorted(casados.items()), ensure_ascii=False).encode("utf-8"))
    return sincronizar_fonte(
        conexao, fonte, hash_conteudo,
        lambda: [f"{nomes[c]}: WhatsApp divulgado pela Prefeitura {w}. Município: {municipio}." for c, w in casados.items()],
        gravar,
    )


def main() -> int:
    tarefas = [("instrucao_normativa_vacinacao", atualizar_vacinacao)]
    for nome, (titulo, url) in PAGINAS_NACIONAIS.items():
        tarefas.append((nome, lambda c, n=nome, t=titulo, u=url: atualizar_pagina_nacional(c, n, t, u)))
    for codigo_ibge, municipio in MUNICIPIOS.items():
        tarefas.append((
            f"cnes_unidades_{codigo_ibge}",
            lambda c, i=codigo_ibge, m=municipio: atualizar_unidades(c, i, m),
        ))
        if codigo_ibge in PAGINAS_HORARIOS:  # depois do CNES: casa com as unidades já gravadas
            tarefas.append((
                f"prefeitura_horarios_{codigo_ibge}",
                lambda c, i=codigo_ibge, m=municipio: atualizar_horarios(c, i, m),
            ))
        if codigo_ibge in PAGINAS_PORTAL:  # depois dos horários: compara com eles
            tarefas.append((
                f"prefeitura_portal_unidades_{codigo_ibge}",
                lambda c, i=codigo_ibge, m=municipio: atualizar_portal(c, i, m),
            ))
        if codigo_ibge in PAGINAS_WHATSAPP:
            tarefas.append((
                f"prefeitura_whatsapp_{codigo_ibge}",
                lambda c, i=codigo_ibge, m=municipio: atualizar_whatsapp(c, i, m),
            ))

    falhas = 0
    with banco_dados.conectar() as conexao:
        for nome, tarefa in tarefas:
            try:
                print(f"[ingestao] {nome}: {tarefa(conexao)}")
            except Exception as erro:
                detalhe = f"{type(erro).__name__}: {erro}"
                _registrar_log(conexao, nome, "erro", detalhe)
                if isinstance(erro, OSError) and coleta_recente(conexao, nome):
                    # O gov.br recusa a conexão dos servidores do GitHub; a versão anterior segue valendo
                    print(f"::warning::[ingestao] {nome}: sem conexão, mantida a versão anterior ({detalhe})")
                    continue
                falhas += 1
                print(f"[ingestao] {nome}: ERRO {detalhe}")
    try:
        # Depois das fontes: rascunho do que não tem resposta vigente, para a revisão do grupo
        print(f"[faq] {faq.main()}")
    except Exception as erro:  # sem rascunho o item segue "em atualização"; não derruba o job
        print(f"::warning::[faq] {type(erro).__name__}: {erro}")
    return 1 if falhas else 0


def coleta_recente(conexao, nome: str) -> bool:
    """Falha de rede só vira erro quando a última coleta boa passou de DIAS_SEM_COLETA."""
    linha = conexao.execute(
        "select coletado_em > now() - make_interval(days => %s) from fontes where nome = %s",
        (DIAS_SEM_COLETA, nome),
    ).fetchone()
    return bool(linha and linha[0])


if __name__ == "__main__":
    sys.exit(main())
