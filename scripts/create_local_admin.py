"""Create a dashboard administrator from the backend machine."""

from getpass import getpass

from sqlalchemy import select

from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount
from backend.app.services.auth import AuthService


def main() -> None:
    username = input("Administrator username: ").strip()
    if not 1 <= len(username) <= 150:
        raise SystemExit("Enter a username between 1 and 150 characters.")
    password = getpass("Password (at least 12 characters): ")
    if len(password) < 12:
        raise SystemExit("The password must be at least 12 characters.")
    if password != getpass("Confirm password: "):
        raise SystemExit("The passwords do not match.")
    with SessionLocal.begin() as db:
        if db.scalar(select(AdminAccount.admin_id).where(AdminAccount.username == username)):
            raise SystemExit("That administrator already exists.")
        AuthService().create_account(db, username, password, "SUPER_ADMIN")
    print("Local administrator created.")


if __name__ == "__main__":
    main()
