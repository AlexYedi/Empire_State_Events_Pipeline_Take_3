begin;
set local lock_timeout = '5s';
alter role postgres reset idle_in_transaction_session_timeout;
do $$
begin
  if exists (select 1 from pg_db_role_setting s, unnest(s.setconfig) e
              where s.setrole = 'postgres'::regrole and e like 'idle\_in\_transaction\_session\_timeout=%') then
    raise exception '0034 rollback FAILED: postgres still carries idle_in_transaction_session_timeout';
  end if;
  raise notice '0034 rolled back: postgres idle_in_transaction_session_timeout removed (new sessions get 0)';
end $$;
commit;
