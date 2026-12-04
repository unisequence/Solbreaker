"""Compile original sounds into a pinned-client bank and individual WEM files."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from solbreaker.sense_leakage.custom_audio import (  # noqa: E402
    AudioClip, build_bank, demo_bank, import_audio, install_banks, wwise_id,
)


def short_id(value):
    """Use a declared integer ID or calculate it from an event/bank name."""
    try:
        ident = int(value, 0)
    except ValueError:
        if not value.isascii() or not value:
            raise argparse.ArgumentTypeError("Wwise event and bank names must be ASCII")
        ident = wwise_id(value)
    if not 0 < ident <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError("Wwise short IDs must be positive 32-bit integers")
    return ident


def event_input(value):
    name, separator, path = value.partition("=")
    if not separator or not path:
        raise argparse.ArgumentTypeError("Expected NAME=path/to/audio for each event")
    return short_id(name), Path(path)


def write_bundle(path, bank):
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{bank.id}.bnk").write_bytes(bank.data)
    for ident, data in bank.media:
        (path / f"{ident}.wem").write_bytes(data)
    index = {"bank": bank.id, "events": bank.events, "media": [ident for ident, _ in bank.media]}
    (path / f"{bank.id}.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(index))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    user = commands.add_parser("build", help="Import WAV, MP3, OGG or compatible PCM/Vorbis WEM")
    user.add_argument("output", type=Path)
    user.add_argument("--bank", type=short_id, required=True, metavar="NAME")
    user.add_argument("--event", type=event_input, action="append", required=True, metavar="NAME=FILE")
    user.add_argument("--loop", type=short_id, action="append", default=[], metavar="NAME")
    user.add_argument("--2d", type=short_id, action="append", default=[], dest="non_spatial", metavar="NAME")

    demo = commands.add_parser("demo", help="Generate spatial, looping and 2D test events")
    demo.add_argument("output", type=Path)

    install = commands.add_parser("install", help="Stage existing v135 self-contained banks in a lab client")
    install.add_argument("lab", type=Path)
    install.add_argument("banks", type=Path, nargs="+")

    options = parser.parse_args(argv)
    try:
        if options.command == "demo":
            write_bundle(options.output, demo_bank())
        elif options.command == "install":
            for path in install_banks(options.lab, (src.read_bytes() for src in options.banks)):
                print(path)
        else:
            ids = {ident for ident, _ in options.event}
            if (set(options.loop) | set(options.non_spatial)) - ids:
                parser.error("--loop and --2d must refer to a declared event")
            clips = []
            for ident, path in options.event:
                spatial = ident not in options.non_spatial
                wem = (path.read_bytes() if path.suffix.lower() == ".wem"
                       else import_audio(path, channels=1 if spatial else 2))
                clips.append(AudioClip(ident, wem, loop=ident in options.loop, spatial=spatial))
            write_bundle(options.output, build_bank(options.bank, clips))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
