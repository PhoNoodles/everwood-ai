SET local check_function_bodies = off;

CREATE TABLE "public"."knowledge_bases" (
  "id"          uuid                     NOT NULL DEFAULT gen_random_uuid(),
  "tenant_id"   uuid                     NOT NULL,
  "name"        text                     NOT NULL,
  "description" text,
  "audience"    text                     NOT NULL DEFAULT 'internal'::text,
  "is_active"   boolean                  NOT NULL DEFAULT true,
  "created_at"  timestamp with time zone NOT NULL DEFAULT now(),
  "updated_at"  timestamp with time zone NOT NULL DEFAULT now(),
  CONSTRAINT "knowledge_bases_audience_check" CHECK ((audience = ANY (ARRAY['customer'::text, 'internal'::text]))),
  CONSTRAINT "knowledge_bases_name_check" CHECK ((length(TRIM(BOTH FROM name)) > 0)),
  CONSTRAINT "knowledge_bases_pkey" PRIMARY KEY (id),
  CONSTRAINT "knowledge_bases_tenant_id_name_key" UNIQUE (tenant_id, name)
);

ALTER TABLE "public"."knowledge_bases"
  ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE "public"."knowledge_bases" FROM "anon", "authenticated";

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

ALTER TABLE "public"."knowledge_bases"
  ADD CONSTRAINT "knowledge_bases_tenant_id_fkey" FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE RESTRICT;

CREATE TRIGGER knowledge_bases_set_updated_at
  BEFORE UPDATE ON public.knowledge_bases
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

REVOKE ALL ON TABLE "public"."knowledge_bases" FROM "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."knowledge_bases" TO "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."knowledge_bases" TO "service_role";

