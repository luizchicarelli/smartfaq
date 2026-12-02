# FAQ Inteligente — UBS e Postos de Saúde

Assistente de perguntas e respostas sobre atendimento em UBS e Postos de Saúde de
Marília/SP: vacinação, documentos, horários e endereços das unidades. Usa RAG
(Retrieval-Augmented Generation): busca o trecho em fontes oficiais e só então gera
a resposta.

**App no ar: https://smartfaqfpa.streamlit.app/**

Projeto acadêmico da disciplina **Fábrica de Projetos Ágeis** (4º Termo —
Bacharelado em Inteligência Artificial, UNIMAR), desenvolvido em 3 duplas:

| Dupla | Responsabilidade | Arquivos |
|---|---|---|
| Dupla 1 | Dados, ingestão e busca | `atualizar_dados.py`, `pipeline_dados.py`, `banco_dados.py`, `sql/` |
| Dupla 2 | Núcleo de IA / RAG (prompt, guardrails, geração de resposta) | `rag.py` |
| Dupla 3 | Interface (Streamlit), revisão do conteúdo e banco de perguntas de teste | `app.py`, `telas.py`, `diretorio.py`, `assets/`, `faq.py`, `revisar.py`, `sql/003_perguntas_avaliacao.sql` |

## Novidades da V2 (dezembro de 2026)

A V2 juntou o melhor do app anterior e das versões A e B do front-end, seguindo o
*Plano do Front-end V2* do grupo e o protótipo HTML (PR #2).

| Área | O que mudou |
|---|---|
| Navegação | Cinco destinos no topo: Perguntar, Calendário, Unidades, FAQ e Fontes. O estado de calendário e unidades fica na URL (Voltar do navegador e link em outra aba funcionam). |
| Consulta | O resultado fica na tela até "Limpar resultado", mesmo navegando. Cada situação do RAG tem título, texto e ação próprios (inclusive Gemini fora do ar). "Entendemos sua pergunta como…" quando o Gemini reescreve. "Ver ficha da unidade" quando a pergunta cita uma unidade. |
| FAQ | 12 perguntas (6 visíveis + "Ver todas"), filtros Todos, Vacinas, Unidades e horários, Documentos, e 2 atalhos com resposta pronta. Abrir uma resposta não chama o Gemini. |
| Calendário | 5 fases da vida e 19 marcos. Marco e pergunta do FAQ equivalente mostram a mesma resposta. "Encontrar unidade" leva ao diretório e volta ao marco. |
| Unidades | Busca sem acento (inclusive o "JOQUEY" do CNES), lista de 6 em 6 ou mapa com o mesmo filtro, ficha **Antes de ir** (endereço, rota, horário da unidade e da sala de vacinação, telefone, WhatsApp, fonte e data por campo) e link limpo para compartilhar. |
| Conteúdo editorial | Respostas do FAQ e do calendário são geradas como rascunho e só aparecem depois de aprovadas (`revisar.py`). Mudar uma fonte invalida só as respostas que a usaram. |
| Dados | Posição das unidades (CNES), divergência de horário (portal da Prefeitura) e WhatsApp das unidades (lista da Prefeitura). |
| Privacidade | O texto livre fica só na sessão de quem perguntou; o aviso diz que a pergunta pode ir ao Gemini. |
| Saiu | O modo protótipo (respostas do conjunto de avaliação) e a barra lateral técnica. |

## Infraestrutura

```
 FONTES OFICIAIS                        GITHUB ACTIONS
 Instrução Normativa (gov.br)           atualizar_dados.yml
 Páginas do Ministério da Saúde  ─────► roda atualizar_dados.py
 API de dados abertos do CNES           todo dia ou à mão
 Secretaria da Saúde de Marília         (fontes + rascunhos do FAQ)
 Portal e WhatsApp da Prefeitura               │
                                               │ só grava o que mudou
                                               ▼
 USUÁRIO                                SUPABASE (Postgres + pgvector)
    │                                   fontes, chunks, unidades, log_ingestao,
    ▼                                   perguntas_avaliacao, respostas_faq,
 STREAMLIT COMMUNITY CLOUD  ◄─────────► rascunhos_faq, revisoes_faq
 app.py + telas.py + rag.py                    ▲
 pipeline_dados.py, embeddings locais          │ aprova rascunhos
    │                                   EQUIPE: python revisar.py
    ▼
 GOOGLE GEMINI (gera o texto da resposta)
```

| Peça | Serviço | Função |
|---|---|---|
| Interface e RAG | Streamlit Community Cloud | Publica a partir da branch `main` do GitHub |
| Banco de dados | Supabase (Postgres + pgvector) | Guarda todos os dados; não há dado local |
| Atualização dos dados | GitHub Actions | Roda o job de ingestão todo dia |
| Geração de texto | Google Gemini | Escreve a resposta a partir dos trechos encontrados |
| Embeddings | fastembed, dentro do próprio app | Transforma texto em vetor, sem custo de API |

Todos os serviços estão no plano gratuito.

## Como uma pergunta é respondida

Há dois caminhos:

- **Conteúdo do catálogo** (FAQ, atalhos e calendário): a tela mostra a resposta já
  aprovada, guardada em `respostas_faq`. Não chama o Gemini. Sem resposta aprovada e
  vigente, aparece "Resposta em atualização". Uma pergunta digitada igual a uma do
  catálogo também recebe a resposta aprovada.
- **Pergunta livre** (qualquer outra coisa digitada): passa pelo RAG na hora, como no
  diagrama abaixo. Não depende de aprovação, mas depende do Gemini estar disponível.

```
Pergunta do usuário ("to gravida qual vacina tomo")
      │
      ▼
┌────────────────────────┐
│ interpretar()          │  gíria, abreviação e erro de digitação → termos da base
│ (pipeline_dados.py)    │  ("gravida" → gestante, "vasina" → vacina, "postinho" → posto)
└────────────────────────┘
      │
      ▼
┌────────────────────────┐
│ guardrail_pre          │─── sintoma, diagnóstico, medicamento... ──► bloqueada
│ (rag.py)               │
└────────────────────────┘
      │ dentro do escopo
      ▼
┌────────────────────────┐
│ buscar()               │  busca híbrida:
│ (pipeline_dados.py)    │   1) cita uma unidade pelo nome? → tabela unidades
│                        │      (+ horário, divergência e WhatsApp)
│                        │   2) cita idade ou grupo? → todas as vacinas que batem
│                        │   3) cita uma vacina? → busca semântica só na seção dela
│                        │   4) senão → busca semântica (pgvector)
└────────────────────────┘
      │
      ▼
┌────────────────────────┐
│ contexto suficiente?   │─── não ──► reserva: o Gemini reescreve a pergunta em português
└────────────────────────┘            formal, ela passa de novo pelo guardrail e pela busca.
      │ sim                           A tela mostra "Entendemos sua pergunta como…".
      │                               Se ainda não achar: "não encontrei" + UBS,
      │                               Secretaria e Disque Saúde 136
      │ sim
      ▼
┌────────────────────────┐
│ gerar_resposta()       │  o Gemini escreve usando só os trechos encontrados
│ (rag.py)               │
└────────────────────────┘
      │
      ▼
┌────────────────────────┐
│ guardrail_pos          │─── parece conselho clínico? ──► bloqueada
└────────────────────────┘
      │
      ▼
Resposta + fontes, com título, data de atualização e link
```

O sistema **não inventa informação**: sem evidência suficiente nas fontes, ele diz
que não encontrou. Também não dá diagnóstico, tratamento nem prescrição: pergunta
clínica é encaminhada para a UBS ou um profissional de saúde.

**Privacidade:** o texto das perguntas não é gravado no banco, nos logs nem na URL.
Uma pergunta livre repetida fica guardada só na sessão de quem perguntou; o que é
compartilhado entre todos é apenas o conteúdo aprovado do catálogo. O aviso abaixo
do campo diz que a pergunta pode ser enviada ao Gemini, do Google.

## Fontes de dados

O job `atualizar_dados.py` baixa as fontes oficiais e grava no banco.

| Dado | Fonte | Observação |
|---|---|---|
| Vacinação | [Instrução Normativa do Calendário Nacional de Vacinação](https://www.gov.br/saude/pt-br/vacinacao/publicacoes) | O job acha a edição mais recente na página oficial |
| O que levar para se vacinar | Páginas do Ministério da Saúde: [Vacina na APS](https://www.gov.br/saude/pt-br/composicao/saps/vacina-na-aps) e [FAQ](https://www.gov.br/saude/pt-br/vacinacao/faq/vacinas/o-que-e-preciso-ser) | |
| Unidades de saúde | [API de dados abertos do CNES](https://apidadosabertos.saude.gov.br/cnes/estabelecimentos) | Tipos 1 e 2, só quem atende pelo SUS: 58 unidades |
| Horários das unidades | Páginas da [Secretaria Municipal da Saúde de Marília](https://saude.marilia.sp.gov.br/-unidades-basicas-de-saude/) | Coleta leve, uma por execução; `robots.txt` sem restrição em 03/11/2026 (decisão a confirmar com o professor) |
| Divergência de horário | [Portal da Prefeitura: unidades de saúde](https://www.marilia.sp.gov.br/portal/secretarias-paginas/16/unidades-de-saude---marilia-e-regiao/) | Não substitui a Secretaria: só marca "horário a confirmar" quando as duas publicações divergem (ex.: UBS Nova Marília, 17h × 22h) |
| WhatsApp das unidades | [Lista da Prefeitura](https://www.marilia.sp.gov.br/whatsapp-unidades-de-saude/) | 51 de 58 unidades; casado com o CNES pelo telefone e pelo nome |
| Posição no mapa | Mesma API do CNES (latitude e longitude) | Aproximada, informada ao CNES; ponto fora do município vai para "Localização a conferir" |

## Atualização dos dados

O workflow `.github/workflows/atualizar_dados.yml` roda o job todo dia às 09:00 UTC
(06:00 em Brasília; o GitHub pode atrasar o início em algumas horas). Também dá para
disparar à mão em *Actions > Atualizar dados > Run workflow*. Em cada fonte, o job:

1. Baixa o conteúdo e calcula o hash SHA-256.
2. Se o hash for igual ao salvo, não mexe nos dados.
3. Se mudou, gera os novos trechos e embeddings e troca tudo numa única transação.
4. Registra o resultado em `log_ingestao`.
5. No fim, gera o **rascunho** de cada item do catálogo que não tem resposta aprovada
   e vigente (precisa de `GEMINI_API_KEY`). Rascunho não aparece na tela: espera a
   revisão. A posição das unidades é gravada a cada execução, fora do hash do CNES,
   para não invalidar respostas.

**Se uma fonte falhar**, os dados anteriores continuam valendo e o job termina em
vermelho. O mesmo vale para conteúdo suspeito, como PDF sem texto ou página que
mudou de layout. O acesso diário também evita a pausa do Supabase por inatividade.

**O gov.br recusa a conexão dos servidores do GitHub** (desde nov/2026, provavelmente
por bloquear acesso de fora do Brasil). Falha de conexão vira só aviso enquanto a
última coleta boa tiver menos de 30 dias (`DIAS_SEM_COLETA`); depois disso o job fica
vermelho. É o lembrete para rodar `python atualizar_dados.py` do computador, que
atualiza as 3 fontes do Ministério.

## Banco de dados

| Tabela | Conteúdo |
|---|---|
| `fontes` | Origem, URL, hash, datas e município de cada fonte |
| `chunks` | Trechos de texto + embedding `vector(384)`, com índice HNSW (cosseno) |
| `unidades` | Dados do CNES + horário, posição, divergência de horário e WhatsApp, com `codigo_cnes` como chave primária |
| `perguntas_avaliacao` | 60 perguntas de teste, usadas para avaliação |
| `log_ingestao` | Histórico de cada execução do job, por fonte |
| `rascunhos_faq` | Rascunho gerado pelo RAG para cada item do catálogo, com a versão de cada fonte usada; nunca é lido pela tela |
| `respostas_faq` | Só o conteúdo aprovado que pode aparecer ao público, com quem aprovou, quando e a versão das fontes |
| `revisoes_faq` | Histórico de aprovações, revisões profissionais e devoluções; só recebe linhas |

O esquema está em `sql/`. As tabelas têm RLS ativo e sem acesso para os papéis `anon` e
`authenticated`: só o app e o job acessam, por conexão direta ao Postgres.

`fontes` e `unidades` têm o campo `codigo_ibge`. Outra cidade é mais um código em
`MUNICIPIOS` e suas páginas em `PAGINAS_HORARIOS`, `PAGINAS_PORTAL` e
`PAGINAS_WHATSAPP` (`atualizar_dados.py`). Hoje só Marília (352900) é carregada.

## Segredos

Nenhum segredo vai para o git. O `.streamlit/secrets.toml` está no `.gitignore`.

| Onde roda | Onde configurar | Segredos |
|---|---|---|
| Na sua máquina | `.streamlit/secrets.toml` | `GEMINI_API_KEY`, `DATABASE_URL` |
| Streamlit Cloud | *Advanced settings > Secrets* | `GEMINI_API_KEY`, `DATABASE_URL` |
| GitHub Actions | *Settings > Secrets and variables > Actions* | `DATABASE_URL`; `GEMINI_API_KEY` (opcional, para gerar os rascunhos do FAQ e do calendário) |

## Estrutura do repositório

```
app.py                  entrada da interface: tema, navegação e rodapé
telas.py                páginas: Perguntar, Calendário, Unidades (com a ficha), FAQ e Fontes
diretorio.py            busca de unidades, ficha "Antes de ir" e texto compartilhado (sem Streamlit)
assets/                 estilo.css e a marca
pipeline_dados.py       extração, chunking, embeddings e busca
rag.py                  prompt, guardrails e geração de resposta
banco_dados.py          conexão com o Supabase
atualizar_dados.py      job de ingestão (hash, reindexação, log) e rascunhos do conteúdo editorial
faq.py                  catálogo (12 perguntas, 2 atalhos, 19 marcos) e rascunho -> revisão -> público
revisar.py              ferramenta da equipe para revisar e aprovar o conteúdo editorial
requirements.txt        dependências
PENDENCIAS.md           o que falta verificar e limitações conhecidas
.streamlit/config.toml  tema da V2; o secrets.toml fica fora do git
.github/workflows/      atualização diária dos dados
sql/                    esquema do banco, carga inicial e aplicar.py
testes/
  test_rag.py               guardrails e geração de resposta (sem rede)
  test_pipeline_dados.py    extração e lógica de busca (sem rede)
  test_casos_demo.py        casos da demonstração contra o banco real
  test_linguagem_natural.py perguntas informais: o contexto certo chega ao LLM?
  test_atualizar_dados.py   job de ingestão (transação desfeita no fim)
  test_faq.py               catálogo e revisão do conteúdo (registros fictícios, apagados no fim)
  test_frontend.py          busca, ficha, link compartilhado e estados da tela (sem rede)
  fixtures/                 PDF usado no teste de extração
  avaliar.py                script manual: avaliação com as 60 perguntas e as informais
  medir_desempenho.py       script manual: tempo de cada etapa
  calibrar_limiar.py        script manual: distâncias para calibrar o limiar
  testar_gemini.py          script manual: testa a chave e a inicialização
  inspecionar_pdf.py        script manual: texto bruto de um PDF
```

## Como rodar localmente

**Pré-requisitos:** Python 3.11 ou 3.12, internet, uma chave gratuita do Google
Gemini e um projeto no Supabase. O modelo de embeddings é baixado uma única vez e
fica em cache.

### 1. Clone o repositório

```bash
git clone https://github.com/luizchicarelli/smartfaq.git
cd smartfaq
```

### 2. Crie um ambiente virtual

```bash
python -m venv .venv

# Windows (PowerShell). Se der erro de "execução de scripts desabilitada",
# rode antes: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
# (ou pule a ativação e use .venv\Scripts\python no lugar de python)
.venv\Scripts\activate
# Mac/Linux:
source .venv/bin/activate
```

### 3. Instale as dependências

```bash
pip install -r requirements.txt
```

### 4. Configure os segredos

Copie `.streamlit/secrets.toml.example` para `.streamlit/secrets.toml` e preencha:

- `GEMINI_API_KEY`: chave gratuita em **https://aistudio.google.com/apikey**
- `DATABASE_URL`: no painel do Supabase, *Connect > Session pooler > URI*

Mantenha as aspas.

### 5. Prepare o banco (só uma vez, em um banco novo)

```bash
python sql/aplicar.py sql/001_esquema.sql
python sql/aplicar.py sql/002_unidades_e_municipio.sql
python sql/aplicar.py sql/003_perguntas_avaliacao.sql
python sql/aplicar.py sql/004_horario_das_unidades.sql
python sql/aplicar.py sql/005_respostas_faq.sql
python sql/aplicar.py sql/006_frontend_v2.sql
python atualizar_dados.py
```

Num banco que já tinha respostas prontas da versão anterior, rode uma vez
`python sql/006_migrar_respostas.py` depois do `006`: elas viram rascunhos pendentes
de revisão.

Rode `python atualizar_dados.py` de novo quando quiser: se nada mudou, ele não
regrava nada. Use `--forcar` para reindexar depois de mudar o chunking.

### 6. Rode o app

```bash
streamlit run app.py
```

Sem chave do Gemini ou sem banco, a consulta livre avisa que está indisponível e
aponta para o FAQ, o calendário e o diretório; nada é respondido com dados de teste.

## Como publicar

1. **App:** em [share.streamlit.io](https://share.streamlit.io), crie o app a partir
   do repositório. *Main file:* `app.py`; Python 3.12. Cole os segredos em *Advanced
   settings > Secrets*. Cada push na `main` republica o app.
2. **Atualização dos dados:** crie o segredo `DATABASE_URL` no repositório do GitHub
   (e `GEMINI_API_KEY`, para o job gerar rascunhos). O workflow já está pronto.
3. **Conteúdo:** depois de publicar, confira `python revisar.py listar`. Item que não
   estiver publicado aparece como "Resposta em atualização".

O Streamlit Cloud coloca o app para dormir depois de 12 h sem acesso, e a primeira
carga fica lenta. Às vezes um arquivo da página falha e aparece um erro ou a tela em
branco: recarregue com F5. A causa não foi confirmada.

## Como rodar os testes

```bash
python -m pytest testes/ -v
```

São 136 testes. `test_rag.py`, `test_pipeline_dados.py` e `test_frontend.py` não usam
rede. Os outros usam o Supabase (são pulados sem `DATABASE_URL`) e não deixam nada
gravado: `test_faq.py` usa itens e fontes fictícios `teste-<execução>-...`, fora do
catálogo, e apaga só os da própria execução.

## Avaliação

`python testes/avaliar.py` roda as perguntas com o LLM simulado (não gasta cota do
Gemini). Resultado em 24/11/2026:

| Conjunto | Resultado |
|---|---|
| 30 perguntas fora do escopo (sintoma, remédio, conduta médica, fora do tema) | **30/30 recusadas** |
| 30 perguntas dentro do escopo | **20/30 respondidas**; as outras 10 são de agendamento, horários genéricos e documentos para consulta/exame, que nenhuma fonte oficial de Marília publica: o assistente diz que não encontrou e indica a quem ligar |
| 27 perguntas informais ("meu bb tem 2 mes q vacina ele toma", "endereço postinho joquei") | **27/27 com o contexto certo**; antes do `interpretar()` eram 14 de 26 |

Todas as perguntas de vacinação dentro do escopo foram respondidas, e a de gestante
não traz mais varicela (contraindicada na gravidez), o que acontecia com "to gravida".

## A interface

Três destinos no topo, além do FAQ e das fontes: **Perguntar**, **Calendário** e
**Unidades**. O estado de calendário e unidades fica na URL, então o Voltar do
navegador e um link aberto em outra aba funcionam.

- **Perguntar:** campo com rótulo sempre visível (até 500 caracteres), aviso de que a
  pergunta pode ir ao Gemini e 2 atalhos com resposta pronta. O resultado fica na
  sessão até "Limpar resultado", mesmo navegando pelo app; mostra a pergunta, a
  resposta, as fontes com data, "Entendemos sua pergunta como…" quando o Gemini
  reescreveu e "Ver ficha da unidade" quando a pergunta cita uma unidade. Cada
  situação do RAG tem título e ação próprios (`ESTADOS` em `telas.py`).
- **Calendário:** 5 fases e 19 marcos. O marco e a pergunta equivalente do FAQ
  mostram a mesma resposta; "Encontrar unidade" leva ao diretório e volta ao marco.
- **Unidades:** busca sem acento por nome, bairro ou endereço; lista de 6 em 6 ou
  mapa, com o mesmo filtro. A ficha **Antes de ir** traz endereço e rota, horário da
  unidade e da sala de vacinação, telefone, WhatsApp e fonte e data de cada campo.
  O link compartilhado leva só à ficha (`/unidades?unidade=<CNES>`).

### Revisão do conteúdo editorial

As respostas do FAQ e do calendário saem do RAG como **rascunhos**
(`rascunhos_faq`) e só aparecem depois de aprovadas por alguém da equipe; as de
vacinação, também por um profissional de saúde. A tela lê apenas `respostas_faq`, e
uma resposta deixa de aparecer ("Resposta em atualização") quando alguma fonte que
ela usou muda. O job gera os rascunhos que faltam; quem revisa usa:

```bash
python revisar.py listar
python revisar.py mostrar bebe-2-meses          # mostra o CÓDIGO DA VERSÃO lida
python revisar.py aprovar bebe-2-meses --versao <código> --revisor "Nome Sobrenome"
python revisar.py revisao-profissional bebe-2-meses --versao <código> --profissional "Nome, CRM/COREN"
python revisar.py devolver bebe-2-meses --revisor "Nome" --motivo "..."
```

Só a versão lida pode ser aprovada: se o texto ou uma fonte mudou depois do
`mostrar`, nada é publicado. Cada aprovação fica em `revisoes_faq`.

**Aprovação em lote (protótipo).** Para a apresentação, sem um profissional de saúde
disponível, o grupo publicou todos os rascunhos de uma vez:

```bash
python revisar.py aprovar-lote --revisor "Nome Sobrenome" --motivo "..." --dispensar-profissional
```

Para gerar de novo um item já publicado (por exemplo, depois de corrigir a busca), use
`python revisar.py gerar <item> --refazer`: a resposta publicada só muda quando o novo
rascunho for aprovado. Trocar a pergunta de um item em `faq.py` também deixa a resposta
antiga "em atualização".

O lote publica só rascunhos em dia (fonte mudou = continua em atualização) e fica no
histórico como "Aprovação em lote, sem leitura item a item", com o motivo e a dispensa
da revisão profissional. Nos itens de vacinação publicados assim, a tela avisa:
"ainda sem revisão de um profissional de saúde. Confirme na UBS". Se depois do job
alguma resposta voltar para "em atualização" (uma fonte mudou), rode o lote de novo.

## Parâmetros atuais

| Parâmetro | Valor |
|---|---|
| Modelo de embeddings | `paraphrase-multilingual-MiniLM-L12-v2`, com vetores de 384 dimensões |
| Banco vetorial | Supabase com pgvector, índice HNSW e distância de cosseno |
| Divisão do texto | Por seção de vacina, com até 2000 caracteres por trecho e sem sobreposição |
| Identificação do trecho | O nome da vacina é repetido no início de cada trecho |
| Trechos na busca semântica (top-k) | 3; perguntas por idade ou grupo trazem todas as vacinas que batem |
| Limiar de distância | `0.41` |
| LLM | Google Gemini: `gemini-3.8-flash`, com 2 modelos reserva |
| Edição da fonte de vacinação | Instrução Normativa de 2026 |
| Formato das fontes na resposta | `Título (atualizado em dd/mm/aaaa) — link` |
| Catálogo editorial | 12 perguntas do FAQ, 2 atalhos e 19 marcos do calendário: 29 conteúdos (2 compartilhados) em `faq.py` |
| Validade de uma resposta aprovada | Enquanto todas as fontes que ela usou mantiverem a mesma data de atualização |
| Cache | Conteúdo aprovado: 2 min; fontes e unidades: 10 min; pergunta livre: só na sessão |
| Núcleo RAG | Montado na abertura; se falhar, nova tentativa só depois de 5 min |
| Limites do município no mapa | latitude −22,45 a −21,85; longitude −50,25 a −49,65 |

**Prompt final** (`PROMPT_SISTEMA` e `montar_prompt` em `rag.py`): traz 7 regras, seguidas
do contexto delimitado e da pergunta. Cada trecho vai como `[TRECHO n | fonte: nome]`. As
regras mandam:

1. Responder só com base no contexto.
2. Dizer que não encontrou quando faltar informação.
3. Apontar conflito entre fontes.
4. Nunca dar orientação clínica.
5. Manter as condições do público da vacina.
6. Trazer listas de vacinas completas.
7. Ser objetivo e não citar fontes, porque o sistema as acrescenta ao final.

**Versões principais** (ambiente local, Python 3.12.9, em 04/11/2026):

| Pacote | Versão |
|---|---|
| streamlit | 1.50.0 |
| pandas | 2.3.3 |
| psycopg / psycopg-binary | 3.3.7 |
| pypdf | 6.21.4 |
| fastembed | 0.9.1 |
| google-genai | 2.34.0 |
| pytest | 9.2.0 |

O `requirements.txt` fixa o Streamlit e o google-genai; nos outros pacotes define a versão
mínima, então uma instalação nova pode trazer versões mais recentes. O google-genai ficou
fixo em 02/12/2026: o Streamlit Cloud instalava a 3.x, que usa a API v1, e nela o apelido
`gemini-flash-lite-latest` (antigo modelo reserva) dava 404 e derrubava a consulta livre.

## Decisões técnicas

- **Gemini com modelos reserva:** `GEMINI_MODEL` (padrão `gemini-3.8-flash`) e
  `GEMINI_MODELS_RESERVA` (padrão `gemini-3.5-flash,gemini-3.5-flash-lite`). Em
  sobrecarga (503/504), cota (429) ou falha de rede, passa na hora para o próximo. O
  adaptador em `rag.py` é plugável: trocar de provedor é escrever outra função
  `chamar_llm(prompt) -> str` (há um exemplo em `criar_chamar_llm_openai`).
- **Limiar de contexto suficiente (`0.41`):** calibrado com
  `testes/calibrar_limiar.py` sobre a Instrução Normativa: o que a base cobre fica
  com distância ≤ 0.389 e o que não cobre, a partir de 0.436.
- **Instrução Normativa, e não os calendários em PDF:** os calendários publicados hoje
  no gov.br não têm camada de texto (0 caracteres extraídos). O job recusa PDF assim e
  mantém a versão anterior.
- **Busca por vacina, idade e grupo:** a IN é organizada por vacina, então o texto é
  dividido por seção de vacina. Pergunta por idade traz toda vacina com aquela idade
  na agenda. Pergunta por grupo (idoso, adulto, adolescente, gestante, criança) lê o
  público recomendado de cada vacina; a lista do idoso foi conferida com o calendário
  oficial de 2026. Gestante não usa faixa etária de propósito: há vacina para
  "população de X a Y anos" contraindicada na gravidez.
- **Embeddings com fastembed:** o mesmo modelo
  (`paraphrase-multilingual-MiniLM-L12-v2`) do sentence-transformers, com vetores
  idênticos e sem PyTorch. A memória caiu de cerca de 1,25 GB para cerca de 750 MB, e a
  instalação de 1,7 GB para 530 MB, o que cabe em hospedagem gratuita.
- **Só Supabase:** o Chroma local foi removido; o CSV e o texto de vacinação viraram
  dados no banco. Desenvolver e testar a busca real precisa de internet.
- **Acesso direto ao banco:** não há camada de abstração do repositório vetorial
  porque só há um banco. Isso fica para quando houver um segundo.
- **Banco de perguntas:** virou a tabela `perguntas_avaliacao`, usada para avaliação.
  Com o RAG ativo, ela não responde usuário.
- **Streamlit com versão fixa (`1.50.0`):** no app publicado, a 1.66 falhou nas 3 cargas
  de teste e a 1.50 carregou nas 3. A causa não foi confirmada; teste no app publicado
  antes de subir a versão.
- **Linguagem do dia a dia em 3 camadas:** (1) `interpretar()` troca gíria e
  abreviação pelos termos da base (`SINONIMOS`) e corrige erro de digitação perto do
  vocabulário do domínio (`VOCABULARIO`, com `difflib`); (2) as regras da busca são
  tolerantes (vacina no singular, nome da unidade palavra a palavra); (3) só quando
  nada achou evidência, o Gemini reescreve a pergunta (1 chamada a mais). O LLM
  continua recebendo a pergunta original. As duas primeiras camadas são grátis e
  testáveis; a terceira cobre o que ninguém previu.
- **Streamlit, e não FastAPI:** a versão B do colega (HTML + FastAPI) era a mais
  bonita, mas exigia outra hospedagem. A V2 ficou no Streamlit Cloud e trouxe o visual
  do protótipo por CSS (`assets/estilo.css`) e containers com `key`.
- **Rascunho e publicação separados:** o que o RAG gera vai para `rascunhos_faq`; a tela
  só lê `respostas_faq`. Assim, nenhuma versão antiga da interface consegue mostrar
  rascunho, e uma falha de geração nunca apaga uma resposta aprovada.
- **Aprovar só a versão lida:** o código de versão é um hash do texto, do status, da
  reformulação e da versão de cada fonte; a aprovação trava a linha, confere o código
  e grava a publicação e o histórico na mesma transação.
- **Uma geração por item:** `pg_try_advisory_xact_lock` preso à transação. Se o
  processo cair no meio, o Postgres solta o lock e nada parcial fica gravado.
- **Estado na URL:** `?fase=&marco=` no calendário e `?busca=&modo=&unidade=&origem=`
  nas unidades. O link compartilhado é só `/unidades?unidade=<CNES>`.
- **Idades que a busca reconhece:** "ao nascer" e "recém-nascido" contam como idade (a
  BCG está como "dose única ao nascer"), e a idade pode estar numa lista sem unidade
  em cada número ("aos 6, 7 e 9 meses", como a IN escreve a covid). "Dupla adulto" e
  "dT" contam como vacina citada, então a busca vai à seção dela.
- **Portal da Prefeitura só para divergência:** a Secretaria segue como fonte oficial
  do horário; o portal só marca "a confirmar" quando as duas publicações discordam.
- **Guardrails em duas camadas:** `guardrail_pre` (palavras-chave, antes do LLM) e
  `guardrail_pos` (padrões de risco clínico, depois). Nenhuma das duas sozinha é 100%
  confiável.

## Limitações conhecidas

- **Cota do Gemini:** em 04/11/2026, o plano gratuito liberava 20 pedidos por dia em
  cada modelo. Com a cota esgotada nos 3 modelos, a resposta passa a ser "tente
  novamente" até o dia seguinte.
- **Horários:** 4 de 58 unidades estão sem horário (a Secretaria não publica, a página
  tem erro ou o nome não casou); a resposta traz só o turno do CNES. A página não
  informa dias da semana nem feriados.
- **Agendamento em Marília e documentos para consulta:** não há fonte oficial
  publicada, então a resposta orienta ligar para a unidade ou para a Secretaria.
- **E-mails:** a maioria das unidades não tem e-mail no CNES, e os genéricos (repetidos
  em várias unidades) não são mostrados.
- **"Atualizado em"** é a data em que o job detectou a mudança na fonte.
- **Gemini sobrecarregado:** em 24/11/2026 os dois primeiros modelos respondiam
  503/504 e a resposta levava de 20 a 40 s até o modelo reserva responder.
- **Tema:** o app usa o tema claro fixo, com a cor verde. No Streamlit 1.50, definir uma
  cor desliga o modo escuro automático.
- **Agendamento do job:** o GitHub desliga o agendamento depois de 60 dias sem atividade
  no repositório, e avisa por e-mail. Basta reativar na aba *Actions*.
- **Conteúdo publicado em lote:** as respostas do FAQ e do calendário foram publicadas
  sem leitura item a item e sem profissional de saúde, para a apresentação. As que
  saíram incompletas na primeira geração (ao nascer, 6 e 9 meses, reforço da dT e
  gestante no pré-natal) foram refeitas depois da correção da busca, ainda em 02/12.
- **Posições no mapa:** vêm do CNES e são aproximadas; a USF Aeroporto está cadastrada
  fora do município. Nenhuma fonte publica o horário da sala de vacinação.
- **Limites do Streamlit:** o foco do teclado não vai sozinho para o resultado depois
  do envio; no celular, a navegação do topo vira o menu "»"; o AppTest falha com o
  filtro segmentado no 1.50, por isso a tela é testada no navegador.

O que falta verificar ou decidir está em [PENDENCIAS.md](PENDENCIAS.md).

## Equipe

Bacharelado em Inteligência Artificial — Universidade de Marília (UNIMAR)
Disciplina: Fábrica de Projetos Ágeis (4º Termo)

Duplas:
### Dados e base de conhecimento:
- Enzo Luiz Tsutsumi de Almeida José — RA 2027602
- Gabriel Marques Figueiredo — RA 2028683
### Núcleo de IA (RAG):
- Luiz Henrique Soares Chicareli de Andrade — RA 2035693
- Gabriel Almeida Ermenegildo — RA 2028344
### Interface, testes e documentação:
- Felipe Augusto Santos Dorta de Oliveira — RA 2052799
- Felipe Estevo Freitas — RA 1990153
