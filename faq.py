"""
Catálogo do conteúdo editorial (FAQ e calendário de vacinação) e o caminho de
cada resposta: rascunho do RAG -> revisão do grupo -> (revisão profissional) -> público.

- O RAG só gera RASCUNHOS (tabela rascunhos_faq). Nada gerado aparece ao público
  sem um revisor identificado (python revisar.py).
- A interface só lê respostas_faq (respostas_publicas) e só o que continua
  vigente: uma resposta vale enquanto as fontes que ela usou não mudarem. Mudou
  uma fonte, o item mostra "Resposta em atualização" até a nova aprovação.
- Gerar é coisa do job e da ferramenta de revisão, nunca da página pública.
- O catálogo é escolhido pelo grupo: nada do que as pessoas digitam entra aqui (LGPD).
"""
import hashlib
import json
import os
from datetime import timezone

import banco_dados

VACINAS, UNIDADES, DOCUMENTOS = "Vacinas", "Unidades e horários", "Documentos"
CATEGORIAS = ["Todos", VACINAS, UNIDADES, DOCUMENTOS]

# id estável -> pergunta enviada ao RAG. Mudar o texto gera um rascunho novo para revisão.
ITENS = {
    "documentos-vacina": "Preciso levar algum documento para tomar vacina?",
    "onde-vacinar": "Onde posso me vacinar?",
    "horario-ubs": "Qual o horário de atendimento das UBS de Marília?",
    "bebe-2-meses": "Quais vacinas meu bebê de 2 meses toma?",
    "idoso": "Quais vacinas um idoso deve tomar?",
    "dengue": "Para quem é indicada a vacina da dengue?",
    "hpv": "Quem pode tomar a vacina do HPV?",
    "gestante": "Estou grávida, quais vacinas devo tomar?",
    "joquei": "Onde fica o posto Jóquei Clube?",
    "cafezal": "Que horas abre o postinho do Alto Cafezal?",
    "toffoli": "Qual o telefone da USF Tóffoli?",
    "domingo": "A UBS funciona aos domingos?",
    "crianca-ao-nascer": "Quais vacinas o bebê toma ao nascer?",
    **{f"crianca-{n}-meses": f"Quais vacinas a criança toma aos {n} meses?" for n in (3, 4, 5, 6, 9, 12, 15)},
    "crianca-4-anos": "Quais vacinas a criança toma aos 4 anos?",
    "jovem-caderneta": "Quais vacinas um adolescente ou jovem deve ter em dia?",
    "adulto-caderneta": "Quais vacinas um adulto deve ter em dia?",
    "adulto-reforcos": "De quanto em quanto tempo o adulto deve tomar o reforço da vacina dupla adulto (dT)?",
    "idoso-temporada": "Com que frequência a pessoa idosa deve tomar a vacina contra a gripe (influenza)?",
    "idoso-semestre": "Com que frequência a pessoa idosa deve tomar a vacina contra a covid-19?",
    # Do jeito que a IN escreve ("avaliar a situação vacinal logo no início do pré-natal", na hepatite B)
    "gestante-inicio": "Gestante sem esquema completo de hepatite B: o que fazer no início do pré-natal?",
    "gestante-20-semanas": "A partir de quantas semanas de gestação a gestante deve tomar a vacina dTpa?",
    "gestante-28-semanas": ("A partir de quantas semanas de gestação a gestante deve tomar a vacina "
                            "contra o vírus sincicial respiratório (VSR)?"),
}

# Ordem da tela: as 6 primeiras aparecem logo, as outras em "Ver todas".
FAQ = [
    ("documentos-vacina", DOCUMENTOS), ("onde-vacinar", VACINAS), ("horario-ubs", UNIDADES),
    ("bebe-2-meses", VACINAS), ("idoso", VACINAS), ("dengue", VACINAS),
    ("hpv", VACINAS), ("gestante", VACINAS), ("joquei", UNIDADES),
    ("cafezal", UNIDADES), ("toffoli", UNIDADES), ("domingo", UNIDADES),
]
ATALHOS = [("cafezal", "Horário do Alto Cafezal"), ("documentos-vacina", "Documentos para vacinar")]

# (fase, nome, introdução, [(marco, nome, item)]). Faixas iguais às do pipeline (FAIXAS_GRUPOS).
CALENDARIO = [
    ("crianca", "Criança", "Do nascimento aos 9 anos. Escolha a idade para ver as vacinas do marco.", [
        ("ao-nascer", "Ao nascer", "crianca-ao-nascer"),
        ("2-meses", "2 meses", "bebe-2-meses"),
        *[(f"{n}-meses", f"{n} meses", f"crianca-{n}-meses") for n in (3, 4, 5, 6, 9, 12, 15)],
        ("4-anos", "4 anos", "crianca-4-anos"),
    ]),
    ("jovem", "Adolescente e jovem", "Dos 10 aos 24 anos. A idade e o histórico vacinal orientam a consulta.", [
        ("caderneta", "Revisão da caderneta", "jovem-caderneta"),
        ("hpv", "Vacinação contra HPV", "hpv"),
    ]),
    ("adulto", "Adulto", "Dos 25 aos 59 anos. A equipe considera as doses já registradas.", [
        ("caderneta", "Revisão da caderneta", "adulto-caderneta"),
        ("reforcos", "Reforços", "adulto-reforcos"),
    ]),
    ("idoso", "Pessoa idosa", "A partir dos 60 anos. Duas vacinas com repetição periódica.", [
        ("temporada", "A cada temporada", "idoso-temporada"),
        ("semestre", "A cada semestre", "idoso-semestre"),
    ]),
    ("gestante", "Gestante", "Do início da gestação ao nascimento. Confira os marcos com a equipe do pré-natal.", [
        ("inicio", "Primeira consulta", "gestante-inicio"),
        ("20-semanas", "A partir de 20 semanas", "gestante-20-semanas"),
        ("28-semanas", "A partir de 28 semanas", "gestante-28-semanas"),
    ]),
]
# Perguntas amplas do FAQ: visão geral + acesso aos marcos da fase.
FASE_DA_PERGUNTA_AMPLA = {"idoso": "idoso", "gestante": "gestante"}

# Conteúdo de vacinação só vai ao público depois também da revisão de um profissional de saúde.
EXIGE_REVISAO_PROFISSIONAL = (
    {item for _, _, _, marcos in CALENDARIO for _, _, item in marcos}
    | {"bebe-2-meses", "idoso", "dengue", "hpv", "gestante"}
)

# Só no computador, para as jornadas de aceite: acrescenta uma pergunta e um marco
# fictícios. O app publicado nunca define essa variável.
_TESTE = os.environ.get("SMARTFAQ_CATALOGO_TESTE")
if _TESTE:
    ITENS[f"teste-{_TESTE}-item"] = f"Pergunta fictícia de teste {_TESTE}"
    FAQ.append((f"teste-{_TESTE}-item", VACINAS))
    CALENDARIO[0][3].append(("teste", "Marco de teste", f"teste-{_TESTE}-item"))

CHECKLIST = [
    "A resposta confere com o documento de origem citado",
    "O documento de origem e a vigência estão corretos",
    "A faixa etária ou a etapa da gestação está correta",
    "As exceções relevantes estão presentes",
    "Não há diagnóstico, prescrição ou orientação clínica",
]

# Erro de modelo, de busca ou bloqueio é passageiro: não vira rascunho
STATUS_GUARDAVEIS = {"respondida", "sem_evidencia"}
CODIGO_IBGE = "352900"


def marco_do_item(item: str):
    """(fase, marco) em que o item aparece no calendário, ou None."""
    for fase, _, _, marcos in CALENDARIO:
        for marco, _, i in marcos:
            if i == item:
                return fase, marco
    return None


# ------------------------------------------------------------------ versões

def _versoes_das_fontes(conexao) -> dict:
    """{nome: atualizado_em ISO} das fontes que o app usa, mais "*" = a mais recente."""
    linhas = conexao.execute(
        "select nome, atualizado_em, codigo_ibge from fontes"
    ).fetchall()
    # Em UTC: o texto não pode mudar com o fuso da sessão
    versoes = {n: a.astimezone(timezone.utc).isoformat() for n, a, _ in linhas}
    escopo = [versoes[n] for n, _, c in linhas if c is None or c == CODIGO_IBGE]
    versoes["*"] = max(escopo) if escopo else ""
    return versoes


def versoes_usadas(conexao, nomes_fontes: list) -> dict:
    """Versão das fontes que a resposta usou. Sem fonte (sem evidência): depende de todas."""
    atuais = _versoes_das_fontes(conexao)
    if not nomes_fontes:
        return {"*": atuais["*"]}
    return {n: atuais.get(n, "") for n in nomes_fontes}


def vigente(fontes_versao: dict, atuais: dict) -> bool:
    return bool(fontes_versao) and all(atuais.get(n) == v and v for n, v in fontes_versao.items())


def versao_do_rascunho(rascunho: dict) -> str:
    """Código curto do que o revisor leu: texto, status, reformulação e versão de cada fonte."""
    conteudo = [rascunho["pergunta"], rascunho["resposta"], rascunho["status"],
                rascunho["pergunta_reformulada"], sorted(rascunho["fontes_versao"].items())]
    return hashlib.sha256(json.dumps(conteudo, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


# ------------------------------------------------------------------ leitura pública

def respostas_publicas(conexao, itens=None) -> dict:
    """
    {item: {...}} só do que foi aprovado, é do catálogo e continua vigente.
    Nunca lê rascunhos_faq: é a única leitura que a interface pública faz.
    """
    itens = list(itens if itens is not None else ITENS)
    atuais = _versoes_das_fontes(conexao)
    detalhes = {n: {"titulo": t, "url": u, "atualizado_em": a} for n, t, u, a in conexao.execute(
        "select nome, titulo, url, atualizado_em from fontes").fetchall()}
    linhas = conexao.execute(
        "select item, pergunta, resposta, status, pergunta_reformulada, fontes_versao, revisado_em, "
        "exige_revisao_profissional, revisao_profissional_em from respostas_faq "
        "where item = any(%s) and revisado_por is not null",
        (itens,),
    ).fetchall()
    publicas = {}
    for item, pergunta, resposta, status, reform, versoes, revisado_em, exige, prof_em in linhas:
        if not vigente(versoes or {}, atuais) or (exige and prof_em is None) or ITENS.get(item, pergunta) != pergunta:
            continue
        publicas[item] = {
            "pergunta": pergunta, "resposta": resposta, "status": status, "pergunta_reformulada": reform,
            "revisado_em": revisado_em, "revisao_profissional_em": prof_em,
            "fontes": [{"nome": n, **detalhes[n]} for n in versoes if n in detalhes],
        }
    return publicas


# ------------------------------------------------------------------ geração de rascunho

def _rascunho(conexao, item: str, travar: bool = False):
    cursor = conexao.execute(
        "select item, pergunta, resposta, status, pergunta_reformulada, fontes_versao, gerado_em, "
        "aprovado_versao, aprovado_por, aprovado_em, exige_revisao_profissional "
        f"from rascunhos_faq where item = %s{' for update' if travar else ''}",
        (item,),
    )
    linha = cursor.fetchone()
    return dict(zip([c.name for c in cursor.description], linha)) if linha else None


def _publicada(conexao, item: str):
    cursor = conexao.execute(
        "select item, pergunta, resposta, fontes_versao, versao, revisado_por, revisado_em, "
        "exige_revisao_profissional, revisao_profissional_em from respostas_faq where item = %s",
        (item,),
    )
    linha = cursor.fetchone()
    return dict(zip([c.name for c in cursor.description], linha)) if linha else None


def garantir_rascunho(conexao, item: str, pergunta: str, responder, refazer: bool = False) -> str:
    """
    Gera o rascunho do item se ele não tem resposta publicada vigente nem rascunho em dia.
    Uma geração por item de cada vez, mesmo entre processos (lock do Postgres preso à
    transação). Se o processo cair no meio, a transação é desfeita: nada parcial fica
    gravado e a próxima execução retoma. Nunca mexe na resposta publicada.
    `responder(pergunta)` devolve um ResultadoRAG. `refazer` gera de novo mesmo com resposta
    publicada ou rascunho em dia (ex.: depois de corrigir a busca); a publicada só muda na aprovação.
    """
    with conexao.transaction():
        livre = conexao.execute(
            "select pg_try_advisory_xact_lock(hashtextextended(%s, 0))", (f"smartfaq-rascunho:{item}",)
        ).fetchone()[0]
        if not livre:
            return "em_geracao"
        atuais = _versoes_das_fontes(conexao)
        publicada = _publicada(conexao, item)
        if (not refazer and publicada and publicada["revisado_por"] and publicada["pergunta"] == pergunta
                and vigente(publicada["fontes_versao"] or {}, atuais)):
            return "publicada"
        rascunho = _rascunho(conexao, item)
        if not refazer and rascunho and rascunho["pergunta"] == pergunta and vigente(rascunho["fontes_versao"], atuais):
            return "pendente"
        resultado = responder(pergunta)
        if resultado.status not in STATUS_GUARDAVEIS:
            return "erro"
        conexao.execute(
            "insert into rascunhos_faq (item, pergunta, resposta, status, pergunta_reformulada, fontes_versao) "
            "values (%s, %s, %s, %s, %s, %s) on conflict (item) do update set "
            "pergunta = excluded.pergunta, resposta = excluded.resposta, status = excluded.status, "
            "pergunta_reformulada = excluded.pergunta_reformulada, fontes_versao = excluded.fontes_versao, "
            "gerado_em = now(), aprovado_versao = null, aprovado_por = null, aprovado_em = null, "
            "exige_revisao_profissional = false",
            (item, pergunta, resultado.resposta, resultado.status, resultado.pergunta_reformulada,
             json.dumps(versoes_usadas(conexao, resultado.fontes))),
        )
        return "gerado"


def gerar_faltantes(conexao, responder, itens=None, refazer: bool = False) -> str:
    """Rascunho para cada item sem resposta vigente. Erro ou falta de cota: tenta de novo na próxima."""
    contagem = {}
    for item, pergunta in (itens or ITENS).items():
        estado = garantir_rascunho(conexao, item, pergunta, responder, refazer)
        contagem[estado] = contagem.get(estado, 0) + 1
    return ", ".join(f"{n} {e}" for e, n in sorted(contagem.items()))


# ------------------------------------------------------------------ revisão

def _historico(conexao, item, versao, acao, rascunho, revisor, checklist=None, nota=None):
    conexao.execute(
        "insert into revisoes_faq (item, versao, acao, pergunta, resposta, fontes_versao, revisor, checklist, nota) "
        "values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (item, versao, acao, rascunho["pergunta"], rascunho["resposta"], json.dumps(rascunho["fontes_versao"]),
         revisor, json.dumps(checklist) if checklist is not None else None, nota),
    )


def _publicar(conexao, rascunho, versao, revisor, revisado_em, exige, profissional=None):
    conexao.execute(
        "insert into respostas_faq (item, pergunta, resposta, status, dentro_escopo, pergunta_reformulada, "
        "fontes_versao, versao, versao_fontes, gerado_em, revisado_por, revisado_em, exige_revisao_profissional, "
        "revisao_profissional_por, revisao_profissional_em) "
        "values (%s, %s, %s, %s, true, %s, %s, %s, (select max(atualizado_em) from fontes), %s, %s, %s, %s, %s, "
        "case when %s::text is null then null else now() end) "
        "on conflict (item) do update set pergunta = excluded.pergunta, resposta = excluded.resposta, "
        "status = excluded.status, pergunta_reformulada = excluded.pergunta_reformulada, "
        "fontes_versao = excluded.fontes_versao, versao = excluded.versao, versao_fontes = excluded.versao_fontes, "
        "gerado_em = excluded.gerado_em, revisado_por = excluded.revisado_por, revisado_em = excluded.revisado_em, "
        "exige_revisao_profissional = excluded.exige_revisao_profissional, "
        "revisao_profissional_por = excluded.revisao_profissional_por, "
        "revisao_profissional_em = excluded.revisao_profissional_em",
        (rascunho["item"], rascunho["pergunta"], rascunho["resposta"], rascunho["status"],
         rascunho["pergunta_reformulada"], json.dumps(rascunho["fontes_versao"]), versao, rascunho["gerado_em"],
         revisor, revisado_em, exige, profissional, profissional),
    )
    conexao.execute("delete from rascunhos_faq where item = %s", (rascunho["item"],))


def _conferir(conexao, item, versao):
    """Trava o rascunho e confere se é exatamente a versão lida e se as fontes seguem vigentes."""
    rascunho = _rascunho(conexao, item, travar=True)
    if not rascunho:
        return None, "sem_rascunho"
    if versao_do_rascunho(rascunho) != versao:
        return rascunho, "versao_mudou"
    if not vigente(rascunho["fontes_versao"], _versoes_das_fontes(conexao)):
        return rascunho, "fontes_mudaram"
    return rascunho, "ok"


def aprovar(conexao, item, versao, revisor, checklist, exige_profissional=False, nota=None) -> str:
    """Aprovação editorial do grupo, só da versão lida. Publica e registra na mesma transação."""
    if not (revisor or "").strip():
        return "sem_revisor"
    if not checklist or not all(checklist.values()):
        return "checklist_incompleto"
    with conexao.transaction():
        rascunho, situacao = _conferir(conexao, item, versao)
        if situacao != "ok":
            return situacao
        exige = exige_profissional or item in EXIGE_REVISAO_PROFISSIONAL
        _historico(conexao, item, versao, "aprovada", rascunho, revisor.strip(), checklist, nota)
        if exige:
            conexao.execute(
                "update rascunhos_faq set aprovado_versao = %s, aprovado_por = %s, aprovado_em = now(), "
                "exige_revisao_profissional = true where item = %s",
                (versao, revisor.strip(), item),
            )
            return "aguardando_profissional"
        _publicar(conexao, rascunho, versao, revisor.strip(), conexao.execute("select now()").fetchone()[0], False)
        return "publicada"


def registrar_revisao_profissional(conexao, item, versao, profissional, nota=None) -> str:
    """Revisão de um profissional de saúde, da mesma versão que o grupo aprovou. Aí o item vai ao público."""
    if not (profissional or "").strip():
        return "sem_profissional"
    with conexao.transaction():
        rascunho, situacao = _conferir(conexao, item, versao)
        if situacao != "ok":
            return situacao
        if rascunho["aprovado_versao"] != versao:
            return "falta_aprovacao_editorial"
        _historico(conexao, item, versao, "revisao_profissional", rascunho, profissional.strip(), nota=nota)
        _publicar(conexao, rascunho, versao, rascunho["aprovado_por"], rascunho["aprovado_em"], True,
                  profissional.strip())
        return "publicada"


def aprovar_em_lote(conexao, revisor, motivo, dispensar_profissional=False, itens=None) -> dict:
    """
    Publica de uma vez os rascunhos em dia, SEM leitura item a item. Fica no histórico como
    aprovação em lote, com o motivo. Com dispensar_profissional, os itens de vacinação vão ao
    público sem revisão profissional (registrado na nota) e a tela avisa isso a quem lê.
    Rascunho com fonte desatualizada não é publicado: o job gera outro.
    """
    if not (revisor or "").strip() or not (motivo or "").strip():
        return {"sem_revisor_ou_motivo": 1}
    contagem = {}
    for item in (itens or ITENS):
        with conexao.transaction():
            rascunho = _rascunho(conexao, item, travar=True)
            if not rascunho:
                estado = "sem_rascunho"
            elif not vigente(rascunho["fontes_versao"], _versoes_das_fontes(conexao)):
                estado = "fontes_mudaram"
            else:
                versao = versao_do_rascunho(rascunho)
                vacinacao = item in EXIGE_REVISAO_PROFISSIONAL
                nota = f"Aprovação em lote, sem leitura item a item. Motivo: {motivo.strip()}"
                if vacinacao and dispensar_profissional:
                    nota += " Revisão profissional dispensada."
                _historico(conexao, item, versao, "aprovada", rascunho, revisor.strip(), nota=nota)
                if vacinacao and not dispensar_profissional:
                    conexao.execute(
                        "update rascunhos_faq set aprovado_versao = %s, aprovado_por = %s, aprovado_em = now(), "
                        "exige_revisao_profissional = true where item = %s", (versao, revisor.strip(), item))
                    estado = "aguardando_profissional"
                else:
                    _publicar(conexao, rascunho, versao, revisor.strip(),
                              conexao.execute("select now()").fetchone()[0], False)
                    estado = "publicada"
        contagem[estado] = contagem.get(estado, 0) + 1
    return contagem


def devolver(conexao, item, revisor, motivo) -> str:
    """Recusa o rascunho (fica no histórico) e o apaga; o job gera outro na próxima execução."""
    if not (revisor or "").strip() or not (motivo or "").strip():
        return "sem_revisor_ou_motivo"
    with conexao.transaction():
        rascunho = _rascunho(conexao, item, travar=True)
        if not rascunho:
            return "sem_rascunho"
        _historico(conexao, item, versao_do_rascunho(rascunho), "devolvida", rascunho, revisor.strip(), nota=motivo)
        conexao.execute("delete from rascunhos_faq where item = %s", (item,))
        return "devolvida"


def estado_dos_itens(conexao) -> list:
    """Uma linha por item do catálogo, para o revisor saber o que falta."""
    atuais = _versoes_das_fontes(conexao)
    estados = []
    for item, pergunta in ITENS.items():
        publicada, rascunho = _publicada(conexao, item), _rascunho(conexao, item)
        if (publicada and publicada["revisado_por"] and publicada["pergunta"] == pergunta
                and vigente(publicada["fontes_versao"] or {}, atuais)):
            if publicada["exige_revisao_profissional"] and not publicada["revisao_profissional_em"]:
                estado = "publicada sem revisão profissional"  # não deve acontecer
            else:
                estado = "publicada"
        elif rascunho and not vigente(rascunho["fontes_versao"], atuais):
            estado = "rascunho desatualizado (fonte mudou)"
        elif rascunho and rascunho["aprovado_versao"] == versao_do_rascunho(rascunho):
            estado = "aprovada pelo grupo, aguardando revisão profissional"
        elif rascunho:
            estado = "rascunho pendente de revisão"
        else:
            estado = "sem rascunho"
        if publicada and publicada["revisado_por"] and estado != "publicada":
            estado += " · publicada anterior em atualização"
        estados.append({"item": item, "pergunta": pergunta, "estado": estado,
                        "exige_profissional": item in EXIGE_REVISAO_PROFISSIONAL})
    return estados


# ------------------------------------------------------------------ job

def gemini_api_key():
    return os.environ.get("GEMINI_API_KEY") or banco_dados.segredo("GEMINI_API_KEY")


def main() -> str:
    import pipeline_dados
    import rag

    chave = gemini_api_key()
    if not chave:
        return "sem GEMINI_API_KEY, rascunhos não gerados"
    pipeline_dados.inicializar()
    llm = rag.criar_chamar_llm_gemini(chave, modelo=os.environ.get("GEMINI_MODEL") or banco_dados.segredo("GEMINI_MODEL"))
    with banco_dados.conectar() as conexao:
        return gerar_faltantes(
            conexao,
            lambda p: rag.responder_assistente(p, pipeline_dados.buscar, llm, reformular=llm),
        )


if __name__ == "__main__":
    print(f"[faq] {main()}")
