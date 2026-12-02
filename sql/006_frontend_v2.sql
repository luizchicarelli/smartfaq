-- Interface V2: dados das unidades para o mapa e a ficha "Antes de ir", e revisão
-- humana do conteúdo editorial (FAQ e calendário). Só acrescenta; idempotente.
-- Nada aqui muda o que o app publicado (ee95f4a) lê: ele não usa respostas_faq.

-- Posição informada ao CNES (aproximada), divergência de horário entre a página da
-- Secretaria e o portal da Prefeitura, e WhatsApp da lista da Prefeitura.
alter table public.unidades
  add column if not exists latitude           double precision,
  add column if not exists longitude          double precision,
  add column if not exists horario_divergente text not null default '',
  add column if not exists whatsapp           text not null default '';

-- Rascunho gerado pelo RAG para cada item do catálogo (faq.py). Nunca vai ao público:
-- a interface só lê respostas_faq. fontes_versao = {nome da fonte: atualizado_em}
-- das fontes usadas; a aprovação editorial do grupo fica aqui enquanto o item espera
-- a revisão profissional.
create table if not exists public.rascunhos_faq (
  item                       text primary key,
  pergunta                   text not null,
  resposta                   text not null,
  status                     text not null,
  pergunta_reformulada       text,
  fontes_versao              jsonb not null,
  gerado_em                  timestamptz not null default now(),
  aprovado_versao            text,
  aprovado_por               text,
  aprovado_em                timestamptz,
  exige_revisao_profissional boolean not null default false
);

-- respostas_faq passa a guardar só o que pode aparecer ao público.
alter table public.respostas_faq
  add column if not exists item                       text unique,
  add column if not exists status                     text not null default 'respondida',
  add column if not exists fontes_versao              jsonb,
  add column if not exists versao                     text,
  add column if not exists revisado_por               text,
  add column if not exists revisado_em                timestamptz,
  add column if not exists exige_revisao_profissional boolean not null default false,
  add column if not exists revisao_profissional_por   text,
  add column if not exists revisao_profissional_em    timestamptz;

-- Histórico de revisões: só recebe linhas novas.
create table if not exists public.revisoes_faq (
  id            bigint generated always as identity primary key,
  item          text not null,
  versao        text not null,
  acao          text not null check (acao in ('aprovada', 'revisao_profissional', 'devolvida')),
  pergunta      text not null,
  resposta      text,
  fontes_versao jsonb,
  revisor       text not null,
  checklist     jsonb,
  nota          text,
  em            timestamptz not null default now()
);
create index if not exists revisoes_faq_item on public.revisoes_faq (item);

alter table public.rascunhos_faq enable row level security;
alter table public.revisoes_faq  enable row level security;
revoke all on public.rascunhos_faq, public.revisoes_faq from anon, authenticated;
