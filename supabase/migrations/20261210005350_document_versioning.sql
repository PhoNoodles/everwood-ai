SET local check_function_bodies = off;

CREATE TABLE "public"."document_versions" (
  "id"                uuid                     NOT NULL DEFAULT gen_random_uuid(),
  "document_id"       uuid                     NOT NULL,
  "version_number"    integer                  NOT NULL,
  "file_name"         text                     NOT NULL,
  "file_hash"         text                     NOT NULL,
  "storage_path"      text                     NOT NULL,
  "file_size_bytes"   bigint                   NOT NULL,
  "mime_type"         text                     NOT NULL,
  "processing_status" text                     NOT NULL DEFAULT 'pending'::text,
  "created_at"        timestamp with time zone NOT NULL DEFAULT now(),
  "updated_at"        timestamp with time zone NOT NULL DEFAULT now(),
  CONSTRAINT "document_versions_document_id_id_key" UNIQUE (document_id, id),
  CONSTRAINT "document_versions_document_id_version_number_key" UNIQUE (document_id, version_number),
  CONSTRAINT "document_versions_file_hash_check" CHECK ((file_hash ~ '^[a-f0-9]{64}$'::text)),
  CONSTRAINT "document_versions_file_name_check" CHECK ((length(TRIM(BOTH FROM file_name)) > 0)),
  CONSTRAINT "document_versions_file_size_bytes_check" CHECK ((file_size_bytes > 0)),
  CONSTRAINT "document_versions_mime_type_check" CHECK ((length(TRIM(BOTH FROM mime_type)) > 0)),
  CONSTRAINT "document_versions_pkey" PRIMARY KEY (id),
  CONSTRAINT "document_versions_processing_status_check" CHECK ((processing_status = ANY (ARRAY['pending'::text, 'processing'::text, 'ready'::text, 'failed'::text]))),
  CONSTRAINT "document_versions_storage_path_check" CHECK ((length(TRIM(BOTH FROM storage_path)) > 0)),
  CONSTRAINT "document_versions_storage_path_key" UNIQUE (storage_path),
  CONSTRAINT "document_versions_version_number_check" CHECK ((version_number > 0))
);

ALTER TABLE "public"."document_versions"
  ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE "public"."document_versions" FROM "anon", "authenticated";

CREATE TABLE "public"."documents" (
  "id"                uuid                     NOT NULL DEFAULT gen_random_uuid(),
  "knowledge_base_id" uuid                     NOT NULL,
  "name"              text                     NOT NULL,
  "is_published"      boolean                  NOT NULL DEFAULT false,
  "active_version_id" uuid,
  "created_at"        timestamp with time zone NOT NULL DEFAULT now(),
  "updated_at"        timestamp with time zone NOT NULL DEFAULT now(),
  CONSTRAINT "documents_name_check" CHECK ((length(TRIM(BOTH FROM name)) > 0)),
  CONSTRAINT "documents_pkey" PRIMARY KEY (id)
);

ALTER TABLE "public"."documents"
  ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE "public"."documents" FROM "anon", "authenticated";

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

ALTER TABLE "public"."documents"
  ADD CONSTRAINT "documents_active_version_fkey" FOREIGN KEY (id, active_version_id) REFERENCES public.document_versions(document_id, id) ON DELETE RESTRICT;

ALTER TABLE "public"."documents"
  ADD CONSTRAINT "documents_knowledge_base_id_fkey" FOREIGN KEY (knowledge_base_id) REFERENCES public.knowledge_bases(id) ON DELETE RESTRICT;

ALTER TABLE "public"."document_versions"
  ADD CONSTRAINT "document_versions_document_id_fkey" FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE RESTRICT;

CREATE INDEX documents_knowledge_base_id_idx ON public.documents USING btree (knowledge_base_id);

CREATE TRIGGER document_versions_set_updated_at
  BEFORE UPDATE ON public.document_versions
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER documents_set_updated_at
  BEFORE UPDATE ON public.documents
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

REVOKE ALL ON TABLE "public"."document_versions" FROM "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."document_versions" TO "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."document_versions" TO "service_role";

REVOKE ALL ON TABLE "public"."documents" FROM "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."documents" TO "postgres";

GRANT DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE ON TABLE "public"."documents" TO "service_role";

