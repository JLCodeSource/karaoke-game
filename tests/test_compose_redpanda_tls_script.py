"""ops/redpanda-tls.sh makes the broker's certificate: a private CA that signs it, which every client trusts."""

import os
import re
import ssl
import stat
import subprocess
from pathlib import Path

import pytest

from tests.compose_support import ROOT

SCRIPT = ROOT / "ops" / "redpanda-tls.sh"


def run(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(SCRIPT), *args], capture_output=True, text=True, check=False, cwd=cwd,
        env={"PATH": os.environ["PATH"], "HOME": str(cwd), **(env or {})},
    )  # fmt: skip


@pytest.fixture
def tls(tmp_path: Path) -> Path:
    """A folder the script has already filled."""
    folder = tmp_path / "tls"
    assert run(tmp_path, str(folder)).returncode == 0
    return folder


def openssl(*args: str) -> str:
    done = subprocess.run(["openssl", *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout + done.stderr


def test_it_writes_the_ca_the_certificate_and_its_key(tmp_path: Path) -> None:
    done = run(tmp_path, str(tmp_path / "tls"))
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in (tmp_path / "tls").iterdir()) == ["broker.key", "broker.pem", "ca.pem"]


def test_the_certificate_is_signed_by_the_ca(tls: Path) -> None:
    assert "OK" in openssl("verify", "-CAfile", str(tls / "ca.pem"), str(tls / "broker.pem"))


def test_the_certificate_names_every_address_the_broker_is_reached_by(tls: Path) -> None:
    """`redpanda` inside the compose network, `localhost` and 127.0.0.1 from this machine (and the test servers)."""
    text = openssl("x509", "-in", str(tls / "broker.pem"), "-noout", "-ext", "subjectAltName")
    assert {"DNS:redpanda", "DNS:localhost", "IP Address:127.0.0.1"} <= set(re.findall(r"(?:DNS|IP Address):[\w.]+", text))


def test_the_ca_is_one_that_python_trusts_for_the_certificate(tls: Path) -> None:
    """ssl.create_default_context checks strictly (Python 3.13): a CA needs the keyCertSign usage, or every client that
    builds its context that way refuses the broker, with "CA cert does not include key usage extension"."""
    text = openssl("x509", "-in", str(tls / "ca.pem"), "-noout", "-ext", "keyUsage,basicConstraints")
    assert "Certificate Sign" in text
    assert "CA:TRUE" in text
    context = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_the_certificate_cannot_sign_other_certificates(tls: Path) -> None:
    text = openssl("x509", "-in", str(tls / "broker.pem"), "-noout", "-ext", "basicConstraints")
    assert "CA:FALSE" in text


@pytest.mark.usefixtures("tls")
def test_the_signing_key_of_the_ca_is_not_kept(tmp_path: Path) -> None:
    """A CA's key can mint a certificate for any name: once the broker's is signed it is deleted, never left on disk."""
    leftovers = [p.name for pattern in ("*ca*.key", "*.srl", "*.csr") for p in tmp_path.rglob(pattern)]
    assert leftovers == []


def test_the_broker_user_can_read_the_files_but_nobody_can_write_them(tls: Path) -> None:
    """The broker runs as uid 101 in its image and reads the mounted folder; the files are not writable by anyone but you."""
    assert stat.S_IMODE(tls.stat().st_mode) == 0o755
    for name in ("ca.pem", "broker.pem", "broker.key"):
        assert stat.S_IMODE((tls / name).stat().st_mode) == 0o644


def test_it_will_not_replace_an_existing_certificate_without_force(tls: Path, tmp_path: Path) -> None:
    before = (tls / "ca.pem").read_bytes()
    again = run(tmp_path, str(tls))
    assert again.returncode != 0
    assert "--force" in again.stderr
    assert (tls / "ca.pem").read_bytes() == before


def test_force_makes_a_new_ca_and_certificate(tls: Path, tmp_path: Path) -> None:
    before = (tls / "ca.pem").read_bytes()
    again = run(tmp_path, "--force", str(tls))
    assert again.returncode == 0, again.stderr
    assert (tls / "ca.pem").read_bytes() != before


def test_without_a_folder_it_uses_the_one_compose_mounts(tmp_path: Path) -> None:
    """REDPANDA_TLS_DIR when set, else $KARAOKE_DATA_DIR/redpanda-tls, else ./data/redpanda-tls: the compose default."""
    assert run(tmp_path, env={"REDPANDA_TLS_DIR": str(tmp_path / "chosen")}).returncode == 0
    assert (tmp_path / "chosen" / "ca.pem").exists()
    assert run(tmp_path, env={"KARAOKE_DATA_DIR": str(tmp_path / "data2")}).returncode == 0
    assert (tmp_path / "data2" / "redpanda-tls" / "ca.pem").exists()
