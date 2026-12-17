import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from backend.config import settings
from backend.models.access_requests import (
    AccessRequestAnalyticsSummary,
    AccessRequestAttentionItem,
    AccessRequestEmailStatus,
    AccessRequestLifecycleResponse,
    AccessRequestProduct,
    AccessRequestProvisioningStatus,
    AccessRequestRejectDecision,
    AccessRequestRevokeDecision,
    AccessRequestReviewDecision,
    AccessRequestSlaItem,
    AccessRequestSlaReason,
    AccessRequestSlaScanResponse,
    AccessRequestSlaSeverity,
    AccessRequestSource,
    AccessRequestStatus,
    PublicAccessRequestCreate,
)
from backend.services.access_request_audit_service import access_request_audit_service
from backend.services.access_request_email_service import access_request_email_service
from backend.services.captcha_verification_service import captcha_verification_service, CaptchaVerificationError
from backend.services.identity_provisioning_service import identity_provisioning_service
from backend.services.neon_service import neon_service

logger = logging.getLogger(__name__)

TERMINAL_ACCESS_REQUEST_STATUSES = {
    AccessRequestStatus.APPROVED.value,
    AccessRequestStatus.REJECTED.value,
    AccessRequestStatus.CANCELLED.value,
    AccessRequestStatus.REVOKED.value,
}
DECISION_EMAIL_AUDIT_ACTIONS = {
    "access_request.email_sent",
    "access_request.email_skipped",
    "access_request.email_send_failed",
    "access_request.decision_email_retry_succeeded",
    "access_request.decision_email_retry_failed",
}
SLA_AUDIT_ACTIONS = {
    "access_request.sla_warning",
    "access_request.sla_critical",
}

class AccessRequestNotFoundError(Exception):
    pass

class AccessRequestInvalidTransitionError(Exception):
    pass

class AccessRequestService:
    async def create_public_request(self, data: PublicAccessRequestCreate, remote_ip: Optional[str] = None) -> Dict[str, Any]:
        # 1. Verify Captcha
        captcha_result = captcha_verification_service.verify(
            provider=data.captcha_provider,
            token=data.captcha_token,
            remote_ip=remote_ip
        )
        
        # Enforce verification if provider is specified and required
        if captcha_result.get("required") and not captcha_result.get("verified"):
            logger.warning(f"Captcha verification failed for {data.email}")
            raise CaptchaVerificationError(f"{data.captcha_provider} verification failed")
        
        # 2. Prepare data for persistence
        # org_id is strictly controlled by backend
        org_id = settings.LEGACY_SINGLE_TENANT_ORG_ID or settings.PUBLIC_CTA_ORG_ID
        
        persistence_data = data.model_dump(exclude={"captcha_token", "lead_type"})
        persistence_data["org_id"] = org_id
        persistence_data["captcha_verified"] = captcha_result.get("verified", False)
        persistence_data["captcha_hostname"] = captcha_result.get("hostname")
        persistence_data["status"] = "pending"

        # Anclora Intake Contract v1: set domain and routing fields from product
        persistence_data["schema_version"] = "anclora-intake-v1"
        persistence_data["intake_domain"] = "access_request"
        persistence_data["routing_target_domain"] = "access_requests"
        if not persistence_data.get("request_type"):
            _product = str(data.product.value) if hasattr(data.product, "value") else str(data.product)
            persistence_data["request_type"] = {
                "syncxml": "pilot_request",
                "guesthub": "pilot_request",
                "synergi": "partner_admission",
                "data_lab": "access_request",
            }.get(_product)
        
        # 3. Persist to Neon
        result = neon_service.client.table("access_requests").insert(persistence_data).execute()
        
        if not result.data:
            logger.error(f"Failed to persist access request: {result}")
            raise RuntimeError("Failed to persist access request")
            
        record = result.data[0]
        await self._log_audit_event(
            org_id=str(record.get("org_id") or org_id),
            access_request_id=str(record["id"]),
            event_type="access_request.created",
            metadata={
                "product": record.get("product") or persistence_data.get("product"),
                "source": record.get("source") or persistence_data.get("source"),
                "email": record.get("email"),
            },
        )
        
        # 4. Internal notification (audit-backed bell + best-effort owner email)
        try:
            owner_to = (getattr(settings, "ACCESS_REQUEST_OWNER_NOTIFY_EMAIL", "") or "").strip()
            req_email = str(record.get("email") or "").strip().lower()
            if owner_to and not req_email.endswith(".local") and hasattr(access_request_email_service, "send_owner_notification_email"):
                access_request_email_service.send_owner_notification_email(record, to_email=owner_to)
        except Exception as notify_err:
            logger.warning("Owner notification failed for access request %s: %s", record.get("id"), notify_err)
        logger.info(f"Access request created: {record['id']} for {record['email']}")
        
        return {
            "id": record["id"],
            "status": record["status"],
            "product": record["product"],
            "email": record["email"]
        }

    async def list_requests(
        self,
        org_id: str,
        status: Optional[AccessRequestStatus] = None,
        product: Optional[AccessRequestProduct] = None,
        source: Optional[AccessRequestSource] = None,
        request_type: Optional[str] = None,
        intake_domain: Optional[str] = None,
        email: Optional[str] = None,
        created_from: Optional[str] = None,
        created_to: Optional[str] = None,
        limit: int = 50,
    ) -> list[Dict[str, Any]]:
        query = neon_service.client.table("access_requests").select("*").eq("org_id", org_id)
        if status:
            query = query.eq("status", status.value)
        if product:
            query = query.eq("product", product.value)
        if source:
            query = query.eq("source", source.value)
        if request_type:
            query = query.eq("request_type", request_type)
        # Always filter to access_request domain — commercial leads never appear in this view
        if not intake_domain:
            intake_domain = "access_request"
        query = query.eq("intake_domain", intake_domain)
        if email and email.strip():
            query = query.ilike("email", f"%{email.strip()}%")
        if created_from:
            query = query.gte("created_at", created_from)
        if created_to:
            query = query.lte("created_at", created_to)

        result = query.order("created_at", desc=True).limit(limit).execute()
        return result.data or []

    async def get_request(self, org_id: str, request_id: str) -> Dict[str, Any]:
        result = (
            neon_service.client.table("access_requests")
            .select("*")
            .eq("org_id", org_id)
            .eq("id", request_id)
            .limit(1)
            .execute()
        )
        if not result.data:
            raise AccessRequestNotFoundError(f"Access request {request_id} not found")
        return result.data[0]

    async def get_analytics_summary(
        self,
        org_id: str,
        limit: int = 500,
    ) -> AccessRequestAnalyticsSummary:
        sample_limit = max(1, min(limit, 1000))
        request_result = (
            neon_service.client.table("access_requests")
            .select("*")
            .eq("org_id", org_id)
            .order("created_at", desc=True)
            .limit(sample_limit)
            .execute()
        )
        rows = request_result.data or []
        audit_result = neon_service.client.rpc(
            "nexus_list_access_request_audit_events",
            {
                "p_org_id": org_id,
                "p_request_id": None,
                "p_actions": None,
                "p_since": None,
                "p_limit": min(sample_limit * 4, 2000),
                "p_descending": True,
            },
        ).execute()
        audit_events_by_request = self._group_audit_events(audit_result.data or [])

        now = datetime.now(timezone.utc)
        requests_by_product = {product.value: 0 for product in AccessRequestProduct}
        requests_by_source = {source.value: 0 for source in AccessRequestSource}
        status_counts = {status.value: 0 for status in AccessRequestStatus}
        pending_older_than_24h = 0
        pending_older_than_72h = 0
        decision_email_failed_count = 0
        decision_email_unknown_count = 0
        retry_available_count = 0
        provisioning_attention_count = 0
        review_durations: list[float] = []
        attention_items: list[AccessRequestAttentionItem] = []

        for row in rows:
            status_value = str(row.get("status") or "")
            product_value = str(row.get("product") or "")
            source_value = str(row.get("source") or "")
            if status_value in status_counts:
                status_counts[status_value] += 1
            if product_value in requests_by_product:
                requests_by_product[product_value] += 1
            if source_value in requests_by_source:
                requests_by_source[source_value] += 1

            created_at = self._parse_datetime(row.get("created_at"))
            reviewed_at = self._parse_datetime(row.get("reviewed_at"))
            age_hours = self._hours_between(created_at, now) if created_at else None
            if created_at and reviewed_at:
                review_durations.append(self._hours_between(created_at, reviewed_at))

            events = audit_events_by_request.get(str(row.get("id")), [])
            lifecycle = self._build_lifecycle(row, events)

            if status_value == AccessRequestStatus.PENDING.value:
                if age_hours is not None and age_hours >= 24:
                    pending_older_than_24h += 1
                    if age_hours >= 72:
                        pending_older_than_72h += 1
                        attention_items.append(self._attention_item(row, "pending_older_than_72h", "critical", age_hours))
                    else:
                        attention_items.append(self._attention_item(row, "pending_older_than_24h", "warning", age_hours))

            if status_value in TERMINAL_ACCESS_REQUEST_STATUSES:
                if lifecycle.email_status == AccessRequestEmailStatus.FAILED:
                    decision_email_failed_count += 1
                    attention_items.append(self._attention_item(row, "decision_email_failed", "critical", age_hours))
                if lifecycle.email_status == AccessRequestEmailStatus.UNKNOWN:
                    decision_email_unknown_count += 1
                    attention_items.append(self._attention_item(row, "decision_email_unknown", "warning", age_hours))
                if lifecycle.retry_available:
                    retry_available_count += 1
                    attention_items.append(self._attention_item(row, "retry_available", "warning", age_hours))

            if (
                status_value == AccessRequestStatus.APPROVED.value
                and lifecycle.provisioning_status != AccessRequestProvisioningStatus.INVITE_READY
            ):
                provisioning_attention_count += 1
                attention_items.append(self._attention_item(row, "provisioning_attention", "warning", age_hours))

        attention_items = sorted(
            attention_items,
            key=lambda item: (
                0 if item.severity == "critical" else 1,
                -(item.age_hours or 0),
            ),
        )[:25]

        average_review_time_hours = (
            round(sum(review_durations) / len(review_durations), 2)
            if review_durations
            else None
        )
        return AccessRequestAnalyticsSummary(
            total_requests=len(rows),
            pending_count=status_counts[AccessRequestStatus.PENDING.value],
            approved_count=status_counts[AccessRequestStatus.APPROVED.value],
            rejected_count=status_counts[AccessRequestStatus.REJECTED.value],
            cancelled_count=status_counts[AccessRequestStatus.CANCELLED.value],
            revoked_count=status_counts[AccessRequestStatus.REVOKED.value],
            requests_by_product=requests_by_product,
            requests_by_source=requests_by_source,
            pending_older_than_24h=pending_older_than_24h,
            pending_older_than_72h=pending_older_than_72h,
            average_review_time_hours=average_review_time_hours,
            decision_email_failed_count=decision_email_failed_count,
            decision_email_unknown_count=decision_email_unknown_count,
            retry_available_count=retry_available_count,
            provisioning_attention_count=provisioning_attention_count,
            generated_at=self._now(),
            sample_size=len(rows),
            sample_limit=sample_limit,
            is_sampled=len(rows) >= sample_limit,
            attention_items=attention_items,
        )

    async def run_sla_scan(
        self,
        org_id: str,
        reviewer_id: str,
        dedupe_window_hours: int = 24,
        limit: int = 500,
    ) -> AccessRequestSlaScanResponse:
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        scan_limit = max(1, min(limit, 1000))
        dedupe_hours = max(1, min(dedupe_window_hours, 168))
        now = datetime.now(timezone.utc)
        scan_id = str(uuid.uuid4())

        # 1. Fetch requests
        request_result = (
            neon_service.client.table("access_requests")
            .select("*")
            .eq("org_id", org_id)
            .order("created_at", desc=True)
            .limit(scan_limit)
            .execute()
        )
        rows = request_result.data or []

        # 2. Fetch recent SLA audit events for deduplication
        # We look back dedupe_hours + some buffer to be safe
        lookback_time = (now - timedelta(hours=dedupe_hours + 1)).isoformat()
        audit_result = neon_service.client.rpc(
            "nexus_list_access_request_audit_events",
            {
                "p_org_id": org_id,
                "p_request_id": None,
                "p_actions": list(SLA_AUDIT_ACTIONS),
                "p_since": lookback_time,
                "p_limit": 2000,
                "p_descending": True,
            },
        ).execute()
        recent_sla_events = audit_result.data or []
        audit_events_by_request = self._group_audit_events(recent_sla_events)

        # 3. Process requests and identify SLA alerts
        items: list[AccessRequestSlaItem] = []
        alerts_created = 0
        alerts_suppressed = 0
        warning_count = 0
        critical_count = 0

        for row in rows:
            request_id = str(row["id"])
            status_value = str(row.get("status") or AccessRequestStatus.PENDING.value)
            
            # Build lifecycle to get email/provisioning status
            # For heavy scans, we might want to optimize this, but for now we follow analytics pattern
            # Fetching individual audit events per request would be slow, but we only need recent SLA events for dedupe
            # and maybe some others for email status.
            # However, analytics_summary fetches MANY audit events.
            # Let's assume we need to evaluate the same logic as analytics_summary attention items.
            
            created_at = self._parse_datetime(row.get("created_at"))
            age_hours = self._hours_between(created_at, now) if created_at else None
            
            # For email/provisioning status, we need full audit history of the request
            # OR we can rely on the fact that lifecycle logic is already in _build_lifecycle
            # To avoid N+1 queries, we could have fetched all relevant audit events for these rows upfront.
            # But analytics summary does a limit 2000.
            
            # Let's try to identify reasons
            potential_alerts: list[Tuple[AccessRequestSlaReason, AccessRequestSlaSeverity]] = []

            if status_value == AccessRequestStatus.PENDING.value:
                if age_hours is not None:
                    if age_hours >= 72:
                        potential_alerts.append((AccessRequestSlaReason.PENDING_OLDER_THAN_72H, AccessRequestSlaSeverity.CRITICAL))
                    elif age_hours >= 24:
                        potential_alerts.append((AccessRequestSlaReason.PENDING_OLDER_THAN_24H, AccessRequestSlaSeverity.WARNING))

            # For terminal statuses, we need lifecycle to check email/provisioning
            # This is slow if we do it for every row. 
            # In a real system, we'd fetch all audit events for these rows in one query.
            # For now, let's only do it if it's in a terminal status or we need attention.
            
            if status_value in TERMINAL_ACCESS_REQUEST_STATUSES or (status_value == AccessRequestStatus.APPROVED.value):
                # We need more info for these. Let's fetch audit events for THIS request.
                # Optimization: in a real scan we'd batch this.
                request_audit = neon_service.client.rpc(
                    "nexus_list_access_request_audit_events",
                    {
                        "p_org_id": org_id,
                        "p_request_id": request_id,
                        "p_actions": None,
                        "p_since": None,
                        "p_limit": 2000,
                        "p_descending": True,
                    },
                ).execute()
                lifecycle = self._build_lifecycle(row, request_audit.data or [])
                
                if status_value in TERMINAL_ACCESS_REQUEST_STATUSES:
                    if lifecycle.email_status == AccessRequestEmailStatus.FAILED:
                        potential_alerts.append((AccessRequestSlaReason.DECISION_EMAIL_FAILED, AccessRequestSlaSeverity.CRITICAL))
                    if lifecycle.email_status == AccessRequestEmailStatus.UNKNOWN:
                        potential_alerts.append((AccessRequestSlaReason.DECISION_EMAIL_UNKNOWN, AccessRequestSlaSeverity.WARNING))
                    if lifecycle.retry_available:
                        potential_alerts.append((AccessRequestSlaReason.RETRY_AVAILABLE, AccessRequestSlaSeverity.WARNING))

                if status_value == AccessRequestStatus.APPROVED.value and lifecycle.provisioning_status != AccessRequestProvisioningStatus.INVITE_READY:
                    potential_alerts.append((AccessRequestSlaReason.PROVISIONING_ATTENTION, AccessRequestSlaSeverity.WARNING))

            # 4. Filter through dedupe and log
            for reason, severity in potential_alerts:
                # Check dedupe
                is_suppressed = False
                last_alert_at = None
                
                request_recent_events = audit_events_by_request.get(request_id, [])
                for event in request_recent_events:
                    details = event.get("details") or {}
                    if (
                        details.get("reason") == reason.value and 
                        details.get("severity") == severity.value
                    ):
                        event_time = self._parse_datetime(event.get("timestamp"))
                        if event_time and (now - event_time).total_seconds() < dedupe_hours * 3600:
                            is_suppressed = True
                            last_alert_at = event_time
                            break
                
                audit_event_created = False
                if not is_suppressed:
                    event_type = "access_request.sla_critical" if severity == AccessRequestSlaSeverity.CRITICAL else "access_request.sla_warning"
                    await self._log_audit_event(
                        org_id=org_id,
                        access_request_id=request_id,
                        event_type=event_type,
                        actor_id=reviewer_id,
                        actor_type="user",
                        metadata={
                            "reason": reason.value,
                            "severity": severity.value,
                            "age_hours": age_hours,
                            "scan_id": scan_id,
                        }
                    )
                    audit_event_created = True
                    alerts_created += 1
                    if severity == AccessRequestSlaSeverity.CRITICAL:
                        critical_count += 1
                    else:
                        warning_count += 1
                else:
                    alerts_suppressed += 1

                items.append(AccessRequestSlaItem(
                    request_id=request_id,
                    reason=reason,
                    severity=severity,
                    status=status_value,
                    product=str(row.get("product") or ""),
                    source=str(row.get("source") or ""),
                    email=str(row.get("email") or ""),
                    age_hours=age_hours,
                    audit_event_created=audit_event_created,
                    suppressed_by_dedupe=is_suppressed,
                    last_alert_at=last_alert_at
                ))

        return AccessRequestSlaScanResponse(
            scan_id=scan_id,
            generated_at=now,
            scanned_count=len(rows),
            alerts_created=alerts_created,
            alerts_suppressed=alerts_suppressed,
            warning_count=warning_count,
            critical_count=critical_count,
            notification_status="audit_only",
            dedupe_window_hours=dedupe_hours,
            items=items
        )

    async def approve_request(
        self,
        org_id: str,
        request_id: str,
        decision: AccessRequestReviewDecision,
        reviewer_id: str,
    ) -> Dict[str, Any]:
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        pending_record = await self._ensure_pending(org_id, request_id)

        # Commit the decision and its audit event before Identity can grant access.
        now = self._now()
        decision_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.approved",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={"admin_notes": decision.admin_notes},
        )
        record = self._rpc_record(
            "nexus_review_access_request",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_decision_status": AccessRequestStatus.APPROVED.value,
                "p_reviewer_id": reviewer_id,
                "p_admin_notes": decision.admin_notes,
                "p_rejection_reason": None,
                "p_reviewed_at": now,
                "p_audit_event": decision_event,
            },
            "Access request is no longer pending",
        )

        # Execute canonical provisioning via Anclora Identity
        prov_result = await identity_provisioning_service.provision_approved_request(
            request=record,
            reviewer_id=reviewer_id,
        )

        provisioning_status = prov_result.get(
            "provisioning_status",
            AccessRequestProvisioningStatus.INVITE_READY.value,
        )
        provisioning_failed = provisioning_status == AccessRequestProvisioningStatus.FAILED.value
        invite_token = (
            None
            if provisioning_failed
            else prov_result.get("invite_token") or pending_record.get("invite_token") or self._generate_invite_token()
        )
        invite_expires_at = (
            None
            if provisioning_failed
            else prov_result.get("invite_expires_at") or pending_record.get("invite_expires_at") or self._invite_expires_at()
        )
        invite_created = bool(prov_result.get("identity_invitation_id"))
        now = self._now()
        provisioning_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.provisioning_intent_prepared",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={
                "product": record.get("product"),
                "invite_created": invite_created,
                "invite_expires_at": invite_expires_at,
                "provisioning_status": provisioning_status,
                "provisioning_case": prov_result.get("provisioning_case"),
                "identity_subject_id": prov_result.get("identity_subject_id"),
                "identity_invitation_id": prov_result.get("identity_invitation_id"),
                "membership_id": prov_result.get("membership_id"),
                "identity_error": prov_result.get("identity_error"),
            },
        )
        record = self._rpc_record(
            "nexus_finalize_access_request_provisioning",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_provisioning_status": provisioning_status,
                "p_provisioning_error": prov_result.get("provisioning_error"),
                "p_identity_subject_id": prov_result.get("identity_subject_id"),
                "p_identity_invitation_id": prov_result.get("identity_invitation_id"),
                "p_membership_id": prov_result.get("membership_id"),
                "p_invite_token": invite_token,
                "p_invite_expires_at": invite_expires_at,
                "p_updated_at": now,
                "p_audit_event": provisioning_event,
            },
            "Approved request is no longer awaiting provisioning",
        )
        record["decision_email"] = await self._send_decision_email(record)
        record["lifecycle"] = self._build_lifecycle(record, [], record["decision_email"]).model_dump(mode="json")
        return record

    async def reject_request(
        self,
        org_id: str,
        request_id: str,
        decision: AccessRequestRejectDecision,
        reviewer_id: str,
    ) -> Dict[str, Any]:
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        await self._ensure_pending(org_id, request_id)
        now = self._now()
        decision_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.rejected",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={
                "admin_notes": decision.admin_notes,
                "rejection_reason": decision.rejection_reason,
            },
        )
        record = self._rpc_record(
            "nexus_review_access_request",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_decision_status": AccessRequestStatus.REJECTED.value,
                "p_reviewer_id": reviewer_id,
                "p_admin_notes": decision.admin_notes,
                "p_rejection_reason": decision.rejection_reason,
                "p_reviewed_at": now,
                "p_audit_event": decision_event,
            },
            "Access request is no longer pending",
        )
        record["decision_email"] = await self._send_decision_email(record)
        record["lifecycle"] = self._build_lifecycle(record, [], record["decision_email"]).model_dump(mode="json")
        return record

    async def revoke_qa_request(
        self,
        org_id: str,
        request_id: str,
        decision: AccessRequestRevokeDecision,
        reviewer_id: str,
    ) -> Dict[str, Any]:
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        record = await self.get_request(org_id=org_id, request_id=request_id)
        product = str(record.get("product") or "")
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        expected_qa_scope = {"guesthub": "guesthub", "data_lab": "data-lab"}.get(product)
        if record.get("status") != AccessRequestStatus.APPROVED.value:
            raise AccessRequestInvalidTransitionError("Only approved access requests can be revoked")
        if not expected_qa_scope or metadata.get("qa_scope") != expected_qa_scope:
            raise AccessRequestInvalidTransitionError("Only isolated QA access requests can be revoked through this route")

        identity_user_id = record.get("identity_subject_id")
        if not identity_user_id:
            user = await identity_provisioning_service.lookup_identity(str(record.get("email") or ""))
            identity_user_id = user.get("id") if user else None

        invitation_id = record.get("identity_invitation_id")
        if identity_user_id:
            await identity_provisioning_service.revoke_membership(product, str(identity_user_id))
        elif invitation_id:
            await identity_provisioning_service.revoke_invitation(product, str(invitation_id))
        else:
            raise AccessRequestInvalidTransitionError("Approved QA request has no revocable Identity access")

        now = self._now()
        revoke_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.revoked",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={"reason": decision.reason, "product": product, "qa_scope": expected_qa_scope},
        )
        record = self._rpc_record(
            "nexus_revoke_qa_access_request",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_reviewer_id": reviewer_id,
                "p_reason": decision.reason,
                "p_revoked_at": now,
                "p_audit_event": revoke_event,
            },
            "Approved QA request is no longer revocable",
        )
        record["lifecycle"] = self._build_lifecycle(record, []).model_dump(mode="json")
        return record

    async def retry_provisioning(
        self,
        org_id: str,
        request_id: str,
        reviewer_id: str,
    ) -> Dict[str, Any]:
        """Retry failed Identity provisioning without re-approving the request."""
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        record = await self.get_request(org_id=org_id, request_id=request_id)
        if record.get("status") != AccessRequestStatus.APPROVED.value:
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} must be approved before provisioning retry"
            )
        invitation_id = record.get("identity_invitation_id")
        if invitation_id:
            if (
                record.get("provisioning_status") != AccessRequestProvisioningStatus.INVITE_READY.value
                or record.get("identity_subject_id")
                or record.get("membership_id")
            ):
                raise AccessRequestInvalidTransitionError(
                    f"Access request {request_id} is not eligible for invitation resend"
                )
            application_id = identity_provisioning_service._normalize_app_id(record.get("product"))
            try:
                await identity_provisioning_service.resend_invitation(
                    application_id=application_id,
                    invitation_id=str(invitation_id),
                    locale=record.get("submission_language", "es"),
                )
            except Exception as error:
                await access_request_audit_service.log_event(
                    org_id=org_id,
                    access_request_id=request_id,
                    event_type="access_request.invitation_email_retry_failed",
                    actor_id=reviewer_id,
                    actor_type="user",
                    metadata={"error": str(error)[:500]},
                )
                raise
            await access_request_audit_service.log_event(
                org_id=org_id,
                access_request_id=request_id,
                event_type="access_request.invitation_email_retry_succeeded",
                actor_id=reviewer_id,
                actor_type="user",
                metadata={"identity_invitation_id": str(invitation_id)},
            )
            updated = await self.get_request(org_id=org_id, request_id=request_id)
            updated["lifecycle"] = self._build_lifecycle(
                updated,
                await self.list_audit_events(org_id, request_id),
            ).model_dump(mode="json")
            return updated

        if any(
            record.get(field)
            for field in ("identity_subject_id", "identity_invitation_id", "membership_id")
        ):
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} is already provisioned or has an active invitation"
            )
        if record.get("provisioning_status") not in {
            None,
            AccessRequestProvisioningStatus.FAILED.value,
            AccessRequestProvisioningStatus.PROVISIONING_PENDING.value,
        }:
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} is not eligible for provisioning retry"
            )

        now = self._now()
        retry_started_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.provisioning_retry_started",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={"provisioning_status": AccessRequestProvisioningStatus.PROVISIONING_PENDING.value},
        )
        record = self._rpc_record(
            "nexus_begin_access_request_provisioning_retry",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_started_at": now,
                "p_audit_event": retry_started_event,
            },
            "Access request is not eligible for provisioning retry",
        )
        prov_result = await identity_provisioning_service.provision_approved_request(
            request=record,
            reviewer_id=reviewer_id,
        )
        provisioning_status = prov_result.get(
            "provisioning_status",
            AccessRequestProvisioningStatus.PROVISIONING_PENDING.value,
        )
        now = self._now()
        retry_event = access_request_audit_service.prepare_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.provisioning_retry",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={
                "provisioning_status": provisioning_status,
                "provisioning_case": prov_result.get("provisioning_case"),
                "identity_subject_id": prov_result.get("identity_subject_id"),
                "identity_invitation_id": prov_result.get("identity_invitation_id"),
                "membership_id": prov_result.get("membership_id"),
                "identity_error": prov_result.get("identity_error"),
            },
        )
        updated = self._rpc_record(
            "nexus_finalize_access_request_provisioning",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_provisioning_status": provisioning_status,
                "p_provisioning_error": prov_result.get("provisioning_error"),
                "p_identity_subject_id": prov_result.get("identity_subject_id"),
                "p_identity_invitation_id": prov_result.get("identity_invitation_id"),
                "p_membership_id": prov_result.get("membership_id"),
                "p_invite_token": None,
                "p_invite_expires_at": None,
                "p_updated_at": now,
                "p_audit_event": retry_event,
            },
            "Approved request is no longer awaiting provisioning",
        )
        updated["lifecycle"] = self._build_lifecycle(updated, []).model_dump(mode="json")
        return updated

    async def get_lifecycle(
        self,
        org_id: str,
        request_id: str,
    ) -> AccessRequestLifecycleResponse:
        record = await self.get_request(org_id, request_id)
        audit_events = await self.list_audit_events(org_id, request_id)
        return self._build_lifecycle(record, audit_events)

    async def retry_decision_email(
        self,
        org_id: str,
        request_id: str,
        reviewer_id: str,
    ) -> Dict[str, Any]:
        reviewer_id = reviewer_id.strip()
        if not reviewer_id:
            raise ValueError("reviewer_id is required")

        record = await self.get_request(org_id, request_id)
        if record.get("status") == AccessRequestStatus.PENDING.value:
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} is pending and has no decision email to retry"
            )
        if record.get("status") not in {
            AccessRequestStatus.APPROVED.value,
            AccessRequestStatus.REJECTED.value,
        }:
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} cannot retry decision email from {record.get('status')}"
            )

        audit_events = await self.list_audit_events(org_id, request_id)
        lifecycle = self._build_lifecycle(record, audit_events)
        if lifecycle.email_status == AccessRequestEmailStatus.SENT or not lifecycle.retry_available:
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} decision email retry is not available"
            )

        await self._log_audit_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.decision_email_retry_requested",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={"previous_email_status": lifecycle.email_status.value},
        )
        result = await self._send_decision_email(record)
        sanitized_result = self._sanitize_decision_email_result(result)
        retry_succeeded = sanitized_result.get("status") == AccessRequestEmailStatus.SENT.value
        await self._log_audit_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.decision_email_retry_succeeded"
            if retry_succeeded
            else "access_request.decision_email_retry_failed",
            actor_id=reviewer_id,
            actor_type="user",
            metadata={
                "status": sanitized_result.get("status"),
                "transport": sanitized_result.get("transport"),
                "to": sanitized_result.get("to"),
                "subject": sanitized_result.get("subject"),
            },
        )
        record["decision_email"] = sanitized_result
        record["lifecycle"] = self._build_lifecycle(record, [], sanitized_result).model_dump(mode="json")
        return record

    async def list_audit_events(
        self,
        org_id: str,
        request_id: str,
    ) -> list[Dict[str, Any]]:
        await self.get_request(org_id, request_id)
        result = neon_service.client.rpc(
            "nexus_list_access_request_audit_events",
            {
                "p_org_id": org_id,
                "p_request_id": request_id,
                "p_actions": None,
                "p_since": None,
                "p_limit": 2000,
                "p_descending": False,
            },
        ).execute()
        return result.data or []

    async def _ensure_pending(self, org_id: str, request_id: str) -> Dict[str, Any]:
        record = await self.get_request(org_id, request_id)
        current_status = record.get("status")
        if current_status != AccessRequestStatus.PENDING.value:
            if current_status in TERMINAL_ACCESS_REQUEST_STATUSES:
                raise AccessRequestInvalidTransitionError(
                    f"Access request {request_id} is already {current_status}"
                )
            raise AccessRequestInvalidTransitionError(
                f"Access request {request_id} cannot transition from {current_status}"
            )
        return record

    def _rpc_record(
        self,
        function_name: str,
        params: Dict[str, Any],
        conflict_message: str,
    ) -> Dict[str, Any]:
        result = neon_service.client.rpc(function_name, params).execute()
        if not result.data:
            raise AccessRequestInvalidTransitionError(conflict_message)
        return result.data[0] if isinstance(result.data, list) else result.data

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _generate_invite_token(self) -> str:
        return secrets.token_urlsafe(32)

    def _invite_expires_at(self) -> str:
        return (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()

    def _build_lifecycle(
        self,
        record: Dict[str, Any],
        audit_events: list[Dict[str, Any]],
        decision_email: Optional[Dict[str, Any]] = None,
    ) -> AccessRequestLifecycleResponse:
        status = str(record.get("status") or AccessRequestStatus.PENDING.value)
        email_status = self._derive_email_status(status, audit_events, decision_email)
        return AccessRequestLifecycleResponse(
            request_id=str(record["id"]),
            status=status,
            decision_status=status,
            provisioning_status=self._derive_provisioning_status(record),
            email_status=email_status,
            reviewed_by=record.get("reviewed_by"),
            reviewed_at=record.get("reviewed_at"),
            invite_expires_at=record.get("invite_expires_at"),
            retry_available=status in {
                AccessRequestStatus.APPROVED.value,
                AccessRequestStatus.REJECTED.value,
            }
            and email_status != AccessRequestEmailStatus.SENT,
            provisioning_retry_available=(
                status == AccessRequestStatus.APPROVED.value
                and (
                    (
                        bool(record.get("identity_invitation_id"))
                        and not record.get("identity_subject_id")
                        and not record.get("membership_id")
                        and record.get("provisioning_status") == AccessRequestProvisioningStatus.INVITE_READY.value
                    )
                    or (
                        not any(record.get(field) for field in (
                            "identity_subject_id", "identity_invitation_id", "membership_id"
                        ))
                        and record.get("provisioning_status") in {
                            None,
                            AccessRequestProvisioningStatus.FAILED.value,
                            AccessRequestProvisioningStatus.PROVISIONING_PENDING.value,
                        }
                    )
                )
            ),
            last_event_at=self._derive_last_event_at(record, audit_events),
        )

    def _derive_provisioning_status(self, record: Dict[str, Any]) -> AccessRequestProvisioningStatus:
        status = record.get("status")
        prov_status = record.get("provisioning_status")
        if prov_status:
            try:
                return AccessRequestProvisioningStatus(prov_status)
            except ValueError:
                pass
        if status == AccessRequestStatus.PENDING.value:
            return AccessRequestProvisioningStatus.NOT_STARTED
        if status == AccessRequestStatus.REJECTED.value or status == AccessRequestStatus.CANCELLED.value:
            return AccessRequestProvisioningStatus.NOT_APPLICABLE
        if status == AccessRequestStatus.APPROVED.value:
            if record.get("membership_id") or prov_status == "provisioned":
                return AccessRequestProvisioningStatus.PROVISIONED
            if record.get("invite_token") and record.get("invite_expires_at"):
                return AccessRequestProvisioningStatus.INVITE_READY
            return AccessRequestProvisioningStatus.PROVISIONING_PENDING
        return AccessRequestProvisioningStatus.NOT_APPLICABLE

    def _derive_email_status(
        self,
        status: str,
        audit_events: list[Dict[str, Any]],
        decision_email: Optional[Dict[str, Any]] = None,
    ) -> AccessRequestEmailStatus:
        if status == AccessRequestStatus.PENDING.value:
            return AccessRequestEmailStatus.NOT_APPLICABLE
        if decision_email and decision_email.get("status"):
            return self._normalize_email_status(str(decision_email["status"]))

        for event in reversed(audit_events):
            action = event.get("action")
            if action not in DECISION_EMAIL_AUDIT_ACTIONS:
                continue
            details = event.get("details") or {}
            if action == "access_request.email_sent":
                return AccessRequestEmailStatus.SENT
            if action == "access_request.email_skipped":
                return AccessRequestEmailStatus.SKIPPED
            if action == "access_request.email_send_failed":
                return AccessRequestEmailStatus.FAILED
            if action == "access_request.decision_email_retry_succeeded":
                return AccessRequestEmailStatus.SENT
            if action == "access_request.decision_email_retry_failed":
                return self._normalize_email_status(str(details.get("status") or "failed"))
        return AccessRequestEmailStatus.UNKNOWN

    def _normalize_email_status(self, value: str) -> AccessRequestEmailStatus:
        normalized = value.strip().lower()
        if normalized == AccessRequestEmailStatus.SENT.value:
            return AccessRequestEmailStatus.SENT
        if normalized == AccessRequestEmailStatus.FAILED.value:
            return AccessRequestEmailStatus.FAILED
        if normalized == AccessRequestEmailStatus.SKIPPED.value:
            return AccessRequestEmailStatus.SKIPPED
        if normalized == AccessRequestEmailStatus.NOT_APPLICABLE.value:
            return AccessRequestEmailStatus.NOT_APPLICABLE
        return AccessRequestEmailStatus.UNKNOWN

    def _derive_last_event_at(
        self,
        record: Dict[str, Any],
        audit_events: list[Dict[str, Any]],
    ) -> Optional[str]:
        event_timestamps = [
            str(event["timestamp"])
            for event in audit_events
            if event.get("timestamp")
        ]
        if event_timestamps:
            return max(event_timestamps)
        return record.get("updated_at") or record.get("reviewed_at") or record.get("created_at")

    def _group_audit_events(self, events: list[Dict[str, Any]]) -> Dict[str, list[Dict[str, Any]]]:
        grouped: Dict[str, list[Dict[str, Any]]] = {}
        for event in events:
            resource_id = str(event.get("resource_id") or "")
            if not resource_id:
                continue
            grouped.setdefault(resource_id, []).append(event)
        for resource_events in grouped.values():
            resource_events.sort(key=lambda event: str(event.get("timestamp") or ""))
        return grouped

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def _hours_between(self, start: datetime, end: datetime) -> float:
        return round(max((end - start).total_seconds(), 0) / 3600, 2)

    def _attention_item(
        self,
        row: Dict[str, Any],
        reason: str,
        severity: str,
        age_hours: Optional[float],
    ) -> AccessRequestAttentionItem:
        return AccessRequestAttentionItem(
            request_id=str(row["id"]),
            reason=reason,
            severity=severity,
            status=str(row.get("status") or AccessRequestStatus.PENDING.value),
            product=str(row.get("product") or AccessRequestProduct.SYNERGI.value),
            source=str(row.get("source") or AccessRequestSource.NEXUS_MANUAL.value),
            email=str(row.get("email") or ""),
            created_at=row.get("created_at"),
            reviewed_at=row.get("reviewed_at"),
            age_hours=age_hours,
        )

    def _sanitize_decision_email_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        if result.get("status") != AccessRequestEmailStatus.FAILED.value:
            return result
        sanitized = dict(result)
        sanitized["error"] = "decision_email_send_failed"
        return sanitized

    async def _log_audit_event(
        self,
        *,
        org_id: str,
        access_request_id: str,
        event_type: str,
        actor_id: Optional[str] = None,
        actor_type: str = "system",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            await access_request_audit_service.log_event(
                org_id=org_id,
                access_request_id=access_request_id,
                event_type=event_type,
                actor_id=actor_id,
                actor_type=actor_type,
                metadata=metadata,
            )
        except Exception as e:
            logger.warning("Access request audit logging failed: %s", e)

    async def _send_decision_email(self, record: Dict[str, Any]) -> Dict[str, Any]:
        try:
            result = access_request_email_service.send_decision_email(record)
            await self._log_audit_event(
                org_id=str(record["org_id"]),
                access_request_id=str(record["id"]),
                event_type="access_request.email_sent"
                if result.get("status") == "sent"
                else "access_request.email_skipped",
                metadata={
                    "status": result.get("status"),
                    "transport": result.get("transport"),
                    "to": result.get("to"),
                    "subject": result.get("subject"),
                },
            )
            return result
        except Exception as e:
            logger.warning("Access request decision email failed: %s", e)
            await self._log_audit_event(
                org_id=str(record["org_id"]),
                access_request_id=str(record["id"]),
                event_type="access_request.email_send_failed",
                metadata={"error": str(e), "status": record.get("status")},
            )
            return {"status": "failed", "error": str(e)}

    async def list_operator_notifications(self, org_id: str, limit: int = 30) -> Dict[str, Any]:
        rows = await self.list_requests(
            org_id=org_id,
            intake_domain="access_request",
            limit=limit,
        )
        read_map: Dict[str, str] = {}
        try:
            audit_res = neon_service.client.rpc(
                "nexus_list_access_request_audit_events",
                {"p_org_id": org_id, "p_limit": 200},
            ).execute()
            for ev in audit_res.data or []:
                if ev.get("event_type") == "access_request.notification_read" and ev.get("access_request_id"):
                    rid = str(ev["access_request_id"])
                    if rid not in read_map:
                        read_map[rid] = ev.get("created_at") or self._now()
        except Exception as e:
            logger.warning("Could not load notification read events: %s", e)

        notifications = []
        unread_count = 0
        for row in rows:
            rid = str(row.get("id"))
            req_status = row.get("status") or "pending"
            read_at = read_map.get(rid) or (row.get("reviewed_at") if req_status != "pending" else None)
            if not read_at:
                unread_count += 1
            product = row.get("product") or "nexus"
            req_type = row.get("request_type") or "access_request"
            notifications.append({
                "id": rid,
                "requestId": rid,
                "sourceProduct": "nexus",
                "email": row.get("email") or "",
                "displayName": row.get("full_name") or row.get("email") or "",
                "company": row.get("company_name"),
                "plan": product,
                "selectedApps": [product] if product else [],
                "category": "collaboration" if req_type == "partner_admission" or product == "synergi" else "access",
                "requestStatus": req_status,
                "readAt": read_at,
                "createdAt": row.get("created_at") or self._now(),
            })
        return {"unreadCount": unread_count, "notifications": notifications}

    async def mark_operator_notification_read(self, org_id: str, request_id: str, actor_id: str = "command_center") -> Dict[str, Any]:
        await self._log_audit_event(
            org_id=org_id,
            access_request_id=request_id,
            event_type="access_request.notification_read",
            actor_id=actor_id,
            actor_type="operator",
        )
        return {"ok": True, "id": request_id}

    async def mark_all_operator_notifications_read(self, org_id: str, actor_id: str = "command_center") -> Dict[str, Any]:
        data = await self.list_operator_notifications(org_id=org_id, limit=50)
        count = 0
        for n in data.get("notifications") or []:
            if not n.get("readAt"):
                await self.mark_operator_notification_read(org_id=org_id, request_id=n["requestId"], actor_id=actor_id)
                count += 1
        return {"ok": True, "marked": count}


access_request_service = AccessRequestService()
