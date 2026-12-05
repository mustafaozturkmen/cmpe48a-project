import os

DATABASE_URL = os.environ["DATABASE_URL"]
CACHE_TTL_S = float(os.environ.get("CACHE_TTL_S", "2"))
TEST_MODE = os.environ.get("NINETYPLUS_TEST_MODE", "0") == "1"
