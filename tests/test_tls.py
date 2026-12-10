import ssl
from unittest.mock import patch
from chronoiris365 import tls


def test_system_ca_default(monkeypatch, tmp_path):
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    ca = tmp_path / 'ca.crt'
    ca.touch()
    monkeypatch.setattr(tls, 'SYSTEM_CA', ca)
    with patch.object(ssl, 'create_default_context') as create:
        assert tls.tls_verify() is create.return_value
        create.assert_called_once_with(cafile=str(ca))
        assert tls.tls_verify(False) is False


def test_ca_overrides_and_fallback(monkeypatch, tmp_path):
    ca = tmp_path / 'ca.crt'
    ca.touch()
    monkeypatch.setattr(tls, 'SYSTEM_CA', ca)
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    with patch.object(ssl, 'create_default_context') as create:
        for key in ('SSL_CERT_FILE', 'SSL_CERT_DIR'):
            monkeypatch.setenv(key, '/custom/ca')
            assert tls.tls_verify() is True
            monkeypatch.delenv(key)
        ca.unlink()
        assert tls.tls_verify() is True
        create.assert_not_called()
