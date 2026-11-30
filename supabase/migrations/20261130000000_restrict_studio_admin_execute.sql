-- Restrict the Studio role-check RPC to signed-in users.
-- The live Melodyfire project had an explicit anon EXECUTE grant on
-- public.is_studio_admin() on 2026-11-30. The Studio client calls this
-- function after authentication, so authenticated EXECUTE is required.
-- Idempotent; this privilege change was also applied and read back live
-- on 2026-11-30 during the inquiry-backend repair.
revoke execute on function public.is_studio_admin() from public, anon;
grant execute on function public.is_studio_admin() to authenticated;
