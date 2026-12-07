from dataclasses import dataclass

from fastapi import Depends, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Membership, Organization, User
from .security import decode_token

bearer = HTTPBearer(auto_error=False)
ROLE_RANK = {"viewer": 0, "accountant": 1, "admin": 2, "owner": 3}


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                     db: Session = Depends(get_db)) -> User:
    claims = decode_token(creds.credentials) if creds else None
    user = db.get(User, claims[0]) if claims else None
    if user is None or user.token_version != claims[1]:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    return user


@dataclass
class OrgCtx:
    org: Organization
    user: User
    role: str
    db: Session


def org_access(min_role: str = "viewer"):
    def dep(org_id: int = Path(...), user: User = Depends(get_current_user),
            db: Session = Depends(get_db)) -> OrgCtx:
        m = db.execute(select(Membership).where(Membership.org_id == org_id,
                                                Membership.user_id == user.id)).scalar_one_or_none()
        if m is None:
            raise HTTPException(404, "Organization not found")
        if ROLE_RANK[m.role] < ROLE_RANK[min_role]:
            raise HTTPException(403, f"Requires {min_role} role or higher")
        return OrgCtx(org=m.org, user=user, role=m.role, db=db)
    return dep


viewer = org_access("viewer")
accountant = org_access("accountant")
admin = org_access("admin")
