-- Respostas prontas das perguntas frequentes (lista FAQ em faq.py, escolhida
-- pelo grupo: nada digitado pelas pessoas entra aqui). O app mostra a resposta
-- sem chamar o Gemini. Uma resposta só vale enquanto versao_fontes for igual
-- à última atualização das fontes: se uma fonte mudar, ela é gerada de novo.
-- Idempotente.
create table if not exists public.respostas_faq (
  pergunta             text primary key,
  resposta             text not null,
  dentro_escopo        boolean,
  pergunta_reformulada text,
  versao_fontes        timestamptz,              -- max(fontes.atualizado_em) na geração
  gerado_em            timestamptz not null default now()
);

alter table public.respostas_faq enable row level security;
revoke all on public.respostas_faq from anon, authenticated;
