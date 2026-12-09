"""Certificate renewal and the atomic-write fix (#186, ruling 5 on #133).

No database — pure filesystem and `cryptography`, against `tmp_path` and monkeypatched
settings. Pins the ruling as implemented: renew at `min(half the certificate's own
validity span, 183 days)`, measured from its own `not_valid_before_utc` — never off
`_VALIDITY_DAYS`, so editing that constant later does not retroactively reclassify a
certificate already on an operator's data volume. `TLS_MODE=provided` is the mirror
case: never regenerated, overwritten, or deleted — warn only, louder once expired.

A provided pair is refused for one reason only: the TLS library cannot load it, which is
the call the server makes next. That refusal is one sentence naming both files, not a
traceback. A certificate the TLS library loads but whose dates this module's stricter
reader cannot parse is served, with a warning that says the expiry check is off for it.
"""

from __future__ import annotations

import datetime
import logging
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import serve
from app.core import tls
from app.core.config import settings

_HOSTNAME = "tls-test.example"


def _write_cert(
    cert_path,
    key_path,
    *,
    not_valid_before: datetime.datetime,
    not_valid_after: datetime.datetime,
    email: str | None = None,
) -> x509.Certificate:
    """Build and write a self-signed pair with an explicit validity window.

    Doesn't reuse `tls.generate_self_signed`: that function derives both timestamps
    from `datetime.now()`, and these tests need certificates planted both inside and
    outside the renewal window, which only an explicit window can produce.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attributes = [x509.NameAttribute(NameOID.COMMON_NAME, _HOSTNAME)]
    if email is not None:
        attributes.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))
    name = x509.Name(attributes)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_valid_before)
        .not_valid_after(not_valid_after)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(_HOSTNAME)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return certificate


@pytest.fixture
def cert_paths(tmp_path, monkeypatch: pytest.MonkeyPatch):
    cert_path = tmp_path / "server.crt"
    key_path = tmp_path / "server.key"
    monkeypatch.setattr(settings, "tls_cert_path", str(cert_path))
    monkeypatch.setattr(settings, "tls_key_path", str(key_path))
    monkeypatch.setattr(settings, "tls_hostname", _HOSTNAME)
    return cert_path, key_path


class TestSelfSignedRenewal:
    def test_fresh_pair_is_reused_not_regenerated(self, cert_paths, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "tls_mode", "self-signed")
        cert_path, key_path = cert_paths
        now = datetime.datetime.now(datetime.UTC)
        original = _write_cert(
            cert_path,
            key_path,
            not_valid_before=now - datetime.timedelta(minutes=5),
            not_valid_after=now + datetime.timedelta(days=825),
        )

        tls.ensure_certificate()

        reused = x509.load_pem_x509_certificate(cert_path.read_bytes())
        assert reused.serial_number == original.serial_number

    def test_pair_inside_renewal_window_is_regenerated(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """825-day span, issued 400 days ago: past min(412, 183) = 183 days, not yet
        expired — the case ruling 5 exists for."""
        monkeypatch.setattr(settings, "tls_mode", "self-signed")
        cert_path, key_path = cert_paths
        not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=400)
        original = _write_cert(
            cert_path, key_path, not_valid_before=not_before, not_valid_after=not_before + datetime.timedelta(days=825)
        )

        with caplog.at_level("WARNING", logger="app.core.tls"):
            tls.ensure_certificate()

        renewed = x509.load_pem_x509_certificate(cert_path.read_bytes())
        assert renewed.serial_number != original.serial_number
        assert renewed.not_valid_before_utc > original.not_valid_before_utc
        assert any("renewed" in record.getMessage() for record in caplog.records)

    def test_short_lived_cert_renews_at_half_life_not_183_days(self, cert_paths, monkeypatch: pytest.MonkeyPatch) -> None:
        """min(span/2, 183): a 90-day certificate is due at 45 days, not 183 — the
        reading under which the "or six months" clause is not dead weight."""
        monkeypatch.setattr(settings, "tls_mode", "self-signed")
        cert_path, key_path = cert_paths
        not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=50)
        original = _write_cert(
            cert_path, key_path, not_valid_before=not_before, not_valid_after=not_before + datetime.timedelta(days=90)
        )

        tls.ensure_certificate()

        renewed = x509.load_pem_x509_certificate(cert_path.read_bytes())
        assert renewed.serial_number != original.serial_number

    def test_new_cert_still_generated_when_none_exists(self, cert_paths, monkeypatch: pytest.MonkeyPatch) -> None:
        """The pre-existing first-boot path, unchanged by renewal landing beside it."""
        monkeypatch.setattr(settings, "tls_mode", "self-signed")
        cert_path, key_path = cert_paths

        tls.ensure_certificate()

        assert cert_path.is_file()
        assert key_path.is_file()


class TestProvidedCertIsNeverTouched:
    def test_inside_window_warns_and_is_left_alone(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, key_path = cert_paths
        not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=400)
        _write_cert(cert_path, key_path, not_valid_before=not_before, not_valid_after=not_before + datetime.timedelta(days=825))
        original_cert_bytes = cert_path.read_bytes()
        original_key_bytes = key_path.read_bytes()

        with caplog.at_level("WARNING", logger="app.core.tls"):
            result_cert, result_key = tls.ensure_certificate()

        assert result_cert == cert_path
        assert result_key == key_path
        assert cert_path.read_bytes() == original_cert_bytes, "a provided cert must never be overwritten"
        assert key_path.read_bytes() == original_key_bytes, "a provided key must never be overwritten"
        assert any(record.levelname == "WARNING" and "renewal" in record.getMessage() for record in caplog.records)

    def test_expired_logs_loudly_and_is_left_alone(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, key_path = cert_paths
        not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=900)
        _write_cert(cert_path, key_path, not_valid_before=not_before, not_valid_after=not_before + datetime.timedelta(days=825))
        original_cert_bytes = cert_path.read_bytes()

        with caplog.at_level("WARNING", logger="app.core.tls"):
            tls.ensure_certificate()

        assert cert_path.read_bytes() == original_cert_bytes, "an expired provided cert must never be overwritten"
        assert any(record.levelname == "ERROR" and "EXPIRED" in record.getMessage() for record in caplog.records)

    def test_fresh_provided_cert_is_silent(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, key_path = cert_paths
        now = datetime.datetime.now(datetime.UTC)
        _write_cert(cert_path, key_path, not_valid_before=now, not_valid_after=now + datetime.timedelta(days=825))

        with caplog.at_level("WARNING", logger="app.core.tls"):
            tls.ensure_certificate()

        assert caplog.records == []

    def test_missing_file_still_refuses_to_start(self, cert_paths, monkeypatch: pytest.MonkeyPatch) -> None:
        """Unchanged pre-existing behaviour: renewal must not paper over a missing
        mount by generating a self-signed pair in its place."""
        monkeypatch.setattr(settings, "tls_mode", "provided")

        with pytest.raises(FileNotFoundError):
            tls.ensure_certificate()


class TestProvidedPairThatCannotBeRead:
    def _fresh_pair(self, cert_paths):
        cert_path, key_path = cert_paths
        now = datetime.datetime.now(datetime.UTC)
        _write_cert(cert_path, key_path, not_valid_before=now, not_valid_after=now + datetime.timedelta(days=825))
        return cert_path, key_path

    def test_a_file_that_is_not_a_certificate_refuses_in_one_sentence(self, cert_paths, monkeypatch: pytest.MonkeyPatch) -> None:
        """Before this, the certificate reader raised a `ValueError` nothing caught, and
        the operator read a traceback ending in a library's FAQ link."""
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, key_path = self._fresh_pair(cert_paths)
        cert_path.write_bytes(b"not a certificate\n")

        with pytest.raises(tls.ProvidedCertificateError) as refused:
            tls.ensure_certificate()

        sentence = str(refused.value)
        assert sentence.startswith(f"TLS_MODE=provided but the certificate {cert_path} and key {key_path} could not be loaded")
        assert "Check that both are PEM files" in sentence
        assert f"`openssl x509 -in {cert_path} -noout -subject -enddate`" in sentence
        assert sentence.endswith("or switch to TLS_MODE=self-signed.")
        assert cert_path.read_bytes() == b"not a certificate\n", "a provided file must never be rewritten"

    def test_a_key_for_another_certificate_refuses_in_the_same_sentence(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The certificate reads perfectly well here, so only loading the pair the way
        the server does can catch it. It used to be uvicorn's traceback."""
        monkeypatch.setattr(settings, "tls_mode", "provided")
        _, key_path = self._fresh_pair(cert_paths)
        stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key_path.write_bytes(
            stranger.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )

        with pytest.raises(tls.ProvidedCertificateError, match="the key is the one the certificate was issued for"):
            tls.ensure_certificate()

    def test_the_entrypoint_exits_1_on_that_sentence_with_no_traceback(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, _ = self._fresh_pair(cert_paths)
        cert_path.write_bytes(b"not a certificate\n")

        def _must_not_bind(*args, **kwargs):
            raise AssertionError("the server was started on a pair that cannot be loaded")

        monkeypatch.setattr(serve.uvicorn, "run", _must_not_bind)
        # configure_logging replaces the root handlers for the whole process, pytest's
        # capture handler among them.
        monkeypatch.setattr(serve, "configure_logging", lambda: None)
        caplog.set_level(logging.ERROR, logger="app.serve")

        assert serve.main() == 1

        (refusal,) = [record for record in caplog.records if record.name == "app.serve"]
        assert refusal.getMessage().startswith(
            f"TLS was requested but could not be configured: TLS_MODE=provided but the certificate {cert_path}"
        )
        assert refusal.exc_info is None, "the refusal is a sentence, not a traceback"

    def test_a_certificate_whose_dates_cannot_be_read_is_served_with_a_warning(
        self, cert_paths, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The case that made this visible: cryptography 51 refuses a certificate whose
        subject holds a non-ASCII character in an IA5String, and OpenSSL serves it. The
        date check is advice, so the instance starts and says the check is off."""
        monkeypatch.setattr(settings, "tls_mode", "provided")
        cert_path, key_path = cert_paths
        now = datetime.datetime.now(datetime.UTC)
        certificate = _write_cert(
            cert_path,
            key_path,
            not_valid_before=now,
            not_valid_after=now + datetime.timedelta(days=825),
            email="operateur@tls-test.example",
        )
        # cryptography will not write such a certificate, so make one the way a careless
        # issuer does: put a Latin-1 byte into the IA5String, in subject and issuer.
        der = certificate.public_bytes(serialization.Encoding.DER)
        assert der.count(b"operateur@") == 2
        cert_path.write_bytes(ssl.DER_cert_to_PEM_cert(der.replace(b"operateur@", b"op\xe9rateur@")).encode())
        mounted = cert_path.read_bytes()
        # The premise. If this stops raising, the reader accepts such certificates again
        # and this test has nothing left to pin.
        with pytest.raises(ValueError):
            x509.load_pem_x509_certificate(mounted)

        with caplog.at_level("WARNING", logger="app.core.tls"):
            result = tls.ensure_certificate()

        assert result == (cert_path, key_path)
        assert cert_path.read_bytes() == mounted, "a provided cert must never be overwritten"
        (warning,) = caplog.records
        assert warning.levelname == "WARNING"
        assert "loads and will be served, but its validity dates could not be read" in warning.getMessage()
        assert f"`openssl x509 -in {cert_path} -noout -enddate`" in warning.getMessage()
        assert warning.cert_path == str(cert_path)
        assert "IA5String" in warning.reason


class TestAtomicWrite:
    def test_leaves_no_temp_file_behind_on_success(self, tmp_path) -> None:
        target = tmp_path / "server.crt"
        tls._replace_atomically(target, b"hello", mode=0o644)

        assert target.read_bytes() == b"hello"
        assert [p.name for p in tmp_path.iterdir()] == [target.name]

    def test_original_file_untouched_if_replace_fails(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The bug this closes (#133's spike): a crash between writing the cert and
        writing the key used to leave a fresh file beside a stale one. Simulating the
        failure at the rename step pins that the pre-existing file — and only it — is
        what's left behind, with no half-written temp file littering the directory.
        """
        target = tmp_path / "server.key"
        target.write_bytes(b"original")

        def _boom(*args, **kwargs):
            raise OSError("simulated failure")

        monkeypatch.setattr(tls.os, "replace", _boom)

        with pytest.raises(OSError):
            tls._replace_atomically(target, b"new", mode=0o600)

        assert target.read_bytes() == b"original"
        assert [p.name for p in tmp_path.iterdir()] == [target.name], "temp file must be cleaned up on failure"

    def test_key_written_with_owner_only_permissions(self, tmp_path) -> None:
        target = tmp_path / "server.key"
        tls._replace_atomically(target, b"secret", mode=0o600)
        assert (target.stat().st_mode & 0o777) == 0o600
