-- AEO Expert Editorial Studio control plane
-- Safe default: Hermes can be connected later as a draft writer, but cannot
-- publish or touch site code unless a separate, time-boxed capability is armed.

create table if not exists public.insights_categories (
  id uuid primary key default gen_random_uuid(),
  slug text not null unique,
  name text not null,
  description text,
  sort_order integer not null default 0,
  created_at timestamptz not null default now()
);

create table if not exists public.insights_posts (
  id uuid primary key default gen_random_uuid(),
  slug text not null unique,
  title text not null,
  kicker text,
  excerpt text,
  body_markdown text not null default '',
  category_slug text references public.insights_categories(slug) on update cascade on delete set null,
  status text not null default 'draft' check (status in ('draft', 'review', 'published', 'archived')),
  published_at timestamptz,
  featured_image_path text,
  seo_title text,
  meta_description text,
  canonical_url text,
  author_name text not null default 'AEO Expert',
  created_by uuid references auth.users(id) on delete set null,
  reviewed_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (status <> 'published' or published_at is not null)
);

create table if not exists public.insights_roles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  role text not null check (role in ('admin', 'editor')),
  created_at timestamptz not null default now()
);

create index if not exists insights_posts_status_published_at_idx
  on public.insights_posts (status, published_at desc);
create index if not exists insights_posts_category_slug_idx
  on public.insights_posts (category_slug);

create or replace function public.set_insights_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists set_insights_posts_updated_at on public.insights_posts;
create trigger set_insights_posts_updated_at
before update on public.insights_posts
for each row execute function public.set_insights_updated_at();

insert into public.insights_categories (slug, name, description, sort_order)
values
  ('aeo-foundations', 'AEO foundations', 'Answer structure, extractability and buyer questions.', 10),
  ('geo-citation', 'GEO citation research', 'Evidence, authority, entities and attribution.', 20),
  ('schema-technical-seo', 'Schema & technical SEO', 'Crawlability, structured data and agent-ready HTML.', 30),
  ('measurement', 'Measurement & case evidence', 'Benchmarks, visibility signals and commercial outcomes.', 40)
on conflict (slug) do update set
  name = excluded.name,
  description = excluded.description,
  sort_order = excluded.sort_order;

alter table public.insights_posts
  add column if not exists evidence_refs jsonb not null default '[]'::jsonb;

create table if not exists public.agent_policies (
  scope text primary key check (scope in ('editorial', 'site')),
  mode text not null default 'draft' check (mode in ('disabled', 'draft', 'review', 'publish', 'autonomous')),
  enabled boolean not null default false,
  expires_at timestamptz,
  reason text,
  updated_by uuid references auth.users(id) on delete set null,
  updated_at timestamptz not null default timezone('utc', now())
);

create table if not exists public.studio_audit_log (
  id uuid primary key default gen_random_uuid(),
  actor_user_id uuid references auth.users(id) on delete set null,
  actor_type text not null default 'human' check (actor_type in ('human', 'hermes', 'system')),
  action text not null,
  entity_type text,
  entity_id uuid,
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default timezone('utc', now())
);

create index if not exists studio_audit_log_created_at_idx
  on public.studio_audit_log (created_at desc);

insert into public.agent_policies (scope, mode, enabled, reason)
values
  ('editorial', 'draft', false, 'Safe default: Hermes may be connected as a draft writer only.'),
  ('site', 'disabled', false, 'Safe default: Hermes has no site-code or deployment authority.')
on conflict (scope) do nothing;

create or replace function public.is_studio_member(p_user_id uuid default auth.uid())
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.insights_roles
    where user_id = p_user_id
      and role in ('admin', 'editor')
  );
$$;

create or replace function public.is_studio_owner(p_user_id uuid default auth.uid())
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.insights_roles
    where user_id = p_user_id
      and role = 'admin'
  );
$$;

create or replace function public.claim_first_studio_owner()
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.uid() is null then
    raise exception 'Authentication is required.';
  end if;

  if exists (select 1 from public.insights_roles) then
    raise exception 'The first studio owner has already been claimed.';
  end if;

  insert into public.insights_roles (user_id, role)
  values (auth.uid(), 'admin');
end;
$$;

grant execute on function public.is_studio_member(uuid) to anon, authenticated;
grant execute on function public.is_studio_owner(uuid) to anon, authenticated;
grant execute on function public.claim_first_studio_owner() to authenticated;

alter table public.insights_categories enable row level security;
alter table public.insights_posts enable row level security;
alter table public.insights_roles enable row level security;
alter table public.agent_policies enable row level security;
alter table public.studio_audit_log enable row level security;

drop policy if exists "Public can read insight categories" on public.insights_categories;
create policy "Public can read insight categories"
  on public.insights_categories for select
  to anon, authenticated
  using (true);

drop policy if exists "Public can read published insights" on public.insights_posts;
create policy "Public can read published insights"
  on public.insights_posts for select
  to anon, authenticated
  using (
    status = 'published'
    and (published_at is null or published_at <= timezone('utc', now()))
  );

drop policy if exists "Studio members can read all insights" on public.insights_posts;
create policy "Studio members can read all insights"
  on public.insights_posts for select
  to authenticated
  using (public.is_studio_member(auth.uid()));

drop policy if exists "Studio members can create drafts" on public.insights_posts;
create policy "Studio members can create drafts"
  on public.insights_posts for insert
  to authenticated
  with check (
    public.is_studio_member(auth.uid())
    and (
      public.is_studio_owner(auth.uid())
      or status in ('draft', 'review')
    )
  );

drop policy if exists "Studio members can edit non-published insights" on public.insights_posts;
create policy "Studio members can edit non-published insights"
  on public.insights_posts for update
  to authenticated
  using (public.is_studio_member(auth.uid()))
  with check (
    public.is_studio_owner(auth.uid())
    or status in ('draft', 'review')
  );

drop policy if exists "Studio owners can delete insights" on public.insights_posts;
create policy "Studio owners can delete insights"
  on public.insights_posts for delete
  to authenticated
  using (public.is_studio_owner(auth.uid()));

drop policy if exists "Studio members can read roles" on public.insights_roles;
create policy "Studio members can read roles"
  on public.insights_roles for select
  to authenticated
  using (public.is_studio_member(auth.uid()));

drop policy if exists "Studio owners can manage roles" on public.insights_roles;
create policy "Studio owners can manage roles"
  on public.insights_roles for all
  to authenticated
  using (public.is_studio_owner(auth.uid()))
  with check (public.is_studio_owner(auth.uid()));

drop policy if exists "Studio owners can read agent policies" on public.agent_policies;
create policy "Studio owners can read agent policies"
  on public.agent_policies for select
  to authenticated
  using (public.is_studio_owner(auth.uid()));

drop policy if exists "Studio owners can change agent policies" on public.agent_policies;
create policy "Studio owners can change agent policies"
  on public.agent_policies for update
  to authenticated
  using (public.is_studio_owner(auth.uid()))
  with check (public.is_studio_owner(auth.uid()));

drop policy if exists "Studio owners can read audit history" on public.studio_audit_log;
create policy "Studio owners can read audit history"
  on public.studio_audit_log for select
  to authenticated
  using (public.is_studio_owner(auth.uid()));

drop policy if exists "Studio members can append audit history" on public.studio_audit_log;
create policy "Studio members can append audit history"
  on public.studio_audit_log for insert
  to authenticated
  with check (public.is_studio_member(auth.uid()) and actor_user_id = auth.uid());
