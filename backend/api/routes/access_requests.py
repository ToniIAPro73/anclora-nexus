import hashlib
import hmac
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from backend.config import settings
from backend.api.deps import get_current_user, get_org_id, require_access_request_reviewer
from backend.models.access_requests import (
    AccessRequestAuditEventResponse,
    AccessRequestAnalyticsSummary,
    AccessRequestLifecycleResponse,
    AccessRequestProduct,
    AccessRequestRejectDecision,
    AccessRequestRevokeDecision,
    AccessRequestResponse,
    AccessRequestReviewDecision,
    AccessRequestSlaScanResponse,
    AccessRequestSource,
    AccessRequestStatus,
)
from backend.services.access_request_service import (
    AccessRequestInvalidTransitionError,
    AccessRequestNotFoundError,
    access_request_service,
)

router = APIRouter()


@router.get("", response_model=list[AccessRequestResponse])
async def list_access_requests(
    org_id: str = Depends(get_org_id),
    _user=Depends(get_current_user),
    status_filter: Optional[AccessRequestStatus] = Query(None, alias="status"),
    product: Optional[AccessRequestProduct] = Query(None),
    source: Optional[AccessRequestSource] = Query(None),
    request_type: Optional[str] = Query(None),
    intake_domain: Optional[str] = Query(None),
    email: Optional[str] = Query(None),
    created_from: Optional[str] = Query(None),
    created_to: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
):
    try:
        return await access_request_service.list_requests(
            org_id=org_id,
            status=status_filter,
            product=product,
            source=source,
            request_type=request_type,
            intake_domain=intake_domain,
            email=email,
            created_from=created_from,
            created_to=created_to,
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/analytics/summary", response_model=AccessRequestAnalyticsSummary)
async def get_access_request_analytics_summary(
    org_id: str = Depends(get_org_id),
    _current_user=Depends(require_access_request_reviewer),
    limit: int = Query(500, ge=1, le=1000),
):
    try:
        return await access_request_service.get_analytics_summary(
            org_id=org_id,
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/sla/scan", response_model=AccessRequestSlaScanResponse)
async def run_access_request_sla_scan(
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
    limit: int = Query(500, ge=1, le=1000),
    dedupe_window_hours: int = Query(24, ge=1, le=168),
):
    try:
        return await access_request_service.run_sla_scan(
            org_id=org_id,
            reviewer_id=current_user.id,
            dedupe_window_hours=dedupe_window_hours,
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/{request_id}/audit", response_model=list[AccessRequestAuditEventResponse])
async def list_access_request_audit(
    request_id: str,
    org_id: str = Depends(get_org_id),
    _current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.list_audit_events(
            org_id=org_id,
            request_id=request_id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/{request_id}/lifecycle", response_model=AccessRequestLifecycleResponse)
async def get_access_request_lifecycle(
    request_id: str,
    org_id: str = Depends(get_org_id),
    _current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.get_lifecycle(
            org_id=org_id,
            request_id=request_id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/{request_id}/decision-email/retry", response_model=AccessRequestResponse)
async def retry_access_request_decision_email(
    request_id: str,
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.retry_decision_email(
            org_id=org_id,
            request_id=request_id,
            reviewer_id=current_user.id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/{request_id}/provision/retry", response_model=AccessRequestResponse)
async def retry_access_request_provisioning(
    request_id: str,
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.retry_provisioning(
            org_id=org_id,
            request_id=request_id,
            reviewer_id=current_user.id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/{request_id}", response_model=AccessRequestResponse)
async def get_access_request(
    request_id: str,
    org_id: str = Depends(get_org_id),
    _user=Depends(get_current_user),
):
    try:
        return await access_request_service.get_request(org_id=org_id, request_id=request_id)
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/{request_id}/approve", response_model=AccessRequestResponse)
async def approve_access_request(
    request_id: str,
    decision: AccessRequestReviewDecision,
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.approve_request(
            org_id=org_id,
            request_id=request_id,
            decision=decision,
            reviewer_id=current_user.id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/{request_id}/reject", response_model=AccessRequestResponse)
async def reject_access_request(
    request_id: str,
    decision: AccessRequestRejectDecision,
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.reject_request(
            org_id=org_id,
            request_id=request_id,
            decision=decision,
            reviewer_id=current_user.id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/{request_id}/revoke", response_model=AccessRequestResponse)
async def revoke_qa_access_request(
    request_id: str,
    decision: AccessRequestRevokeDecision,
    org_id: str = Depends(get_org_id),
    current_user=Depends(require_access_request_reviewer),
):
    try:
        return await access_request_service.revoke_qa_request(
            org_id=org_id,
            request_id=request_id,
            decision=decision,
            reviewer_id=current_user.id,
        )
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


def _require_operator(authorization: Optional[str] = Header(None)) -> str:
    expected = (settings.OPERATOR_ACCESS_TOKEN_SHA256 or "").strip().lower()
    if not expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    token = authorization[len("Bearer "):].strip()
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest().lower()
    if not hmac.compare_digest(digest, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return "command_center"


def _serialize_operator_request(row: dict) -> dict:
    product = row.get("product") or "nexus"
    req_type = row.get("request_type") or "access_request"
    is_collab = req_type == "partner_admission" or product == "synergi"
    return {
        "id": str(row.get("id")),
        "email": row.get("email"),
        "display_name": row.get("full_name"),
        "company": row.get("company_name"),
        "plan": product,
        "selected_apps": [product] if product else [],
        "product": product,
        "request_type": req_type,
        "category": "collaboration" if is_collab else "access",
        "message": row.get("notes") or row.get("use_case"),
        "status": row.get("status"),
        "provisioning_status": row.get("provisioning_status"),
        "created_at": row.get("created_at"),
        "decided_by": row.get("reviewed_by"),
        "decided_at": row.get("reviewed_at"),
    }


@router.get("/operator/access-requests")
async def operator_list_access_requests(
    status_filter: Optional[AccessRequestStatus] = Query(None, alias="status"),
    _operator: str = Depends(_require_operator),
):
    rows = await access_request_service.list_requests(
        org_id=settings.PUBLIC_CTA_ORG_ID,
        status=status_filter,
        intake_domain="access_request",
        limit=100,
    )
    return [_serialize_operator_request(r) for r in rows]


@router.get("/operator/invitations")
async def operator_list_invitations(
    _operator: str = Depends(_require_operator),
):
    rows = await access_request_service.list_requests(
        org_id=settings.PUBLIC_CTA_ORG_ID,
        status=AccessRequestStatus.APPROVED,
        intake_domain="access_request",
        limit=100,
    )
    return [
        {
            "email": r.get("email"),
            "status": r.get("provisioning_status") or r.get("status"),
            "created_at": r.get("reviewed_at") or r.get("created_at"),
            "expires_at": None,
            "plan": r.get("product"),
            "apps": [r.get("product")] if r.get("product") else [],
        }
        for r in rows
    ]


@router.post("/operator/access-requests/{request_id}/approve")
async def operator_approve_access_request(
    request_id: str,
    operator: str = Depends(_require_operator),
):
    try:
        current = await access_request_service.get_request(org_id=settings.PUBLIC_CTA_ORG_ID, request_id=request_id)
        if current.get("status") == AccessRequestStatus.APPROVED.value:
            if current.get("provisioning_status") == "failed":
                retried = await access_request_service.retry_provisioning(
                    org_id=settings.PUBLIC_CTA_ORG_ID,
                    request_id=request_id,
                    reviewer_id=operator,
                )
                return _serialize_operator_request(retried)
            return {**_serialize_operator_request(current), "already_approved": True}
        updated = await access_request_service.approve_request(
            org_id=settings.PUBLIC_CTA_ORG_ID,
            request_id=request_id,
            decision=AccessRequestReviewDecision(admin_notes="Approved via Command Center"),
            reviewer_id=operator,
        )
        return _serialize_operator_request(updated)
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.post("/operator/access-requests/{request_id}/reject")
async def operator_reject_access_request(
    request_id: str,
    operator: str = Depends(_require_operator),
):
    try:
        current = await access_request_service.get_request(org_id=settings.PUBLIC_CTA_ORG_ID, request_id=request_id)
        if current.get("status") == AccessRequestStatus.REJECTED.value:
            return {**_serialize_operator_request(current), "already_rejected": True}
        updated = await access_request_service.reject_request(
            org_id=settings.PUBLIC_CTA_ORG_ID,
            request_id=request_id,
            decision=AccessRequestRejectDecision(rejection_reason="Rejected via Command Center"),
            reviewer_id=operator,
        )
        return _serialize_operator_request(updated)
    except AccessRequestNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except AccessRequestInvalidTransitionError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.get("/operator/notifications")
async def operator_list_notifications(
    _operator: str = Depends(_require_operator),
):
    return await access_request_service.list_operator_notifications(org_id=settings.PUBLIC_CTA_ORG_ID)


@router.post("/operator/notifications/read-all")
async def operator_mark_all_notifications_read(
    operator: str = Depends(_require_operator),
):
    return await access_request_service.mark_all_operator_notifications_read(
        org_id=settings.PUBLIC_CTA_ORG_ID, actor_id=operator
    )


@router.post("/operator/notifications/{request_id}/read")
async def operator_mark_notification_read(
    request_id: str,
    operator: str = Depends(_require_operator),
):
    return await access_request_service.mark_operator_notification_read(
        org_id=settings.PUBLIC_CTA_ORG_ID, request_id=request_id, actor_id=operator
    )
