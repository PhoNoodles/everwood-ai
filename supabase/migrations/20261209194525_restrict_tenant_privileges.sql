SET local check_function_bodies = off;

REVOKE ALL ON FUNCTION "public"."set_updated_at"() FROM "anon";

REVOKE ALL ON FUNCTION "public"."set_updated_at"() FROM "authenticated";

REVOKE ALL ON TABLE "public"."tenant_memberships" FROM "anon";

REVOKE ALL ON TABLE "public"."tenants" FROM "anon";

CREATE OR REPLACE FUNCTION public.set_updated_at()
  RETURNS TRIGGER
  LANGUAGE plpgsql
  SET search_path TO ''
  AS $function$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$function$;

REVOKE ALL ON FUNCTION "public"."set_updated_at"() FROM PUBLIC;

REVOKE ALL ON TABLE "public"."tenant_memberships" FROM "authenticated";

GRANT SELECT ON TABLE "public"."tenant_memberships" TO "authenticated";

REVOKE ALL ON TABLE "public"."tenants" FROM "authenticated";

GRANT SELECT ON TABLE "public"."tenants" TO "authenticated";

