import base64
import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Mapping

from mailer.domain.account import (
    ACCOUNT_BLOCKED_SECRET_NAME,
    ACCOUNT_DETAIL_SECRET_NAME,
    ACCOUNT_PENDING_SECRET_NAME,
    ACCOUNT_PROFILE_B_SECRET_NAME,
    ACCOUNT_PROFILE_SECRET_NAME,
    ACCOUNT_PROOF_SECRET_NAME,
    ACCOUNT_TOKEN_SECRET_NAME,
    LICENSE_PUBLIC_KEY_SECRET_NAME,
    LICENSE_TOKEN_SECRET_NAME,
    AccountGrant,
    AccountProfile,
    AccountStatus,
    DomainProof,
    GateKind,
    GateState,
)
from mailer.domain.errors import Err
from mailer.domain.ports import LicenseTokenVerifier
from mailer.domain.user_config import SecretName

PROFILE_CHUNK = 400


@dataclass(frozen=True)
class StoredAccount:
    profile: AccountProfile | None = None
    account_token: str = field(default="", repr=False)
    proof: DomainProof | None = None
    license_token: str = field(default="", repr=False)
    public_key: bytes = field(default=b"", repr=False)
    blocked_reason: str = ""
    pending_account_id: int = 0
    pending_email: str = ""
    last_detail: str = ""
    identity_check_available: bool = False
    documents_required: bool = False


def stored_secret_values(stored: StoredAccount) -> dict[SecretName, str]:
    profile_blob = encode_blob(profile_json(stored.profile))
    values: dict[SecretName, str] = {}
    put(values, ACCOUNT_PROFILE_SECRET_NAME, profile_blob[:PROFILE_CHUNK])
    put(values, ACCOUNT_PROFILE_B_SECRET_NAME, profile_blob[PROFILE_CHUNK:])
    put(values, ACCOUNT_TOKEN_SECRET_NAME, stored.account_token)
    put(values, ACCOUNT_PROOF_SECRET_NAME, encode_blob(proof_json(stored.proof)))
    put(values, LICENSE_TOKEN_SECRET_NAME, stored.license_token)
    put(values, LICENSE_PUBLIC_KEY_SECRET_NAME, encode_base64(stored.public_key))
    put(values, ACCOUNT_BLOCKED_SECRET_NAME, encode_blob(stored.blocked_reason))
    put(values, ACCOUNT_PENDING_SECRET_NAME, encode_blob(pending_json(stored)))
    put(values, ACCOUNT_DETAIL_SECRET_NAME, encode_blob(stored.last_detail))
    return values


def put(values: dict[SecretName, str], name: SecretName, value: str) -> None:
    if value:
        values[name] = value


def stored_from_secret_values(
    values: Mapping[SecretName, str],
) -> StoredAccount | None:
    if not values:
        return None
    profile_blob = values.get(ACCOUNT_PROFILE_SECRET_NAME, "") + values.get(
        ACCOUNT_PROFILE_B_SECRET_NAME, ""
    )
    profile = profile_from(decode_blob(profile_blob))
    if profile_blob and profile is None:
        return None
    pending = decode_blob(values.get(ACCOUNT_PENDING_SECRET_NAME, ""))
    return StoredAccount(
        profile=profile,
        account_token=values.get(ACCOUNT_TOKEN_SECRET_NAME, ""),
        proof=proof_from(decode_blob(values.get(ACCOUNT_PROOF_SECRET_NAME, ""))),
        license_token=values.get(LICENSE_TOKEN_SECRET_NAME, ""),
        public_key=decode_base64(values.get(LICENSE_PUBLIC_KEY_SECRET_NAME, "")),
        blocked_reason=decode_text(values.get(ACCOUNT_BLOCKED_SECRET_NAME, "")),
        pending_account_id=int_value(pending, "id"),
        pending_email=text_value(pending, "email"),
        last_detail=decode_text(values.get(ACCOUNT_DETAIL_SECRET_NAME, "")),
        identity_check_available=bool_value(pending, "identity"),
        documents_required=bool_value(pending, "documents"),
    )


def profile_json(profile: AccountProfile | None) -> dict[str, object] | None:
    if profile is None:
        return None
    return {
        "id": profile.account_id,
        "business": profile.business_name[:120],
        "email": profile.business_email,
        "domain": profile.sending_domain,
        "status": profile.status.value,
        "email_verified": profile.email_verified,
        "domain_verified": profile.domain_verified,
    }


def proof_json(proof: DomainProof | None) -> dict[str, object] | None:
    if proof is None:
        return None
    return {"txt_name": proof.txt_name, "txt_value": proof.txt_value}


def pending_json(stored: StoredAccount) -> dict[str, object] | None:
    if stored.pending_account_id <= 0 and not stored.pending_email:
        return None
    return {
        "id": stored.pending_account_id,
        "email": stored.pending_email,
        "identity": stored.identity_check_available,
        "documents": stored.documents_required,
    }


def profile_from(value: dict[str, object]) -> AccountProfile | None:
    if not value:
        return None
    try:
        status = AccountStatus(text_value(value, "status"))
    except (ValueError, RecursionError):
        return None
    account_id = int_value(value, "id")
    if account_id <= 0:
        return None
    return AccountProfile(
        account_id=account_id,
        name="",
        business_name=text_value(value, "business"),
        business_email=text_value(value, "email"),
        sending_domain=text_value(value, "domain"),
        status=status,
        email_verified=bool_value(value, "email_verified"),
        domain_verified=bool_value(value, "domain_verified"),
        decision_reason="",
    )


def proof_from(value: dict[str, object]) -> DomainProof | None:
    txt_name = text_value(value, "txt_name")
    txt_value = text_value(value, "txt_value")
    if not txt_name or not txt_value:
        return None
    return DomainProof(txt_name, txt_value)


def text_value(parsed: dict[str, object], name: str) -> str:
    value = parsed.get(name)
    return value if isinstance(value, str) else ""


def int_value(parsed: dict[str, object], name: str) -> int:
    value = parsed.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def bool_value(parsed: dict[str, object], name: str) -> bool:
    return parsed.get(name) is True


def encode_blob(value: object) -> str:
    if value is None or value == "":
        return ""
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    return encode_base64(raw)


def decode_blob(text: str) -> dict[str, object]:
    if not text:
        return {}
    try:
        parsed: object = json.loads(decode_base64(text))
    except (ValueError, RecursionError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def decode_text(text: str) -> str:
    if not text:
        return ""
    try:
        parsed: object = json.loads(decode_base64(text))
    except (ValueError, RecursionError):
        return ""
    return parsed if isinstance(parsed, str) else ""


def encode_base64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_base64(text: str) -> bytes:
    if not text:
        return b""
    try:
        padding = "=" * (-len(text) % 4)
        return base64.urlsafe_b64decode(text + padding)
    except (ValueError, RecursionError):
        return b""


def gate_state_for(
    stored: StoredAccount, verifier: LicenseTokenVerifier, now: datetime
) -> GateState:
    profile = stored.profile
    if profile is None:
        return GateState(GateKind.NOT_SIGNED_IN, detail=stored.last_detail)
    if stored.blocked_reason == "license_revoked":
        return GateState(GateKind.REVOKED, profile, detail="license_revoked")
    kind = kind_for_status(profile.status)
    if kind is not None:
        return GateState(kind, profile, detail=stored.last_detail)
    return approved_state(stored, profile, verifier, now)


def approved_state(
    stored: StoredAccount,
    profile: AccountProfile,
    verifier: LicenseTokenVerifier,
    now: datetime,
) -> GateState:
    if not stored.license_token or not stored.public_key:
        if stored.last_detail == "activation_notice_pending":
            return GateState(
                GateKind.PENDING_REVIEW, profile, detail=stored.last_detail
            )
        return GateState(GateKind.NO_LICENSE, profile, detail=stored.last_detail)
    checked = verifier.verify(stored.public_key, stored.license_token, now)
    if isinstance(checked, Err):
        kind = (
            GateKind.EXPIRED if checked.error == "license_expired" else GateKind.INVALID
        )
        return GateState(kind, profile, detail=checked.error)
    claims = checked.value
    if claims.account_id != profile.account_id:
        return GateState(GateKind.INVALID, profile, detail="wrong_account")
    if claims.sending_domain != profile.sending_domain:
        return GateState(GateKind.INVALID, profile, detail="wrong_domain")
    return GateState(GateKind.ACTIVE, profile, claims.expires_at, stored.last_detail)


def kind_for_status(status: AccountStatus) -> GateKind | None:
    mapping = {
        AccountStatus.PENDING_EMAIL: GateKind.PENDING_EMAIL,
        AccountStatus.PENDING_REVIEW: GateKind.PENDING_REVIEW,
        AccountStatus.VERIFICATION_PENDING: GateKind.PENDING_REVIEW,
        AccountStatus.HUMAN_REVIEW: GateKind.PENDING_REVIEW,
        AccountStatus.REJECTED: GateKind.REJECTED,
        AccountStatus.PERMANENTLY_BANNED: GateKind.REJECTED,
        AccountStatus.SUSPENDED: GateKind.SUSPENDED,
    }
    return mapping.get(status)


def stored_from_grant(previous: StoredAccount, grant: AccountGrant) -> StoredAccount:
    same_account = (
        previous.profile is not None
        and previous.profile.account_id == grant.profile.account_id
    )
    return StoredAccount(
        profile=grant.profile,
        account_token=grant.account_token,
        proof=grant.proof if grant.proof is not None else previous.proof,
        license_token=previous.license_token if same_account else "",
        public_key=previous.public_key if same_account else b"",
        blocked_reason=previous.blocked_reason if same_account else "",
        pending_account_id=grant.profile.account_id,
        pending_email=grant.profile.business_email,
        identity_check_available=(
            previous.identity_check_available if same_account else False
        ),
        documents_required=previous.documents_required if same_account else False,
    )


def key_fingerprint(public_key: bytes) -> str:
    return hashlib.sha256(public_key).hexdigest()[:16]


def key_change_audit(
    old_key: bytes, new_key: bytes, detail: str
) -> tuple[str, dict[str, str]]:
    action = (
        "license_key_changed_accepted" if not detail else "license_key_change_refused"
    )
    values = {
        "old_key": key_fingerprint(old_key),
        "new_key": key_fingerprint(new_key),
    }
    if detail:
        values["detail"] = detail
    return action, values


def rejected_candidate(
    candidate: StoredAccount, pinned_key: bytes, detail: str
) -> StoredAccount:
    return replace(
        candidate, license_token="", public_key=pinned_key, last_detail=detail
    )


def activation_outcome(
    stored: StoredAccount,
    candidate: StoredAccount,
    state: GateState,
    new_key: bytes,
) -> tuple[StoredAccount, tuple[str, dict[str, str]] | None]:
    changed = bool(stored.public_key and stored.public_key != new_key)
    if state.kind is GateKind.ACTIVE:
        audit = key_change_audit(stored.public_key, new_key, "") if changed else None
        return candidate, audit
    pinned_key = stored.public_key if changed else new_key
    audit = (
        key_change_audit(stored.public_key, new_key, state.detail) if changed else None
    )
    return rejected_candidate(candidate, pinned_key, state.detail), audit
