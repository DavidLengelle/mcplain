"""Tests of the SMTP link of the postman: STARTTLS is never skipped, and the certificate and its host name are checked"""

import smtplib
import socket
import ssl
import subprocess
import threading
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path

import pytest
from pydantic import ValidationError

from mcplain_api import facteur
from mcplain_api.facteur import FacteurSettings, send_with_smtp

SMTP_HOST = "smtp.tem.scaleway.com"
OTHER_HOST = "other-host.invalid"
TEST_PASSWORD = "test only smtp password"
WAIT_SECONDS = 10.0


def settings(**values: object) -> FacteurSettings:
    """Return the settings of a production postman, independent of the machine"""

    defaults: dict[str, object] = {
        "database_url": "sqlite://",
        "smtp_host": SMTP_HOST,
        "smtp_port": 587,
        "smtp_user": "test-only-project",
        "smtp_password": TEST_PASSWORD,
        "smtp_starttls": True,
        "smtp_from": "MCPlain <no-reply@example.com>",
    }
    defaults.update(values)
    return FacteurSettings(_env_file=None, **defaults)


def message() -> EmailMessage:
    """Return a small plain text mail"""

    mail = EmailMessage()
    mail["From"] = "no-reply@example.com"
    mail["To"] = "ada@example.com"
    mail["Subject"] = "test"
    mail.set_content("test only")
    return mail


def openssl(*arguments: str) -> None:
    """Run openssl quietly; it only makes test certificates in a temporary folder"""

    subprocess.run(["openssl", *arguments], check=True, capture_output=True)


@pytest.fixture(scope="module")
def certificates(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Make a test-only authority and two server certificates it signs: one for the SMTP host, one for another name"""

    folder = tmp_path_factory.mktemp("smtp-tls")
    key = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    openssl(
        "req", "-x509", *key, "-keyout", str(folder / "ca.key"), "-out", str(folder / "ca.pem"), "-days", "2",
        "-subj", "/CN=MCPlain test-only authority",
        "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-addext", "subjectKeyIdentifier=hash",
    )
    for name in (SMTP_HOST, OTHER_HOST):
        extensions = folder / f"{name}.ext"
        extensions.write_text(
            f"subjectAltName=DNS:{name}\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n",
            encoding="utf-8",
        )
        openssl("req", *key, "-keyout", str(folder / f"{name}.key"), "-out", str(folder / f"{name}.csr"), "-subj", f"/CN={name}")
        openssl(
            "x509", "-req", "-in", str(folder / f"{name}.csr"), "-CA", str(folder / "ca.pem"), "-CAkey", str(folder / "ca.key"),
            "-CAcreateserial", "-out", str(folder / f"{name}.pem"), "-days", "2", "-extfile", str(extensions),
        )
    return folder


class FakeServer:
    """Class that plays an SMTP server on one end of a socket pair and writes down every command it receives"""

    def __init__(self, sock: socket.socket, offer_starttls: bool, context: ssl.SSLContext | None) -> None:
        """Keep the socket, whether STARTTLS is offered, and the TLS context of the server"""

        self.sock = sock
        self.offer_starttls = offer_starttls
        self.context = context
        self.commands: list[str] = []
        self.tls_error: str | None = None
        self.secure = False
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def send(self, text: str) -> None:
        """Send one reply"""

        self.sock.sendall(text.encode("ascii"))

    def read_line(self) -> str:
        """Read one command line, byte by byte, so that nothing is read past a STARTTLS"""

        data = b""
        while not data.endswith(b"\r\n"):
            chunk = self.sock.recv(1)
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return data.decode("ascii", errors="replace").rstrip("\r\n")

    def serve(self) -> None:
        """Answer the client until QUIT, a closed link or a failed TLS handshake"""

        try:
            self.conversation()
        except (ConnectionError, OSError):
            return

    def conversation(self) -> None:
        """Play the server side of one SMTP session"""

        self.send("220 fake.invalid ESMTP\r\n")
        while True:
            line = self.read_line()
            verb = line.split(" ")[0].upper()
            self.commands.append(verb)
            if verb == "EHLO":
                if self.offer_starttls and not self.secure:
                    self.send("250-fake.invalid\r\n250-STARTTLS\r\n250 AUTH PLAIN LOGIN\r\n")
                else:
                    self.send("250-fake.invalid\r\n250 AUTH PLAIN LOGIN\r\n")
            elif verb == "STARTTLS" and self.context is not None:
                self.send("220 ready\r\n")
                try:
                    self.sock = self.context.wrap_socket(self.sock, server_side=True)
                except (ssl.SSLError, OSError) as error:
                    self.tls_error = type(error).__name__
                    return
                self.secure = True
            elif verb == "AUTH":
                self.send("235 accepted\r\n")
            elif verb == "DATA":
                self.send("354 go on\r\n")
                while self.read_line() != ".":
                    continue
                self.commands.append("END_OF_DATA")
                self.send("250 queued\r\n")
            elif verb == "QUIT":
                self.send("221 bye\r\n")
                return
            else:
                self.send("250 ok\r\n")


def server_context(certificates: Path, name: str) -> ssl.SSLContext:
    """Return the TLS context of a server that shows the certificate of one name"""

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificates / f"{name}.pem", certificates / f"{name}.key")
    return context


def talk(
    monkeypatch: pytest.MonkeyPatch, offer_starttls: bool, context: ssl.SSLContext | None, action: Callable[[], None]
) -> FakeServer:
    """Connect the postman to a fake server through a socket pair instead of the network, run the action, return the server"""

    client, server_end = socket.socketpair()
    client.settimeout(WAIT_SECONDS)
    server_end.settimeout(WAIT_SECONDS)
    server = FakeServer(server_end, offer_starttls, context)

    def fake_socket(self: smtplib.SMTP, host: str, port: int, timeout: float) -> socket.socket:
        """Give the client its end of the pair, whatever the host"""

        return client

    monkeypatch.setattr(smtplib.SMTP, "_get_socket", fake_socket)
    server.thread.start()
    try:
        action()
    finally:
        client.close()
        server.thread.join(WAIT_SECONDS)
        server_end.close()
    return server


def trust_test_authority(monkeypatch: pytest.MonkeyPatch, certificates: Path) -> None:
    """Make the default context of the postman trust the test authority, with every other check left as it is"""

    original = ssl.create_default_context

    def trusting(*args: object, **kwargs: object) -> ssl.SSLContext:
        """Return the default client context, plus the test authority"""

        context = original(*args, **kwargs)
        context.load_verify_locations(cafile=str(certificates / "ca.pem"))
        return context

    monkeypatch.setattr(facteur.ssl, "create_default_context", trusting)


def test_smtp_credentials_without_starttls_refuse_to_start() -> None:
    """A user or a password without STARTTLS stops the postman at startup"""

    with pytest.raises(ValidationError):
        settings(smtp_starttls=False)
    with pytest.raises(ValidationError):
        settings(smtp_starttls=False, smtp_password="")
    with pytest.raises(ValidationError):
        settings(smtp_starttls=False, smtp_user="")


def test_the_default_context_checks_the_certificate_and_the_host_name() -> None:
    """The context the postman uses demands a valid certificate and its host name"""

    context = ssl.create_default_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_a_server_without_starttls_never_gets_the_password_nor_the_mail(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the server does not offer STARTTLS, the postman stops: no plain text fallback"""

    def action() -> None:
        """Try to send, and expect a refusal"""

        with pytest.raises(smtplib.SMTPNotSupportedError):
            send_with_smtp(settings(), message())

    server = talk(monkeypatch, False, None, action)
    assert "AUTH" not in server.commands
    assert "MAIL" not in server.commands


def test_an_unknown_authority_stops_before_the_password(monkeypatch: pytest.MonkeyPatch, certificates: Path) -> None:
    """A certificate the system does not trust stops the postman before AUTH and MAIL"""

    def action() -> None:
        """Try to send, and expect a certificate error"""

        with pytest.raises(ssl.SSLCertVerificationError):
            send_with_smtp(settings(), message())

    server = talk(monkeypatch, True, server_context(certificates, SMTP_HOST), action)
    assert server.secure is False
    assert "AUTH" not in server.commands
    assert "MAIL" not in server.commands


def test_another_host_name_stops_before_the_password(monkeypatch: pytest.MonkeyPatch, certificates: Path) -> None:
    """A trusted certificate made for another name stops the postman before AUTH and MAIL"""

    trust_test_authority(monkeypatch, certificates)

    def action() -> None:
        """Try to send, and expect a host name error"""

        with pytest.raises(ssl.SSLCertVerificationError, match="(?i)hostname"):
            send_with_smtp(settings(), message())

    server = talk(monkeypatch, True, server_context(certificates, OTHER_HOST), action)
    assert server.secure is False
    assert "AUTH" not in server.commands
    assert "MAIL" not in server.commands


def test_the_right_certificate_carries_the_password_and_the_mail(monkeypatch: pytest.MonkeyPatch, certificates: Path) -> None:
    """With a trusted certificate of the right name, AUTH and the mail come after STARTTLS only"""

    trust_test_authority(monkeypatch, certificates)
    server = talk(monkeypatch, True, server_context(certificates, SMTP_HOST), lambda: send_with_smtp(settings(), message()))
    assert server.secure is True
    assert server.commands.index("STARTTLS") < server.commands.index("AUTH") < server.commands.index("MAIL")
    assert "END_OF_DATA" in server.commands
