-- Private storage for the online portfolio. Paste into the SQL editor of a new
-- Supabase project and run once; running it again is harmless.
--
-- The site is static and its key is public, so everything here assumes the
-- caller is a stranger until Supabase Auth says otherwise.

create table if not exists public.portfolios (
    user_id     uuid primary key default auth.uid()
                references auth.users(id) on delete cascade,
    full_data   jsonb not null check (octet_length(full_data::text) < 3000000),
    -- What a guest may see. Prepared by the owner's computer without costs,
    -- dates or notes, so there is nothing to filter out at reading time.
    shared_data jsonb not null check (octet_length(shared_data::text) < 3000000),
    updated_at  timestamptz not null default now()
);

-- Sharing is on while a row exists. Deleting it kills the link at once.
create table if not exists public.portfolio_shares (
    user_id    uuid primary key default auth.uid()
               references auth.users(id) on delete cascade,
    token      text not null unique check (token ~ '^[A-Za-z0-9_-]{43}$'),
    created_at timestamptz not null default now()
);

alter table public.portfolios enable row level security;
alter table public.portfolio_shares enable row level security;

drop policy if exists "owner only" on public.portfolios;
create policy "owner only" on public.portfolios for all to authenticated
    using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
drop policy if exists "owner only" on public.portfolio_shares;
create policy "owner only" on public.portfolio_shares for all to authenticated
    using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

revoke all on public.portfolios, public.portfolio_shares from public, anon, authenticated;
grant select, insert, update, delete
    on public.portfolios, public.portfolio_shares to authenticated;

-- The only thing a guest can call. It answers to the exact token or not at
-- all, and never says whose portfolio it is.
create or replace function public.shared_portfolio(share_token text)
returns jsonb
language sql stable security definer set search_path = ''
as $$
    select p.shared_data
    from public.portfolio_shares s
    join public.portfolios p on p.user_id = s.user_id
    where s.token = share_token;
$$;
revoke all on function public.shared_portfolio(text) from public;
grant execute on function public.shared_portfolio(text) to anon, authenticated;
