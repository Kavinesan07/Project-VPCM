# ------------------------ Core: SlowAPI rate limiter || Used by: __init__.py, routes/auth.py, routes/v2_auth.py, routes/vendors.py, routes/admin.py
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, enabled=True)
