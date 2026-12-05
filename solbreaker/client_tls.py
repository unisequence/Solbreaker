"""Configure TLS CA bundle environment for the pinned 11.21 client.

Certificate-chain verification hooks live in solbreaker/native/client_dll/core_patches.c.
"""
from __future__ import annotations

from pathlib import Path
import sys

from .certificate_authorities import ca_file, validate_ca

METADATA = {'version': 'curl-verify-peer-v1', 'verify_peer': True, 'ca_bundle': 'Data/tfs-ca.pem'}


def configure_environment(environment, lab, manifest):
    from .connection import atomic_write, ensure_lab
    lab, _ = ensure_lab(lab)
    path = ca_file(lab, manifest)
    atomic_write(Path(lab) / 'client/Data/tfs-ca.pem', path.read_bytes())
    environment['SSL_CERT_FILE'] = (str(path) if sys.platform == 'win32'
                                    else 'Z:' + str(path).replace('/', '\\'))
