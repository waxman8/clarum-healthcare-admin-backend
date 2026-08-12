from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.auth.security import create_access_token
from app.constants import Role
from app.integrations.contracts import MessagingGateway
from app.integrations.mocks import MockMessagingGateway
from app.integrations.registry import get
from app.models.auth import AuditLog
from app.models.claims import Claim, ClaimLine
from app.models.members import BenefitLimit, Member


@pytest.mark.asyncio
async def test_request_magic_link_success(client: AsyncClient, db_session, seed_member: Member):
    seed_member.email = "jane.doe@example.com"
    await db_session.commit()

    messaging = get(MessagingGateway)
    messaging.email_log.clear()

    response = await client.post(
        "/api/v1/portal/auth/login",
        json={"email": seed_member.email},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert len(messaging.email_log) == 1
    to_email, subject, body_html, body_text = messaging.email_log[0]
    assert to_email == seed_member.email
    assert "Your Clarum Member Portal Login Link" in subject


@pytest.mark.asyncio
async def test_request_magic_link_unknown_email(client: AsyncClient):
    messaging = get(MessagingGateway)
    messaging.email_log.clear()

    response = await client.post(
        "/api/v1/portal/auth/login",
        json={"email": "nonexistent_member@example.com"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    assert len(messaging.email_log) == 0


@pytest.mark.asyncio
async def test_verify_magic_link_flow(client: AsyncClient, db_session, seed_member: Member):
    seed_member.email = "jane.doe@example.com"
    await db_session.commit()

    messaging = get(MessagingGateway)
    messaging.email_log.clear()

    # Request magic link
    await client.post(
        "/api/v1/portal/auth/login",
        json={"email": seed_member.email},
    )
    assert len(messaging.email_log) == 1
    body_text = messaging.email_log[0][3]

    # Extract token
    token = body_text.split("Your magic link token for the Clarum Member Portal is:\n")[1].split("\n")[0].strip()

    # Verify magic link
    verify_res = await client.post(
        "/api/v1/portal/auth/verify",
        json={"token": token},
    )
    assert verify_res.status_code == 200
    verify_data = verify_res.json()
    assert "access_token" in verify_data
    assert verify_data["member_id"] == seed_member.id

    # Check audit log
    audit_res = await db_session.execute(
        select(AuditLog).where(AuditLog.entity_type == "MemberPortal", AuditLog.entity_id == seed_member.id)
    )
    audit = audit_res.scalar_one_or_none()
    assert audit is not None
    assert audit.action == "LOGIN"

    # Attempt second verification with same token (should fail as USED)
    second_res = await client.post(
        "/api/v1/portal/auth/verify",
        json={"token": token},
    )
    assert second_res.status_code == 400


@pytest.mark.asyncio
async def test_portal_auth_isolation(
    client: AsyncClient,
    seed_member: Member,
    seed_scheme_admin_user,
    scheme_admin_headers,
):
    # Member portal JWT
    portal_token = create_access_token(
        data={
            "sub": f"member_{seed_member.id}",
            "member_id": seed_member.id,
            "scheme_id": seed_member.scheme_id,
            "role": Role.MEMBER,
            "aud": "portal",
        }
    )
    portal_headers = {"Authorization": f"Bearer {portal_token}"}

    # 1. Admin JWT cannot access member portal endpoints
    admin_portal_access = await client.get("/api/v1/portal/me", headers=scheme_admin_headers)
    assert admin_portal_access.status_code == 401

    # 2. Member portal JWT cannot access admin endpoints
    member_admin_access = await client.get("/api/v1/members", headers=portal_headers)
    assert member_admin_access.status_code == 401


@pytest.mark.asyncio
async def test_get_portal_profile(client: AsyncClient, seed_member: Member):
    portal_token = create_access_token(
        data={
            "sub": f"member_{seed_member.id}",
            "member_id": seed_member.id,
            "scheme_id": seed_member.scheme_id,
            "role": Role.MEMBER,
            "aud": "portal",
        }
    )
    headers = {"Authorization": f"Bearer {portal_token}"}

    response = await client.get("/api/v1/portal/me", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == seed_member.id
    assert data["membership_number"] == seed_member.membership_number
    assert "*" in data["masked_id_number"]


@pytest.mark.asyncio
async def test_get_portal_benefits_and_claims(
    client: AsyncClient,
    db_session,
    seed_member: Member,
    seed_plan,
    seed_provider,
):
    # Add benefit limit
    limit = BenefitLimit(
        plan_option_id=seed_plan.id,
        benefit_category="DAY_TO_DAY",
        limit_type="RAND_AMOUNT",
        limit_value=500000,
        applied_value=120000,
        benefit_year=2026,
    )
    db_session.add(limit)
    claim = Claim(
        claim_number="PORTAL-CLAIM-001",
        scheme_id=seed_member.scheme_id,
        member_id=seed_member.id,
        provider_id=seed_provider.id,
        date_of_service_from=date(2026, 2, 1),
        date_of_service_to=date(2026, 2, 1),
        date_received=date(2026, 2, 2),
        claim_type="medical",
        status="approved",
        total_billed=12_500,
        total_approved=10_000,
        total_member_liability=2_500,
        total_scheme_liability=10_000,
    )
    db_session.add(claim)
    await db_session.commit()
    db_session.add(ClaimLine(
        claim_id=claim.id,
        tariff_code="0190",
        billed_amount=12_500,
        approved_amount=10_000,
    ))
    await db_session.commit()

    portal_token = create_access_token(
        data={
            "sub": f"member_{seed_member.id}",
            "member_id": seed_member.id,
            "scheme_id": seed_member.scheme_id,
            "role": Role.MEMBER,
            "aud": "portal",
        }
    )
    headers = {"Authorization": f"Bearer {portal_token}"}

    # Fetch benefits
    benefits_res = await client.get("/api/v1/portal/benefits", headers=headers)
    assert benefits_res.status_code == 200
    b_data = benefits_res.json()
    assert len(b_data) >= 1
    assert b_data[0]["category"] == "DAY_TO_DAY"
    assert b_data[0]["remaining_value"] == 380000

    # Fetch claims
    claims_res = await client.get("/api/v1/portal/claims", headers=headers)
    assert claims_res.status_code == 200
    c_data = claims_res.json()
    assert len(c_data) == 1
    assert c_data[0]["claim_number"] == "PORTAL-CLAIM-001"
    assert c_data[0]["service_date"] == "2026-02-01"
    assert c_data[0]["total_billed_cents"] == 12_500
    assert c_data[0]["lines"][0]["approved_cents"] == 10_000
    assert c_data[0]["provider_name"] == seed_provider.trading_name


@pytest.mark.asyncio
async def test_get_portal_theme(client: AsyncClient, seed_member: Member):
    portal_token = create_access_token(
        data={
            "sub": f"member_{seed_member.id}",
            "member_id": seed_member.id,
            "scheme_id": seed_member.scheme_id,
            "role": Role.MEMBER,
            "aud": "portal",
        }
    )
    headers = {"Authorization": f"Bearer {portal_token}"}

    response = await client.get("/api/v1/portal/theme", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "palette" in data
    assert data["scheme_id"] == seed_member.scheme_id
