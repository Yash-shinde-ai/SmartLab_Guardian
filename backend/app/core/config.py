import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
DATABASE_URL = os.getenv("SMARTLAB_DATABASE_URL")
if not DATABASE_URL:
	if os.getenv("SMARTLAB_ALLOW_SQLITE", "").lower() in {"1", "true", "yes"}:
		DATABASE_URL = "sqlite:///./smartlab.db"
	else:
		raise RuntimeError("SMARTLAB_DATABASE_URL is required. Set SMARTLAB_ALLOW_SQLITE=true only for explicit local development or tests.")
def resolve_allowed_origins() -> tuple[str, ...]:
	raw_allowed = os.getenv("SMARTLAB_ALLOWED_ORIGINS", "").strip()
	raw_dashboard = os.getenv("SMARTLAB_DASHBOARD_ORIGINS", "").strip()
	origins: list[str] = []
	for raw in (raw_allowed, raw_dashboard):
		for origin in raw.split(","):
			clean = origin.strip().rstrip("/")
			if clean and clean not in origins:
				origins.append(clean)
	if not origins:
		return ("http://localhost:5173", "http://127.0.0.1:5173")
	return tuple(origins)


ALLOWED_ORIGINS = resolve_allowed_origins()


def validate_database_url(url: str = DATABASE_URL) -> None:
	parsed = urlparse(url)
	if parsed.scheme not in {"sqlite", "postgresql+psycopg"}:
		raise ValueError("SMARTLAB_DATABASE_URL must use sqlite or postgresql+psycopg")
	if parsed.scheme == "postgresql+psycopg" and not parsed.hostname:
		raise ValueError("SMARTLAB_DATABASE_URL PostgreSQL URL must include a host")


validate_database_url()
