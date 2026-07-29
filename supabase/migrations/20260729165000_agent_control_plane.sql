-- AEO Expert agent control plane
-- Hermes may research, draft and request a release. A human approval or a
-- live, time-boxed editorial override is required before a release is claimed.

create table if not exists public.agent_jobs (
  id uuid primary key default gen_random_uuid(),
  job_type text not null check (
    job_type in (
      'article_research',
      'article_draft',
      'customer_question',
      'quick_skim_interpretation',
      'visibility_report'
    )
  ),
  status text not null default 'queued' check (
    status in ('queued', 'claimed', 'running', 'awaiting_review', 'completed', 'failed', 'cancelled')
  ),
  priority smallint not null default 50 check (priority between 0 and 100),
  source text not null default 'studio' check (source in ('studio', 'public_api', 'scheduler', 'system')),
  input jsonb not null default '{}'::jsonb,
  output jsonb,
  error_message text,
  requested_by uuid references auth.users(id) on delete set null,
  target_post_id uuid references public.insights_posts(id) on delete set null,
  idempotency_key text unique,
  claimed_by text,
  lease_expires_at timestamptz,
  attempts integer not null default 0 check (attempts >= 0),
  max_attempts integer not null default 3 check (max_attempts between 1 and 10),
  retention_until timestamptz,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default timezone('utc', now()),
  updated_at timestamptz not null default timezone('utc', now()),
  check (octet_length(input::text) <= 100000)
);

create index if not exists agent_jobs_claim_idx
  on public.agent_jobs (status, priority desc, created_at)
  where status = 'queued';
create index if not exists agent_jobs_retention_idx
  on public.agent_jobs (retention_until)
  where retention_until is not null;
create index if not exists agent_jobs_target_post_idx
  on public.agent_jobs (target_post_id, created_at desc);

create table if not exists public.publish_requests (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.insights_posts(id) on delete cascade,
  status text not null default 'requested' check (
    status in ('requested', 'approved', 'rejected', 'claimed', 'rendered', 'published', 'failed', 'cancelled')
  ),
  requested_by_actor text not null default 'hermes' check (
    requested_by_actor in ('human', 'hermes', 'system')
  ),
  requested_by_user uuid references auth.users(id) on delete set null,
  request_reason text,
  approved_by uuid references auth.users(id) on delete set null,
  approved_at timestamptz,
  rejected_by uuid references auth.users(id) on delete set null,
  rejected_at timestamptz,
  override_used boolean not null default false,
  claimed_by text,
  lease_expires_at timestamptz,
  rendered_files jsonb not null default '[]'::jsonb,
  release_result jsonb,
  error_message text,
  idempotency_key text unique,
  created_at timestamptz not null default timezone('utc', now()),
  updated_at timestamptz not null default timezone('utc', now()),
  completed_at timestamptz
);

create unique index if not exists publish_requests_one_open_per_post_idx
  on public.publish_requests (post_id)
  where status in ('requested', 'approved', 'claimed');
create index if not exists publish_requests_status_idx
  on public.publish_requests (status, created_at);

create table if not exists public.visibility_snapshots (
  id uuid primary key default gen_random_uuid(),
  site_key text not null default 'aeoexpert',
  source text not null check (
    source in ('local_source', 'public_crawl', 'search_console', 'ga4', 'bing', 'manual')
  ),
  measurement_scope text not null,
  metrics jsonb not null default '{}'::jsonb,
  limits jsonb not null default '[]'::jsonb,
  is_public boolean not null default false,
  captured_at timestamptz not null default timezone('utc', now()),
  created_at timestamptz not null default timezone('utc', now()),
  check (octet_length(metrics::text) <= 250000)
);

create index if not exists visibility_snapshots_site_time_idx
  on public.visibility_snapshots (site_key, captured_at desc);

create or replace function public.set_control_plane_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = timezone('utc', now());
  return new;
end;
$$;

drop trigger if exists set_agent_jobs_updated_at on public.agent_jobs;
create trigger set_agent_jobs_updated_at
before update on public.agent_jobs
for each row execute function public.set_control_plane_updated_at();

drop trigger if exists set_publish_requests_updated_at on public.publish_requests;
create trigger set_publish_requests_updated_at
before update on public.publish_requests
for each row execute function public.set_control_plane_updated_at();

-- The normal operating mode allows Hermes to request publication, but every
-- request waits for an owner decision. Auto-publish is a temporary exception.
update public.agent_policies
set
  mode = 'review',
  enabled = true,
  expires_at = null,
  reason = 'Default: Hermes may request publication; the Studio owner must approve.',
  updated_at = timezone('utc', now())
where scope = 'editorial'
  and mode = 'draft'
  and enabled = false;

create or replace function public.editorial_auto_publish_active()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select coalesce((
    select enabled
      and mode = 'publish'
      and expires_at is not null
      and expires_at > timezone('utc', now())
    from public.agent_policies
    where scope = 'editorial'
  ), false);
$$;

create or replace function public.set_editorial_authority(
  p_mode text,
  p_duration_minutes integer default null,
  p_reason text default null
)
returns public.agent_policies
language plpgsql
security definer
set search_path = public
as $$
declare
  v_policy public.agent_policies;
  v_expires_at timestamptz;
begin
  if not public.is_studio_owner(auth.uid()) then
    raise exception 'Studio owner access is required.';
  end if;

  if p_mode not in ('disabled', 'draft', 'review', 'publish') then
    raise exception 'Unknown editorial authority mode.';
  end if;

  if p_mode = 'publish' then
    if p_duration_minutes is null or p_duration_minutes < 5 or p_duration_minutes > 1440 then
      raise exception 'Auto-publish must be armed for between 5 and 1440 minutes.';
    end if;
    v_expires_at := timezone('utc', now()) + make_interval(mins => p_duration_minutes);
  else
    v_expires_at := null;
  end if;

  update public.agent_policies
  set
    mode = p_mode,
    enabled = p_mode <> 'disabled',
    expires_at = v_expires_at,
    reason = nullif(trim(p_reason), ''),
    updated_by = auth.uid(),
    updated_at = timezone('utc', now())
  where scope = 'editorial'
  returning * into v_policy;

  insert into public.studio_audit_log (
    actor_user_id, actor_type, action, entity_type, payload
  ) values (
    auth.uid(),
    'human',
    case
      when p_mode = 'publish' then 'policy.editorial.autopublish_armed'
      when p_mode = 'disabled' then 'policy.editorial.emergency_stop'
      else 'policy.editorial.mode_changed'
    end,
    'agent_policy',
    jsonb_build_object(
      'mode', p_mode,
      'expires_at', v_expires_at,
      'reason', nullif(trim(p_reason), '')
    )
  );

  return v_policy;
end;
$$;

create or replace function public.create_agent_job(
  p_job_type text,
  p_input jsonb,
  p_target_post_id uuid default null,
  p_priority smallint default 50,
  p_idempotency_key text default null
)
returns public.agent_jobs
language plpgsql
security definer
set search_path = public
as $$
declare
  v_job public.agent_jobs;
  v_retention_until timestamptz;
begin
  if not public.is_studio_member(auth.uid()) then
    raise exception 'Studio membership is required.';
  end if;

  if p_job_type not in (
    'article_research',
    'article_draft',
    'customer_question',
    'quick_skim_interpretation',
    'visibility_report'
  ) then
    raise exception 'Unknown agent job type.';
  end if;

  if octet_length(coalesce(p_input, '{}'::jsonb)::text) > 100000 then
    raise exception 'Job input is too large.';
  end if;

  if p_job_type in ('customer_question', 'quick_skim_interpretation') then
    v_retention_until := timezone('utc', now()) + interval '48 hours';
  end if;

  insert into public.agent_jobs (
    job_type,
    input,
    requested_by,
    target_post_id,
    priority,
    idempotency_key,
    retention_until
  ) values (
    p_job_type,
    coalesce(p_input, '{}'::jsonb),
    auth.uid(),
    p_target_post_id,
    p_priority,
    nullif(trim(p_idempotency_key), ''),
    v_retention_until
  )
  on conflict (idempotency_key) do update
    set idempotency_key = excluded.idempotency_key
  returning * into v_job;

  insert into public.studio_audit_log (
    actor_user_id, actor_type, action, entity_type, entity_id, payload
  ) values (
    auth.uid(),
    'human',
    'agent_job.queued',
    'agent_job',
    v_job.id,
    jsonb_build_object('job_type', v_job.job_type, 'target_post_id', v_job.target_post_id)
  );

  return v_job;
end;
$$;

create or replace function public.request_post_publication(
  p_post_id uuid,
  p_reason text default null
)
returns public.publish_requests
language plpgsql
security definer
set search_path = public
as $$
declare
  v_request public.publish_requests;
begin
  if not public.is_studio_member(auth.uid()) then
    raise exception 'Studio membership is required.';
  end if;

  if not exists (
    select 1 from public.insights_posts
    where id = p_post_id and status in ('draft', 'review')
  ) then
    raise exception 'Only a draft or review article can request publication.';
  end if;

  update public.insights_posts
  set status = 'review'
  where id = p_post_id;

  insert into public.publish_requests (
    post_id,
    requested_by_actor,
    requested_by_user,
    request_reason
  ) values (
    p_post_id,
    'human',
    auth.uid(),
    nullif(trim(p_reason), '')
  )
  returning * into v_request;

  insert into public.studio_audit_log (
    actor_user_id, actor_type, action, entity_type, entity_id, payload
  ) values (
    auth.uid(),
    'human',
    'publish_request.created',
    'publish_request',
    v_request.id,
    jsonb_build_object('post_id', p_post_id)
  );

  return v_request;
end;
$$;

create or replace function public.decide_publish_request(
  p_request_id uuid,
  p_decision text,
  p_reason text default null
)
returns public.publish_requests
language plpgsql
security definer
set search_path = public
as $$
declare
  v_request public.publish_requests;
begin
  if not public.is_studio_owner(auth.uid()) then
    raise exception 'Studio owner access is required.';
  end if;

  if p_decision not in ('approved', 'rejected') then
    raise exception 'Decision must be approved or rejected.';
  end if;

  update public.publish_requests
  set
    status = p_decision,
    approved_by = case when p_decision = 'approved' then auth.uid() else null end,
    approved_at = case when p_decision = 'approved' then timezone('utc', now()) else null end,
    rejected_by = case when p_decision = 'rejected' then auth.uid() else null end,
    rejected_at = case when p_decision = 'rejected' then timezone('utc', now()) else null end,
    error_message = case when p_decision = 'rejected' then nullif(trim(p_reason), '') else null end
  where id = p_request_id
    and status = 'requested'
  returning * into v_request;

  if v_request.id is null then
    raise exception 'The publication request is no longer awaiting a decision.';
  end if;

  insert into public.studio_audit_log (
    actor_user_id, actor_type, action, entity_type, entity_id, payload
  ) values (
    auth.uid(),
    'human',
    'publish_request.' || p_decision,
    'publish_request',
    v_request.id,
    jsonb_build_object('post_id', v_request.post_id, 'reason', nullif(trim(p_reason), ''))
  );

  return v_request;
end;
$$;

create or replace function public.purge_expired_agent_jobs()
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_deleted integer;
begin
  delete from public.agent_jobs
  where retention_until is not null
    and retention_until <= timezone('utc', now());
  get diagnostics v_deleted = row_count;
  return v_deleted;
end;
$$;

revoke all on function public.purge_expired_agent_jobs() from public, anon, authenticated;
grant execute on function public.purge_expired_agent_jobs() to service_role;
grant execute on function public.editorial_auto_publish_active() to authenticated, service_role;
grant execute on function public.set_editorial_authority(text, integer, text) to authenticated;
grant execute on function public.create_agent_job(text, jsonb, uuid, smallint, text) to authenticated;
grant execute on function public.request_post_publication(uuid, text) to authenticated;
grant execute on function public.decide_publish_request(uuid, text, text) to authenticated;

alter table public.agent_jobs enable row level security;
alter table public.publish_requests enable row level security;
alter table public.visibility_snapshots enable row level security;

drop policy if exists "Studio members can read agent jobs" on public.agent_jobs;
create policy "Studio members can read agent jobs"
  on public.agent_jobs for select
  to authenticated
  using (public.is_studio_member(auth.uid()));

drop policy if exists "Studio owners can cancel agent jobs" on public.agent_jobs;
create policy "Studio owners can cancel agent jobs"
  on public.agent_jobs for update
  to authenticated
  using (public.is_studio_owner(auth.uid()))
  with check (
    public.is_studio_owner(auth.uid())
    and status in ('queued', 'cancelled')
  );

drop policy if exists "Studio members can read publish requests" on public.publish_requests;
create policy "Studio members can read publish requests"
  on public.publish_requests for select
  to authenticated
  using (public.is_studio_member(auth.uid()));

drop policy if exists "Studio owners can read visibility snapshots" on public.visibility_snapshots;
create policy "Studio owners can read visibility snapshots"
  on public.visibility_snapshots for select
  to authenticated
  using (public.is_studio_owner(auth.uid()));

drop policy if exists "Public can read public visibility snapshots" on public.visibility_snapshots;
create policy "Public can read public visibility snapshots"
  on public.visibility_snapshots for select
  to anon, authenticated
  using (is_public = true);

-- Remove the initial duplicate policy set created before Studio policy names
-- were standardised. The replacement policies from the baseline remain.
drop policy if exists "Admins can manage all insights" on public.insights_posts;
drop policy if exists "Admins can manage roles" on public.insights_roles;
drop policy if exists "Admins can view roles" on public.insights_roles;
drop policy if exists "Admins manage categories" on public.insights_categories;
drop policy if exists "Editors can create draft insights" on public.insights_posts;
drop policy if exists "Editors can update unpublished insights" on public.insights_posts;
drop policy if exists "Editors can view insights" on public.insights_posts;
drop policy if exists "Published categories are public" on public.insights_categories;
drop policy if exists "Published insights are public" on public.insights_posts;
