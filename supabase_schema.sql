-- À coller dans Supabase > SQL Editor > New query, puis "Run".

create table if not exists mark_memory (
  id int primary key,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- ligne unique qui contiendra toute la mémoire
insert into mark_memory (id, data)
values (1, '{"identity":{},"preferences":{},"projects":{},"relationships":{},"wishes":{},"notes":{}}'::jsonb)
on conflict (id) do nothing;

-- trigger pour mettre à jour updated_at automatiquement
create or replace function set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

drop trigger if exists mark_memory_updated_at on mark_memory;
create trigger mark_memory_updated_at
before update on mark_memory
for each row execute procedure set_updated_at();

-- Row Level Security : on bloque l'accès public direct, seul le backend
-- (avec la clé service_role, qui contourne RLS) peut lire/écrire.
alter table mark_memory enable row level security;
