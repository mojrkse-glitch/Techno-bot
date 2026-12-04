-- Techno Pay CV 3.0: جلسات الطلبات والمسودات. إضافي ومتوافق مع الجدول السابق techno_cv_jobs (لا يلمسه).
-- يُطبَّق في Supabase SQL Editor أو بـ: supabase db push
create table if not exists public.techno_cv_sessions (
  order_id bigint primary key,
  user_id bigint not null,
  state text not null default 'open' check (state in ('open', 'closed')),
  templates text[],
  language text,
  updated_at timestamptz not null default now()
);

create table if not exists public.techno_cv_drafts (
  order_id bigint primary key references public.techno_cv_sessions (order_id),
  user_id bigint not null,
  template_id text,
  template_version integer,
  language text check (language in ('ar', 'en')),
  answers jsonb not null default '{}'::jsonb,
  meta jsonb not null default '{}'::jsonb,
  revision integer not null default 0,
  status text not null default 'draft' check (status in ('draft', 'submitted')),
  final jsonb,
  submitted_at timestamptz,
  ingested_at timestamptz,
  ingest_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists techno_cv_drafts_pending
  on public.techno_cv_drafts (submitted_at) where status = 'submitted' and ingested_at is null;

alter table public.techno_cv_sessions enable row level security;
alter table public.techno_cv_drafts enable row level security;
revoke all on public.techno_cv_sessions, public.techno_cv_drafts from anon, authenticated;
grant select, insert, update on public.techno_cv_sessions, public.techno_cv_drafts to service_role;
