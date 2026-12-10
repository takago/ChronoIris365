"""Use Linux system trust roots for outbound HTTPS by default."""
import os
import ssl
from pathlib import Path

SYSTEM_CA = Path('/etc/ssl/certs/ca-certificates.crt')


def tls_verify(verify: bool = True):
    """Preserve explicit verification settings and HTTPX CA overrides.

    HTTPX handles SSL_CERT_FILE and SSL_CERT_DIR itself. Otherwise use the
    Linux CA bundle when present, falling back to HTTPX's normal defaults.
    """
    if not verify:
        return False
    if os.environ.get('SSL_CERT_FILE') or os.environ.get('SSL_CERT_DIR'):
        return True
    if SYSTEM_CA.is_file():
        return ssl.create_default_context(cafile=str(SYSTEM_CA))
    return True
