from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy.orm import Session

from ..models.models import AdminAccount, AdminSession


class AuthService:
    session_minutes = 30
    max_failures = 5
    lock_minutes = 5

    def create_account(self, db: Session, username: str, password: str, role: str) -> AdminAccount:
        if role not in {"SUPER_ADMIN", "LAB_ADMIN", "FACULTY", "STUDENT"}:
            raise ValueError("unsupported administrator role")
        account = AdminAccount(admin_id=str(uuid.uuid4()), username=username, password_hash=self.hash_password(password), role=role, enabled=True)
        db.add(account)
        db.flush()
        return account

    def hash_password(self, password: str) -> str:
        if len(password) < 12:
            raise ValueError("password must be at least 12 characters")
        salt = secrets.token_bytes(16)
        derived = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return "scrypt$16384$8$1${}${}".format(salt.hex(), derived.hex())

    def verify_password(self, password: str, encoded: str) -> bool:
        try:
            scheme, n, r, p, salt_hex, digest_hex = encoded.split("$", 5)
            if scheme != "scrypt":
                return False
            digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p))
            return hmac.compare_digest(digest.hex(), digest_hex)
        except (ValueError, TypeError):
            return False

    def create_session(self, db: Session, account: AdminAccount, device_id: str) -> tuple[AdminSession, str]:
        now = datetime.now(timezone.utc)
        token = secrets.token_urlsafe(32)
        session = AdminSession(
            admin_session_id=str(uuid.uuid4()), admin_id=account.admin_id, device_id=device_id,
            role=account.role, token_hash=hashlib.sha256(token.encode()).hexdigest(),
            started_at=now, expires_at=now + timedelta(minutes=self.session_minutes), status="ACTIVE",
        )
        db.add(session)
        return session, token

    def get_session(self, db: Session, token: str) -> AdminSession | None:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        session = db.query(AdminSession).filter_by(token_hash=token_hash).first()
        if session is None:
            return None
        now = datetime.now(timezone.utc)
        expires_at = session.expires_at.replace(tzinfo=timezone.utc) if session.expires_at.tzinfo is None else session.expires_at
        if session.status != "ACTIVE":
            return None
        account = db.get(AdminAccount, session.admin_id)
        if expires_at <= now or account is None or not account.enabled or account.role != session.role:
            session.status = "EXPIRED" if expires_at <= now else "REVOKED"
            session.ended_at = now
            db.commit()
            return None
        return session
