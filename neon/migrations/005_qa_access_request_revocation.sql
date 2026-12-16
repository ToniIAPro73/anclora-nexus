BEGIN;

ALTER TABLE public.access_requests
  DROP CONSTRAINT IF EXISTS access_requests_status_check;
ALTER TABLE public.access_requests
  ADD CONSTRAINT access_requests_status_check
  CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'revoked'));

CREATE OR REPLACE FUNCTION public.nexus_revoke_qa_access_request(
  p_org_id uuid,
  p_request_id uuid,
  p_reviewer_id text,
  p_reason text,
  p_revoked_at timestamptz,
  p_audit_event jsonb
)
RETURNS SETOF public.access_requests
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
  WITH updated AS (
    UPDATE public.access_requests AS request
       SET status = 'revoked',
           reviewed_at = p_revoked_at,
           reviewed_by = p_reviewer_id,
           admin_notes = p_reason,
           provisioning_status = 'not_applicable',
           provisioning_error = NULL,
           updated_at = p_revoked_at
     WHERE request.id = p_request_id
       AND request.org_id = p_org_id
       AND request.status = 'approved'
       AND ((request.product = 'guesthub' AND request.metadata ->> 'qa_scope' = 'guesthub')
         OR (request.product = 'data_lab' AND request.metadata ->> 'qa_scope' = 'data-lab'))
       AND COALESCE(pg_catalog.btrim(p_reviewer_id), '') <> ''
       AND COALESCE(pg_catalog.btrim(p_reason), '') <> ''
       AND p_revoked_at IS NOT NULL
       AND p_audit_event ->> 'action' = 'access_request.revoked'
       AND p_audit_event ->> 'actor_id' = p_reviewer_id
       AND p_audit_event ->> 'org_id' = p_org_id::text
       AND p_audit_event ->> 'resource_id' = p_request_id::text
       AND p_audit_event ->> 'resource_type' = 'access_request'
       AND p_audit_event ->> 'actor_type' = 'user'
       AND COALESCE(p_audit_event ->> 'signature', '') <> ''
    RETURNING request.*
  ), audit AS (
    INSERT INTO public.audit_log (
      org_id, actor_type, actor_id, action, resource_type, resource_id,
      details, signature, timestamp
    )
    SELECT p_org_id,
           p_audit_event ->> 'actor_type',
           p_reviewer_id,
           p_audit_event ->> 'action',
           'access_request',
           p_request_id::text,
           COALESCE(p_audit_event -> 'details', '{}'::jsonb),
           p_audit_event ->> 'signature',
           COALESCE((p_audit_event ->> 'timestamp')::timestamptz, p_revoked_at)
      FROM updated
    RETURNING id
  )
  SELECT updated.* FROM updated CROSS JOIN audit
$function$;

REVOKE ALL ON FUNCTION public.nexus_revoke_qa_access_request(uuid, uuid, text, text, timestamptz, jsonb)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.nexus_revoke_qa_access_request(uuid, uuid, text, text, timestamptz, jsonb)
  TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
