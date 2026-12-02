"""
Revisão do conteúdo editorial (FAQ e calendário) antes de ir ao público.

    python revisar.py listar
    python revisar.py mostrar <item>                 mostra o rascunho e o CÓDIGO DA VERSÃO lida
    python revisar.py aprovar <item> --versao <código> --revisor "Nome Sobrenome"
                      [--exige-profissional] [--nota "..."]
    python revisar.py revisao-profissional <item> --versao <código> --profissional "Nome, registro"
    python revisar.py devolver <item> --revisor "Nome" --motivo "..."
    python revisar.py gerar [<item>] [--refazer]     gera rascunho do que falta (gasta Gemini); --refazer
                                                     gera de novo um item já publicado (a publicada só
                                                     muda quando o novo rascunho for aprovado)
    python revisar.py aprovar-lote --revisor "Nome" --motivo "..." [--dispensar-profissional]
                      publica de uma vez todos os rascunhos em dia, SEM leitura item a item;
                      fica registrado como lote, com o motivo, no histórico

Só a versão lida pode ser aprovada: se o texto ou uma fonte mudou depois do
"mostrar", nada é publicado e é preciso ler de novo. Itens de vacinação também
precisam da revisão de um profissional de saúde antes de aparecer.
"""
import argparse
import sys

import banco_dados
import faq

MENSAGENS = {
    "publicada": "Publicado: o item já aparece na interface.",
    "aguardando_profissional": "Aprovação do grupo registrada. O item aparece depois da revisão profissional.",
    "versao_mudou": "O rascunho mudou desde a sua leitura. Nada foi publicado: rode 'mostrar' e leia a versão nova.",
    "fontes_mudaram": "Uma fonte mudou desde a geração. Nada foi publicado: o job gera um rascunho novo.",
    "sem_rascunho": "Não há rascunho para esse item.",
    "falta_aprovacao_editorial": "Essa versão ainda não foi aprovada pelo grupo.",
    "checklist_incompleto": "Checklist não confirmado: nada foi publicado.",
    "sem_revisor": "Informe --revisor com o nome de quem revisou.",
    "sem_profissional": "Informe --profissional com nome e registro.",
    "sem_revisor_ou_motivo": "Informe --revisor e --motivo.",
    "devolvida": "Rascunho devolvido; o job gera outro na próxima execução.",
}


def listar(conexao):
    for e in faq.estado_dos_itens(conexao):
        prof = " [exige revisão profissional]" if e["exige_profissional"] else ""
        print(f"{e['item']:<22} {e['estado']}{prof}\n{'':<22} {e['pergunta']}")


def mostrar(conexao, item):
    rascunho = faq._rascunho(conexao, item)
    if not rascunho:
        print(MENSAGENS["sem_rascunho"])
        return
    detalhes = {n: (t, u, a) for n, t, u, a in conexao.execute("select nome, titulo, url, atualizado_em from fontes")}
    marco = faq.marco_do_item(item)
    print(f"Item: {item}\nPergunta: {rascunho['pergunta']}")
    if marco:
        fase = next(f for f in faq.CALENDARIO if f[0] == marco[0])
        nome_marco = next(n for m, n, _ in fase[3] if m == marco[1])
        print(f"Calendário: {fase[1]} · {nome_marco} ({fase[2]})")
    print(f"Status do RAG: {rascunho['status']}  ·  gerado em {rascunho['gerado_em']:%d/%m/%Y %H:%M}")
    if rascunho["pergunta_reformulada"]:
        print(f"Entendida como: {rascunho['pergunta_reformulada']}")
    print("\n" + rascunho["resposta"] + "\n\nFontes usadas (versão):")
    for nome, versao in rascunho["fontes_versao"].items():
        titulo, url, _ = detalhes.get(nome, (nome, "", None))
        print(f"  - {titulo} · {url} · versão {versao}")
    print(f"\nExige revisão profissional: {'sim' if item in faq.EXIGE_REVISAO_PROFISSIONAL else 'não'}")
    if rascunho["aprovado_versao"]:
        print(f"Aprovado pelo grupo: {rascunho['aprovado_por']} em {rascunho['aprovado_em']:%d/%m/%Y %H:%M}")
    print(f"\nCÓDIGO DA VERSÃO: {faq.versao_do_rascunho(rascunho)}")


def _checklist_interativo() -> dict:
    respostas = {}
    for pergunta in faq.CHECKLIST:
        respostas[pergunta] = input(f"{pergunta}? (s/n) ").strip().lower() == "s"
    return respostas


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Revisão do FAQ e do calendário do SmartFAQ")
    p.add_argument("acao", choices=["listar", "mostrar", "aprovar", "revisao-profissional", "devolver", "gerar",
                                    "aprovar-lote"])
    p.add_argument("item", nargs="?")
    p.add_argument("--versao")
    p.add_argument("--revisor")
    p.add_argument("--profissional")
    p.add_argument("--motivo")
    p.add_argument("--nota")
    p.add_argument("--exige-profissional", action="store_true")
    p.add_argument("--dispensar-profissional", action="store_true")
    p.add_argument("--refazer", action="store_true")
    a = p.parse_args(argv)

    if a.acao == "gerar":
        itens = {a.item: faq.ITENS[a.item]} if a.item else None
        print(faq.main() if itens is None else _gerar_um(itens, a.refazer))
        return 0
    if a.acao == "aprovar-lote":
        with banco_dados.conectar() as conexao:
            contagem = faq.aprovar_em_lote(conexao, a.revisor, a.motivo, a.dispensar_profissional)
        print(", ".join(f"{n} {e}" for e, n in sorted(contagem.items())))
        return 0 if "sem_revisor_ou_motivo" not in contagem else 1
    if a.acao != "listar" and a.item not in faq.ITENS:
        print(f"Item desconhecido: {a.item}. Rode 'listar'.")
        return 1
    with banco_dados.conectar() as conexao:
        if a.acao == "listar":
            listar(conexao)
            return 0
        if a.acao == "mostrar":
            mostrar(conexao, a.item)
            return 0
        if a.acao == "aprovar":
            if not a.versao:
                print("Informe --versao com o código mostrado por 'mostrar'.")
                return 1
            resultado = faq.aprovar(conexao, a.item, a.versao, a.revisor, _checklist_interativo(),
                                    a.exige_profissional, a.nota)
        elif a.acao == "revisao-profissional":
            resultado = faq.registrar_revisao_profissional(conexao, a.item, a.versao, a.profissional, a.nota)
        else:
            resultado = faq.devolver(conexao, a.item, a.revisor, a.motivo)
    print(MENSAGENS.get(resultado, resultado))
    return 0 if resultado in ("publicada", "aguardando_profissional", "devolvida") else 1


def _gerar_um(itens, refazer=False) -> str:
    import os

    import pipeline_dados
    import rag

    pipeline_dados.inicializar()
    llm = rag.criar_chamar_llm_gemini(faq.gemini_api_key(),
                                      modelo=os.environ.get("GEMINI_MODEL") or banco_dados.segredo("GEMINI_MODEL"))
    with banco_dados.conectar() as conexao:
        return faq.gerar_faltantes(conexao, lambda q: rag.responder_assistente(q, pipeline_dados.buscar, llm, reformular=llm),
                                   itens, refazer)


if __name__ == "__main__":
    sys.exit(main())
