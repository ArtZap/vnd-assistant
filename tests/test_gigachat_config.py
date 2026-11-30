import shutil
import ssl
import subprocess
from pathlib import Path

import pytest

from vnd_assistant.config import Settings
from vnd_assistant.llm import gigachat_kwargs


def settings(**kw) -> Settings:
    return Settings(_env_file=None, llm="gigachat", **kw)


@pytest.fixture(scope="module")
def certs(tmp_path_factory) -> dict[str, Path]:
    """Тестовые УЦ и клиентский сертификат, как в папке certs/ (имена те же)."""
    if not shutil.which("openssl"):
        pytest.skip("нет openssl")
    d = tmp_path_factory.mktemp("certs")
    ca, ca_key = d / "chain_pem.txt", d / "ca.key"
    cert, key, csr = d / "published_pem.txt", d / "CLIENT.key", d / "client.csr"

    def run(*args):
        subprocess.run(["openssl", *args], check=True, capture_output=True)

    run(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        ca_key,
        "-out",
        ca,
        "-days",
        "2",
        "-subj",
        "/CN=Test CA",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=CLIENT")
    run(
        "x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial", "-out", cert, "-days", "2"
    )
    return {"cert": cert, "key": key, "ca": ca}


def mtls(certs, **kw) -> Settings:
    return settings(
        gigachat_cert_file=str(certs["cert"]),
        gigachat_key_file=str(certs["key"]),
        gigachat_ca_bundle=str(certs["ca"]),
        **kw,
    )


def test_requires_some_auth():
    with pytest.raises(ValueError, match="способ авторизации"):
        gigachat_kwargs(settings())


def test_mtls_builds_ssl_context(certs):
    kw = gigachat_kwargs(mtls(certs, gigachat_base_url="https://example.internal/api/v1"))
    assert isinstance(kw["ssl_context"], ssl.SSLContext)
    assert kw["ssl_context"].verify_mode == ssl.CERT_REQUIRED
    assert kw["base_url"] == "https://example.internal/api/v1"
    # сертификат передаётся только через контекст: cert_file/ca_bundle_file сломали бы mTLS
    assert not {"cert_file", "key_file", "ca_bundle_file", "credentials"} & kw.keys()


def test_legacy_path_without_ssl_context(certs):
    kw = gigachat_kwargs(mtls(certs), supports_ssl_context=False)
    assert kw["cert_file"] == str(certs["cert"]) and kw["ca_bundle_file"] == str(certs["ca"])
    assert "ssl_context" not in kw


def test_wrong_key_is_reported(certs, tmp_path):
    other = tmp_path / "other.key"
    subprocess.run(["openssl", "genrsa", "-out", other, "2048"], check=True, capture_output=True)
    with pytest.raises(ssl.SSLError):
        gigachat_kwargs(settings(gigachat_cert_file=str(certs["cert"]), gigachat_key_file=str(other)))


def test_missing_file_is_reported(certs, tmp_path):
    with pytest.raises(FileNotFoundError, match="CERT_FILE"):
        gigachat_kwargs(
            settings(gigachat_cert_file=str(tmp_path / "nope.txt"), gigachat_key_file=str(certs["key"]))
        )


def test_cert_without_key():
    with pytest.raises(ValueError, match="KEY_FILE"):
        gigachat_kwargs(settings(gigachat_cert_file="certs/published_pem.txt"))


def test_langchain_gigachat_accepts_mtls(certs):
    lc = pytest.importorskip("langchain_gigachat")
    from vnd_assistant.llm import _supports_ssl_context

    chat = lc.GigaChat(
        model="GigaChat-2-Max", **gigachat_kwargs(mtls(certs), _supports_ssl_context(lc.GigaChat))
    )
    assert chat._client._settings.ssl_context is not None and not chat.credentials
