"""Print a random SERVICE_KEY (shared by the account service and the apps; keep it in the host's secret settings)."""
import secrets
print("SERVICE_KEY=" + secrets.token_urlsafe(48))
