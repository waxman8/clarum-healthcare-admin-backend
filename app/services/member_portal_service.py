import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import create_access_token
from app.config import settings
from app.constants import AuditAction, PortalTokenStatus, Role
from app.integrations.contracts import MessagingGateway
from app.integrations.registry import get
from app.models.auth import AuditLog, MemberPortalToken
from app.models.members import Member


class MemberPortalService:
    @staticmethod
    async def request_magic_link(
        db: AsyncSession,
        email: str,
        ip_address: Optional[str] = None,
    ) -> dict:
        clean_email = email.strip().lower()
        stmt = select(Member).where(Member.email == clean_email)
        result = await db.execute(stmt)
        members = result.scalars().all()

        # Find active member matching email
        member = next((m for m in members if m.status not in ["cancelled", "terminated"]), None)

        response = {
            "message": "If that email address is registered, a magic link has been sent.",
            "status": "success",
        }

        if member:
            raw_token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)

            portal_token = MemberPortalToken(
                member_id=member.id,
                email=clean_email,
                token_hash=token_hash,
                status=PortalTokenStatus.PENDING,
                expires_at=expires_at,
                ip_address=ip_address,
            )
            db.add(portal_token)
            await db.commit()

            messaging = get(MessagingGateway)
            subject = "Your Clarum Member Portal Login Link"
            body_html = (
                f"<p>Hello {member.first_name},</p>"
                f"<p>Your magic link token for the Clarum Member Portal is:</p>"
                f"<p><strong>{raw_token}</strong></p>"
                f"<p>Or visit: <a href=\"http://localhost:5173/portal/login?token={raw_token}\">http://localhost:5173/portal/login?token={raw_token}</a></p>"
            )
            body_text = (
                f"Hello {member.first_name},\n\n"
                f"Your magic link token for the Clarum Member Portal is:\n{raw_token}\n\n"
                f"Login Link: http://localhost:5173/portal/login?token={raw_token}"
            )
            messaging.send_email(
                to=member.email,
                subject=subject,
                body_html=body_html,
                body_text=body_text,
            )

            # The local mock gateway does not deliver real mail. Returning the
            # token only for a SQLite development database keeps that workflow
            # usable without exposing credentials in shared environments.
            if settings.expose_dev_magic_link_token:
                response["dev_token"] = raw_token

        # Always return uniform response to avoid leaking registered emails
        return response

    @staticmethod
    async def verify_magic_link(
        db: AsyncSession,
        token: str,
        ip_address: Optional[str] = None,
    ) -> dict:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        stmt = select(MemberPortalToken).where(MemberPortalToken.token_hash == token_hash)
        result = await db.execute(stmt)
        portal_token = result.scalar_one_or_none()

        if not portal_token or portal_token.status != PortalTokenStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired magic link token",
            )

        now = datetime.now(timezone.utc)
        expires_at = portal_token.expires_at
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if expires_at < now:
            portal_token.status = PortalTokenStatus.EXPIRED
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Magic link token has expired",
            )

        # Mark token used
        portal_token.status = PortalTokenStatus.USED
        portal_token.used_at = now

        # Get Member
        member_stmt = select(Member).where(Member.id == portal_token.member_id)
        member_result = await db.execute(member_stmt)
        member = member_result.scalar_one_or_none()

        if not member or member.status in ["cancelled", "terminated"]:
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Member account is inactive or not found",
            )

        # Write audit log
        audit_entry = AuditLog(
            scheme_id=member.scheme_id,
            user_id=None,
            entity_type="MemberPortal",
            entity_id=member.id,
            action=AuditAction.LOGIN,
            user_role=Role.MEMBER,
            ip_address=ip_address,
            reason="Member portal login via magic link",
        )
        db.add(audit_entry)
        await db.commit()

        # Generate JWT with aud="portal"
        access_token = create_access_token(
            data={
                "sub": f"member_{member.id}",
                "member_id": member.id,
                "scheme_id": member.scheme_id,
                "role": Role.MEMBER,
                "aud": "portal",
            }
        )

        return {
            "access_token": access_token,
            "token_type": "bearer",
            "member_id": member.id,
            "scheme_id": member.scheme_id,
        }
