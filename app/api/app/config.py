import os

DATABASE_URL = os.environ["DATABASE_URL"]
JWT_SECRET = os.environ["JWT_SECRET"]
WATCH_TOKEN_SECRET = os.environ["WATCH_TOKEN_SECRET"]
INTERNAL_SECRET = os.environ["INTERNAL_SECRET"]
TOKEN_GRACE_S = int(os.environ.get("TOKEN_GRACE_S", "60"))
JWT_TTL_S = int(os.environ.get("JWT_TTL_S", "86400"))
TEST_MODE = os.environ.get("NINETYPLUS_TEST_MODE", "0") == "1"
