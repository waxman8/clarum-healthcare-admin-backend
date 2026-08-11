from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import traceback

logger = logging.getLogger("app.startup")

from app.routers import auth, members, providers, authorisations, claims, dashboard, schemes, users, audit_log
from app.routers import billing, chronic, disputes, reports, reference, plan_config, underwriting
from app.routers import trustee, principal_officer, administrator_accredited
from app.routers import managed_care_organisation_mco, external_auditor, statutory_actuary
from app.routers import compliance_officer, information_officer_popia
from app.routers import employer_group, brokerage_fsp, broker_representative
from app.routers import broker_commission_scale, broker_appointment_allocation
from app.routers import member_employer_history
from app.routers import recovery_cases
from app.routers import beneficiary_nomination
from app.routers import member_portal
# Import all models so SQLAlchemy Base.metadata and Alembic see every table
from app.models import auth as auth_models  # noqa: F401
from app.models import members as member_models  # noqa: F401
from app.models import claims as claim_models  # noqa: F401
from app.models import providers as provider_models  # noqa: F401
from app.models import reference as reference_models  # noqa: F401
from app.models import billing as billing_models  # noqa: F401
from app.models import underwriting as underwriting_models  # noqa: F401
from app.models import scheme_governance as scheme_governance_models  # noqa: F401
from app.models import employers as employer_models  # noqa: F401
from app.models import intermediaries as intermediary_models  # noqa: F401
from app.models import recovery as recovery_models  # noqa: F401

def run_migrations():
    """Run Alembic migrations before the API starts accepting requests."""
    import os
    import subprocess
    import sys
    print("\n" + "="*50)
    print("STARTUP: DATABASE MIGRATION CHECK")
    print("="*50)
    
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ini_path = os.path.join(base_dir, "alembic.ini")
        print("Running migrations (if necessary)...")
        # Alembic's environment cannot safely share Uvicorn's running event
        # loop (or its worker thread).  A separate process has no active loop
        # and works consistently for both SQLite and async PostgreSQL URLs.
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", ini_path, "upgrade", "head"],
            cwd=base_dir,
            check=True,
        )
        print("DATABASE MIGRATION PROCESS COMPLETE")
            
    except Exception as e:
        print("\n" + "!"*50)
        print("DATABASE MIGRATION FAILED!")
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        print("!"*50 + "\n")
        # In a development/local environment, we might want to continue
        # even if migrations fail to allow the app to serve requests (and show errors)
        # but for now we follow the existing pattern of raising to fail startup
        raise e
    finally:
        print("="*50 + "\n")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Alembic's SQLite migration context is thread-bound.  Running it in an
    # executor leaves startup waiting indefinitely, which makes the frontend
    # proxy return 502.  The migration check is short and must finish before
    # the API accepts requests, so run it in this startup context.
    run_migrations()
    yield


app = FastAPI(
    title="SA Healthcare Administration Platform",
    description="SA Medical Scheme Administration System",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Log the full traceback to stdout so it appears in server logs
    logger.error(f"Unhandled Exception: {str(exc)}")
    logger.error(traceback.format_exc())
    
    return JSONResponse(
        status_code=500,
        content={
            "code": "INTERNAL_SERVER_ERROR",
            "message": str(exc),
            "details": traceback.format_exc() if app.debug else None,
        },
    )


app.include_router(auth.router)
app.include_router(members.router)
app.include_router(providers.router)
app.include_router(authorisations.router)
app.include_router(claims.router)
app.include_router(dashboard.router)
app.include_router(schemes.router)
app.include_router(users.router)
app.include_router(billing.router)
app.include_router(chronic.router)
app.include_router(disputes.router)
app.include_router(reports.router)
app.include_router(reference.router)
app.include_router(plan_config.router)
app.include_router(underwriting.router)
# Week-1 sprint: Scheme Governance entities
app.include_router(trustee.router)
app.include_router(principal_officer.router)
app.include_router(administrator_accredited.router)
app.include_router(managed_care_organisation_mco.router)
app.include_router(external_auditor.router)
app.include_router(statutory_actuary.router)
app.include_router(compliance_officer.router)
app.include_router(information_officer_popia.router)
# Week-1 sprint: Employer + Intermediaries entities
app.include_router(employer_group.router)
app.include_router(brokerage_fsp.router)
app.include_router(broker_representative.router)
app.include_router(broker_commission_scale.router)
app.include_router(broker_appointment_allocation.router)
# Member-Employer link table
app.include_router(member_employer_history.router)
app.include_router(recovery_cases.router)
app.include_router(beneficiary_nomination.router)
app.include_router(audit_log.router)
app.include_router(member_portal.router)


@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "SA Healthcare Admin API"}


@app.get("/")
async def root():
    return {"message": "SA Healthcare Administration Platform API", "docs": "/docs"}
