begin;
set local lock_timeout = '5s';
alter table public.claim reset (fillfactor);
create index if not exists claim_status_idx on public.claim using btree (status);
do $$
begin
  if (select reloptions from pg_class where oid = 'public.claim'::regclass) is not null
     or (select pg_get_indexdef('public.claim_status_idx'::regclass)) <> 'CREATE INDEX claim_status_idx ON public.claim USING btree (status)' then
    raise exception '0035 rollback FAILED: fillfactor still set or claim_status_idx not restored';
  end if;
  raise notice '0035 rolled back: fillfactor default, claim_status_idx restored';
end $$;
commit;
