# Pendências do SmartFAQ

Última atualização: 02/12/2026. Marque `[x]` quando resolver.

## Para o grupo verificar

- [ ] **Revisar e aprovar o conteúdo do FAQ e do calendário (V2).**
  Os 29 conteúdos (12 perguntas e 19 marcos, 2 compartilhados) estão como rascunhos
  pendentes desde 02/12/2026. Enquanto ninguém aprovar, a nova interface mostra
  "Resposta em atualização" em todos. **O que fazer:** `python revisar.py listar`,
  depois `mostrar` e `aprovar` cada item com o nome de quem revisou (ver README).
  Os de vacinação também precisam de `revisao-profissional` antes de aparecer.

- [ ] **Publicar a V2 decide quando o FAQ público passa a mostrar só conteúdo aprovado.**
  O app no ar (`main`) ainda gera as respostas do FAQ na hora pelo Gemini, sem
  revisão. Isso só muda quando o branch `frontend-v2` for publicado.

- [ ] **Agendamento em Marília: não há fonte oficial publicada.**
  Não encontramos na Secretaria Municipal da Saúde como agendar consulta, nem
  quais documentos levar para consulta ou exame. Hoje o assistente diz que não
  encontrou e orienta ligar para a unidade ou para a Secretaria, (14) 3402-6500.
  **O que fazer:** pedir essa informação à Secretaria. Se ela enviar um documento
  ou indicar uma página, isso entra como fonte oficial.

- [ ] **Coleta no site da Prefeitura: confirmar com o professor.**
  Os horários das unidades vêm de duas páginas de `saude.marilia.sp.gov.br`, porque
  o CNES só informa o turno. O `robots.txt` não restringia a coleta em 03/11/2026,
  fazemos uma coleta por execução do job e citamos a fonte nas respostas.
  Desde a V2 também lemos o portal da Prefeitura (só para avisar quando o horário
  diverge) e a lista de WhatsApp das unidades.
  **O que fazer:** confirmar com o professor se esse uso é aceito. Se não for,
  basta tirar `PAGINAS_HORARIOS`, `PAGINAS_PORTAL` ou `PAGINAS_WHATSAPP` de
  `atualizar_dados.py`: o dado deixa de ser coletado e a ficha mostra que falta.

- [ ] **Validar as listas de vacinas com um profissional de saúde.**
  Conferimos as listas por grupo com os calendários oficiais de 2026, mas uma
  conferência automática não substitui a revisão de quem é da área. Na V2 isso virou
  regra: item de vacinação só aparece com `revisar.py revisao-profissional`.

- [ ] **Conferir posições do mapa e horários divergentes.**
  As posições vêm do CNES e são aproximadas; a USF Aeroporto está cadastrada fora
  do município e aparece em "Localização a conferir". A UBS Nova Marília tem 17h no
  site da Secretaria e 22h no portal: a ficha mostra "horário a confirmar". **O que
  fazer:** confirmar com a Secretaria e, se possível, pedir a correção na fonte.
  Nenhuma fonte publica o horário das salas de vacinação.

- [ ] **Cota do Gemini antes da apresentação.**
  Em 04/11/2026, o plano gratuito liberava só 20 perguntas por dia em cada modelo. O app
  tenta 3 modelos e guarda as respostas já dadas, mas uma turma testando ao mesmo tempo
  pode esgotar a cota, e a resposta passa a ser "tente novamente". A cota volta no dia
  seguinte.
  **O que fazer:** decidir se vale ativar o faturamento no Google AI Studio e conferir
  os preços lá. Evitar testes do app nas horas anteriores à apresentação.

- [ ] **Abrir o app antes da apresentação.**
  O Streamlit Cloud coloca o app para dormir depois de 12 h sem acesso, e a primeira
  carga é lenta. Às vezes um arquivo da página falha e aparece um erro vermelho ou a
  tela fica em branco: nesse caso, recarregue a página (F5). A causa não foi confirmada
  (a plataforma estava sem incidentes). Tenham prints ou um vídeo como plano B.

## Limitações conhecidas

- [ ] **O gov.br bloqueia o GitHub Actions:** as 3 fontes do Ministério (Instrução
  Normativa e as duas páginas sobre vacinação) só atualizam quando o job roda do
  computador. No GitHub, a falha vira aviso amarelo por até 30 dias sem coleta boa;
  depois o job fica vermelho. **O que fazer:** uma vez por mês, rodar
  `python atualizar_dados.py` na raiz do projeto, com o `secrets.toml` configurado.

- [ ] **Gemini lento quando sobrecarregado:** em 24/11/2026 os dois primeiros modelos
  respondiam 503/504 e a resposta levava de 20 a 40 s. Na apresentação, abrir o app e
  fazer uma pergunta antes, para conferir o tempo.

- [ ] **Agendamento do GitHub Actions:** o GitHub desliga o agendamento depois de 60 dias
  sem atividade no repositório, e avisa por e-mail. Basta reativar na aba *Actions*.

- [ ] **Horários faltando em 4 de 58 unidades:** USF Avencas Amadeu Amaral, USF Jardim
  Cavalari, USF São Bento e USF Vida Nova Maracá. A página da Secretaria não traz um
  horário utilizável para algumas delas, ou o nome não casou com o do CNES. O assistente
  informa só o turno.

- [ ] **Dias de funcionamento:** a página da Secretaria não informa dias da semana nem
  feriados. Perguntas como "funciona aos domingos?" não têm resposta certa.
