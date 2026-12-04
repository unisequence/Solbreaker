"""Experimental recon configuration shared by server startup and the local runner."""
import os


def requested_enabled(environ=None):
    """Default off; the explicit setting takes precedence over the legacy flag.

    Retaining the old switch lets isolated fixtures explicitly disable recon
    with SOLBREAKER_RECON_SERVER_TEST=0. Values other than 0/1 are never guessed.
    """
    environ = os.environ if environ is None else environ
    name = ('SOLBREAKER_RECON_ENABLED' if 'SOLBREAKER_RECON_ENABLED' in environ
            else 'SOLBREAKER_RECON_SERVER_TEST')
    value = environ.get(name, '0')
    if value not in ('0', '1'):
        raise ValueError(name + ' must be 0 or 1')
    return value == '1'
