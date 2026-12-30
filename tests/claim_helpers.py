"""Shared helpers for claim workflow tests."""
from datetime import date

from app.auth.security import create_access_token
from app.constants import ClaimStatus, Role
from app.models.auth import User
from app.models.claims import Claim, ClaimLine

_seq = 0


async def make_claim(db, member, provider, *, status=ClaimStatus.RECEIVED, tariffs=("0190",),
                     service_date=date(2026, 3, 1), received=None, icd10=None, billed=50000, scheme_id=None):
    global _seq
    _seq += 1
    claim = Claim(
        claim_number=f"TST-{_seq:06d}",
        scheme_id=scheme_id or member.scheme_id,
        member_id=member.id,
        provider_id=provider.id,
        date_of_service_from=service_date,
        date_of_service_to=service_date,
        date_received=received or date.today(),
        claim_type="medical",
        status=status,
        total_billed=billed * len(tariffs),
    )
    db.add(claim)
    await db.flush()
    for code in tariffs:
        db.add(ClaimLine(claim_id=claim.id, tariff_code=code, icd10_code=icd10, billed_amount=billed, quantity=1))
    await db.commit()
    return claim


async def make_user_headers(db, scheme_id, role=Role.SCHEME_ADMIN, email="other@test.co.za"):
    user = User(email=email, full_name="Other User", hashed_password="x", role=role, scheme_id=scheme_id, is_active=True)
    db.add(user)
    await db.commit()
    token = create_access_token({"sub": str(user.id), "scheme_id": scheme_id})
    return {"Authorization": f"Bearer {token}"}
