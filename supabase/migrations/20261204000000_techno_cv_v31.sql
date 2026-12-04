-- 3.1: independent, transactional AI quota. Run after 3.0 migration.
create table if not exists public.techno_cv_ai_calls (
  id bigint generated always as identity primary key,
  order_id bigint not null, user_id bigint not null, created_at timestamptz not null default now()
);
create index if not exists techno_cv_ai_calls_time on public.techno_cv_ai_calls(created_at);
alter table public.techno_cv_ai_calls enable row level security;
revoke all on public.techno_cv_ai_calls from anon, authenticated;
create or replace function public.techno_cv_reserve_ai(p_order bigint,p_user bigint,p_user_hour integer,p_user_day integer,p_global_day integer)
returns boolean language plpgsql security definer set search_path = pg_catalog, public as $$
declare t timestamptz := clock_timestamp();
begin
  perform pg_advisory_xact_lock(31004001);
  if not exists(select 1 from public.techno_cv_sessions s where s.order_id=p_order and s.user_id=p_user and s.state='open') then return false; end if;
  if exists(select 1 from public.techno_cv_drafts d where d.order_id=p_order and d.status='submitted') then return false; end if;
  delete from public.techno_cv_ai_calls where created_at < t - interval '24 hours';
  if (select count(*) from public.techno_cv_ai_calls where order_id=p_order and created_at >= t - interval '1 hour') >= 10
  or (select count(*) from public.techno_cv_ai_calls where order_id=p_order) >= 40
  or (select count(*) from public.techno_cv_ai_calls where user_id=p_user and created_at >= t - interval '1 hour') >= greatest(1,least(p_user_hour,100))
  or (select count(*) from public.techno_cv_ai_calls where user_id=p_user) >= greatest(1,least(p_user_day,500))
  or (select count(*) from public.techno_cv_ai_calls) >= greatest(1,least(p_global_day,100000)) then return false; end if;
  insert into public.techno_cv_ai_calls(order_id,user_id,created_at) values(p_order,p_user,t);
  return true;
end $$;
revoke all on function public.techno_cv_reserve_ai(bigint,bigint,integer,integer,integer) from public,anon,authenticated;
grant execute on function public.techno_cv_reserve_ai(bigint,bigint,integer,integer,integer) to service_role;
