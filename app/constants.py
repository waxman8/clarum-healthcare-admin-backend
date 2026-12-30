"""
Central constants for the healthcare-admin platform.

All role strings, status values, benefit buckets, and member types live here.
Never use bare string literals for these in routers, services, or seeds.
"""


# ---------------------------------------------------------------------------
# User roles
# ---------------------------------------------------------------------------
class Role:
    SUPER_ADMIN = "super_admin"
    SCHEME_ADMIN = "scheme_admin"
    CLAIMS_PROCESSOR = "claims_processor"
    AUTHORISATION_OFFICER = "authorisation_officer"
    FINANCE_OFFICER = "finance_officer"
    FINANCE_ADMIN = "finance_admin"
    CALL_CENTRE_AGENT = "call_centre_agent"
    INFO_OFFICER = "information_officer"

    ALL = [
        SUPER_ADMIN,
        SCHEME_ADMIN,
        CLAIMS_PROCESSOR,
        AUTHORISATION_OFFICER,
        FINANCE_OFFICER,
        CALL_CENTRE_AGENT,
        INFO_OFFICER,
    ]

    # Common permission groups
    CAN_ADJUDICATE = [SUPER_ADMIN, SCHEME_ADMIN, CLAIMS_PROCESSOR]
    CAN_APPROVE_AUTH = [SUPER_ADMIN, SCHEME_ADMIN, AUTHORISATION_OFFICER]
    CAN_DECIDE_CHRONIC = [SUPER_ADMIN, SCHEME_ADMIN, CLAIMS_PROCESSOR]
    CAN_RESOLVE_DISPUTE = [SUPER_ADMIN, SCHEME_ADMIN]
    CAN_CHANGE_THEME = [SUPER_ADMIN, SCHEME_ADMIN]
    CAN_OVERRIDE_CLAIM = [SUPER_ADMIN, SCHEME_ADMIN]
    CAN_MANAGE_USERS = [SUPER_ADMIN]
    CAN_MANAGE_RECOVERY_CASES = [SUPER_ADMIN, SCHEME_ADMIN, CLAIMS_PROCESSOR, FINANCE_OFFICER]
    CAN_VIEW_AUDIT_LOG = [SUPER_ADMIN, SCHEME_ADMIN]
    CAN_RECORD_CONSENT = [SUPER_ADMIN, SCHEME_ADMIN, CALL_CENTRE_AGENT, INFO_OFFICER]
    CAN_MANAGE_NOMINEES = [SUPER_ADMIN, SCHEME_ADMIN, CALL_CENTRE_AGENT]
    CAN_HOLD_CLAIM = [SUPER_ADMIN, SCHEME_ADMIN, CLAIMS_PROCESSOR]
    CAN_PROPOSE_EX_GRATIA = [CLAIMS_PROCESSOR, SUPER_ADMIN]
    CAN_APPROVE_EX_GRATIA = [SCHEME_ADMIN, SUPER_ADMIN]


# ---------------------------------------------------------------------------
# Relationship types
# ---------------------------------------------------------------------------
class Relationship:
    SPOUSE = "SPOUSE"
    CHILD = "CHILD"
    PARENT = "PARENT"
    SIBLING = "SIBLING"
    OTHER = "OTHER"

    ALL = [SPOUSE, CHILD, PARENT, SIBLING, OTHER]
    

# ---------------------------------------------------------------------------
# User statuses
# ---------------------------------------------------------------------------
class UserStatus:
    ACTIVE = "active"
    DEACTIVATED = "deactivated"


# ---------------------------------------------------------------------------
# Member statuses
# ---------------------------------------------------------------------------
class MemberStatus:
    ACTIVE = "active"
    PENDING = "pending"
    SUSPENDED = "suspended"
    LAPSED = "lapsed"
    CANCELLED = "cancelled"

    ALL = [ACTIVE, PENDING, SUSPENDED, LAPSED, CANCELLED]


# ---------------------------------------------------------------------------
# Member communication preferences
# ---------------------------------------------------------------------------
class CommunicationChannel:
    SMS = "SMS"
    EMAIL = "EMAIL"
    POST = "POST"

    ALL = [SMS, EMAIL, POST]


class CommunicationCategory:
    BILLING = "BILLING"
    WELLNESS = "WELLNESS"
    GENERAL = "GENERAL"

    ALL = [BILLING, WELLNESS, GENERAL]


# ---------------------------------------------------------------------------
# Claim statuses
# ---------------------------------------------------------------------------
class ClaimStatus:
    RECEIVED = "received"
    IN_ADJUDICATION = "in_adjudication"
    APPROVED = "approved"
    REJECTED = "rejected"
    PARTIAL = "partial"
    PAID = "paid"
    HOLD = "hold"


class ClaimSource:
    API_MANUAL = "API_MANUAL"
    MEMBER_SUBMISSION = "MEMBER_SUBMISSION"
    SWITCH_BATCH = "SWITCH_BATCH"
    SEED = "SEED"

    ALL = [API_MANUAL, MEMBER_SUBMISSION, SWITCH_BATCH, SEED]


class ClaimHoldReason:
    DUPLICATE_SUSPECTED = "DUPLICATE_SUSPECTED"
    MISSING_DOCS = "MISSING_DOCS"
    CLINICAL_REVIEW = "CLINICAL_REVIEW"
    FRAUD_SUSPECTED = "FRAUD_SUSPECTED"
    PROVIDER_DISPUTE = "PROVIDER_DISPUTE"
    OTHER = "OTHER"

    ALL = [DUPLICATE_SUSPECTED, MISSING_DOCS, CLINICAL_REVIEW, FRAUD_SUSPECTED, PROVIDER_DISPUTE, OTHER]


class ClaimHoldResolution:
    PROCEED = "PROCEED"
    REJECT = "REJECT"

    ALL = [PROCEED, REJECT]
    REJECTION_CODE = "HOLD_REJECT"
    EX_GRATIA = "EX_GRATIA"


class DuplicateStatus:
    OK = "OK"
    SUSPECT = "SUSPECT"
    DUPLICATE = "DUPLICATE"

    LOOKBACK_DAYS = 90
    RULE_CODE = "DUP001"


class RulesEngineStage:
    ADMIN = "ADMIN"
    INDUSTRY = "INDUSTRY"
    PMB = "PMB"
    CLINICAL = "CLINICAL"
    SCHEME = "SCHEME"
    PMB_OVERRIDE = "PMB_OVERRIDE"
    RATE_CALC = "RATE_CALC"

    ORDER = [ADMIN, INDUSTRY, PMB, CLINICAL, SCHEME, PMB_OVERRIDE, RATE_CALC]


class TraceStatus:
    PASS = "pass"
    PARTIAL = "partial"
    REJECT = "reject"
    SKIPPED = "skipped"


class ExGratiaStatus:
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PAID = "PAID"

    ALL = [PROPOSED, APPROVED, REJECTED, PAID]
    GRANTED = [APPROVED, PAID]


class ExGratiaCap:
    DEFAULT_CENTS = 5000000  # R50,000 per claim
    MAX_CENTS = 1000000000
    TARIFF_CODE = "EXGRATIA"


class RecoveryType:
    COB = "COB"
    RAF = "RAF"
    COIDA = "COIDA"

    ALL = [COB, RAF, COIDA]


class RecoveryStatus:
    IDENTIFIED = "IDENTIFIED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    DECLINED = "DECLINED"
    WRITTEN_OFF = "WRITTEN_OFF"

    TERMINAL = [RECEIVED, DECLINED, WRITTEN_OFF]


# ---------------------------------------------------------------------------
# Authorisation statuses
# ---------------------------------------------------------------------------
class AuthStatus:
    PENDING = "pending"
    APPROVED = "approved"
    DECLINED = "declined"
    EXPIRED = "expired"


class PasswordResetTokenStatus:
    PENDING = "pending"
    USED = "used"
    EXPIRED = "expired"


# ---------------------------------------------------------------------------
# Chronic registration statuses  (UPPERCASE — CDL domain convention)
# ---------------------------------------------------------------------------
class ChronicStatus:
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"
    EXPIRED = "EXPIRED"


# ---------------------------------------------------------------------------
# Dispute statuses  (UPPERCASE — matches CMS reporting convention)
# ---------------------------------------------------------------------------
class DisputeStatus:
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    UPHELD = "UPHELD"
    DISMISSED = "DISMISSED"
    ESCALATED_TO_CMS = "ESCALATED_TO_CMS"

    OPEN_STATUSES = [OPEN, UNDER_REVIEW]
    VALID_RESOLUTIONS = [UPHELD, DISMISSED, ESCALATED_TO_CMS]


# ---------------------------------------------------------------------------
# Benefit buckets
# ---------------------------------------------------------------------------
class BenefitBucket:
    HOSPITAL = "HOSPITAL"
    DAY_TO_DAY = "DAY_TO_DAY"
    SAVINGS = "SAVINGS"
    CHRONIC = "CHRONIC"
    ONCOLOGY = "ONCOLOGY"
    WELLNESS = "WELLNESS"
    PMB_RISK = "PMB_RISK"
    MEMBER_LIABILITY = "MEMBER_LIABILITY"
    EX_GRATIA_POOL = "EX_GRATIA_POOL"

    # Buckets that decrement benefit_balance (not funded from risk/member pocket)
    TRACKED = [HOSPITAL, DAY_TO_DAY, SAVINGS, CHRONIC, ONCOLOGY, WELLNESS]
    NOT_DECREMENTED = [PMB_RISK, MEMBER_LIABILITY, EX_GRATIA_POOL]


# ---------------------------------------------------------------------------
# Contribution member types
# ---------------------------------------------------------------------------
class MemberType:
    PRINCIPAL = "PRINCIPAL"
    ADULT_DEPENDANT = "ADULT_DEPENDANT"
    CHILD = "CHILD"
    CHILD_FREE = "CHILD_FREE"  # informational row — children beyond 3-child cap


# ---------------------------------------------------------------------------
# Adjudication pipeline internal statuses
# ---------------------------------------------------------------------------
class PipelineStatus:
    PENDING = "PENDING"
    PASS = "PASS"
    FAIL = "FAIL"
    FLAG = "FLAG"
    INFO = "INFO"
    OVERRIDE = "OVERRIDE"

    ACTIVE = [PENDING, FLAG]   # lines still being evaluated
    TERMINAL = [PASS, FAIL]    # lines with a final outcome


# ---------------------------------------------------------------------------
# Plan day-to-day types
# ---------------------------------------------------------------------------
class DayToDayType:
    LIMIT = "LIMIT"
    SAVINGS = "SAVINGS"
    NONE = "NONE"


# ---------------------------------------------------------------------------
# Hospital network types
# ---------------------------------------------------------------------------
class HospitalNetwork:
    OPEN = "OPEN"
    PRIME = "PRIME"
    COMPACT = "COMPACT"


# ---------------------------------------------------------------------------
# Copayment types
# ---------------------------------------------------------------------------
class CopaymentType:
    PERCENTAGE = "PERCENTAGE"
    RAND_AMOUNT = "RAND_AMOUNT"


# ---------------------------------------------------------------------------
# Audit actions
# ---------------------------------------------------------------------------
class AuditAction:
    CREATE = "CREATE"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    TRANSITION = "TRANSITION"
    LOGIN = "LOGIN"
    LOGOUT = "LOGOUT"
    
    # Specialized actions
    ROLE_CHANGE = "ROLE_CHANGE"
    ACTIVATE = "ACTIVATE"
    DEACTIVATE = "DEACTIVATE"
    NAME_CHANGE = "NAME_CHANGE"
    RESET = "RESET"
    ADJUDICATE = "ADJUDICATE"
    OVERRIDE = "OVERRIDE"
    RESOLVE = "RESOLVE"
    DECIDE = "DECIDE"
    HOLD = "HOLD"
    RELEASE = "RELEASE"
    EX_GRATIA_PROPOSE = "EX_GRATIA_PROPOSE"
    EX_GRATIA_APPROVE = "EX_GRATIA_APPROVE"
    EX_GRATIA_REJECT = "EX_GRATIA_REJECT"

    ALL = [
        CREATE, UPDATE, DELETE, TRANSITION, LOGIN, LOGOUT,
        ROLE_CHANGE, ACTIVATE, DEACTIVATE, NAME_CHANGE, RESET,
        ADJUDICATE, OVERRIDE, RESOLVE, DECIDE, HOLD, RELEASE,
        EX_GRATIA_PROPOSE, EX_GRATIA_APPROVE, EX_GRATIA_REJECT
    ]
# MFA audit actions
# ---------------------------------------------------------------------------
class MfaAuditAction:
    ENABLED = "mfa_enabled"
    DISABLED = "mfa_disabled"
    CODES_REGENERATED = "mfa_recovery_codes_regenerated"
    CHALLENGE_FAILED = "mfa_challenge_failed"
    CHALLENGE_SUCCESS = "mfa_challenge_success"
    LOCKED_OUT = "mfa_locked_out"
