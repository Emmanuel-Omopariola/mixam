create extension if not exists pgcrypto;

create table if not exists public.projects (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    name text not null check (char_length(name) between 1 and 100),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.voice_samples (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid not null references public.projects(id) on delete cascade,
    storage_path text not null unique,
    transcript text not null check (char_length(transcript) between 1 and 2000),
    duration_seconds numeric not null check (duration_seconds between 2 and 30),
    created_at timestamptz not null default now()
);

create table if not exists public.generation_jobs (
    id text primary key,
    owner_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid not null references public.projects(id) on delete cascade,
    voice_sample_id uuid not null references public.voice_samples(id),
    status text not null check (
        status in ('queued', 'preparing', 'running', 'retrieving', 'completed', 'failed')
    ),
    phase text not null default 'Queued',
    script text not null check (char_length(script) between 1 and 400),
    language text not null default 'English',
    error_message text,
    warning text,
    metrics jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.generated_audio (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid not null references public.projects(id) on delete cascade,
    job_id text not null unique references public.generation_jobs(id) on delete cascade,
    storage_path text not null unique,
    format text not null check (format in ('wav', 'mp3')),
    mime_type text not null,
    duration_seconds numeric,
    sample_rate integer,
    file_size_bytes bigint not null check (file_size_bytes > 0),
    created_at timestamptz not null default now()
);

create index if not exists projects_owner_created_idx
    on public.projects(owner_id, created_at);
create index if not exists voice_samples_owner_created_idx
    on public.voice_samples(owner_id, created_at desc);
create index if not exists generation_jobs_owner_created_idx
    on public.generation_jobs(owner_id, created_at desc);

alter table public.projects enable row level security;
alter table public.voice_samples enable row level security;
alter table public.generation_jobs enable row level security;
alter table public.generated_audio enable row level security;

drop policy if exists "Users manage their own projects" on public.projects;
create policy "Users manage their own projects"
    on public.projects for all to authenticated
    using (owner_id = auth.uid())
    with check (owner_id = auth.uid());

drop policy if exists "Users manage their own voice samples" on public.voice_samples;
create policy "Users manage their own voice samples"
    on public.voice_samples for all to authenticated
    using (owner_id = auth.uid())
    with check (owner_id = auth.uid());

drop policy if exists "Users manage their own generation jobs" on public.generation_jobs;
create policy "Users manage their own generation jobs"
    on public.generation_jobs for all to authenticated
    using (owner_id = auth.uid())
    with check (owner_id = auth.uid());

drop policy if exists "Users manage their own generated audio" on public.generated_audio;
create policy "Users manage their own generated audio"
    on public.generated_audio for all to authenticated
    using (owner_id = auth.uid())
    with check (owner_id = auth.uid());

insert into storage.buckets (id, name, public)
values
    ('voice-references', 'voice-references', false),
    ('generated-audio', 'generated-audio', false)
on conflict (id) do update set public = false;

drop policy if exists "Users access their own voice references" on storage.objects;
create policy "Users access their own voice references"
    on storage.objects for all to authenticated
    using (
        bucket_id = 'voice-references'
        and (storage.foldername(name))[1] = auth.uid()::text
    )
    with check (
        bucket_id = 'voice-references'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

drop policy if exists "Users access their own generated audio" on storage.objects;
create policy "Users access their own generated audio"
    on storage.objects for all to authenticated
    using (
        bucket_id = 'generated-audio'
        and (storage.foldername(name))[1] = auth.uid()::text
    )
    with check (
        bucket_id = 'generated-audio'
        and (storage.foldername(name))[1] = auth.uid()::text
    );
