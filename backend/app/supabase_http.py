"""TLS settings shared by Supabase Auth discovery and database requests."""

import os
import ssl
import sys
from functools import cache


@cache
def supabase_tls() -> ssl.SSLContext | bool:
    """Use Windows trusted roots unless the operator configured an HTTPX CA override."""
    if sys.platform == "win32" and not (os.getenv("SSL_CERT_FILE") or os.getenv("SSL_CERT_DIR")):
        return ssl.create_default_context()
    return True
