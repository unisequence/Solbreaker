"""CLI and compatibility facade for the modular WoT PC -> Blitz importer."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
from pathlib import Path

from .wot_pc import (
    BIN_SECTION_MAGIC,
    EBR_BRANCH_SPECS,
    PACKED_XML_MAGIC,
    SPG_TIER10_SPECS,
    PackagePool,
    PrimitiveMesh,
    SpgSpec,
    WheeledSpec,
    _build_sc2_scg,
    _build_tank_sc2_from_template,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    install_ebr_105,
    install_ebr_branch,
    install_wheeled_vehicle,
    load_primitives_from_bytes,
    parse_bin_sections,
    parse_packed_xml,
    parse_primitive_pair,
    register_component,
    register_tech_tree_entries,
    render_tank_icons,
)


def main(argv: list[str] | None = None) -> int:
    from .wot_pc.required import branches

    installers = {key: installer for key, (_, installer) in branches().items()}
    parser = argparse.ArgumentParser(
        description='Import World of Tanks vehicles into a separate Blitz 11.22 lab client.',
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--packages', type=Path, help='Existing World of Tanks res/packages directory')
    source.add_argument('--download-to', type=Path, help='Dedicated package cache for Steam QR download')
    parser.add_argument('--client', type=Path, required=True, help='Prepared lab client directory')
    parser.add_argument('--branch', choices=(*installers, 'all'), default='ebr')
    parser.add_argument('--tank', action='append', default=None, help='Specific tank tag(s)')
    args = parser.parse_args(argv)
    if args.branch == 'all' and args.tank:
        parser.error('--tank requires a single branch')
    lock = nullcontext()
    if args.download_to is not None:
        from .client_lock import client_configuration_access
        from .connection import ensure_lab
        from .platform_runtime import require_executable_idle
        from .wot_pc.depot import download_packages

        lab, _ = ensure_lab(args.client.parent)
        if args.client.resolve() != (lab/'client').resolve():
            parser.error('--download-to requires the client folder of a prepared lab')
        lock = client_configuration_access(lab)
        args.packages = download_packages(args.download_to)

    selected = installers if args.branch == 'all' else {args.branch: installers[args.branch]}
    results = []
    with lock:
        if args.download_to is not None:
            require_executable_idle(args.client/'wotblitz.exe')
        for installer in selected.values():
            results.extend(installer(args.packages, args.client, tanks=args.tank))
        if args.client.name == 'client' and (args.client.parent/'documents').is_dir():
            from . import client_practice_picker
            try:
                client_practice_picker.install(args.client.parent, force=True)
            except (OSError, ValueError):
                pass
    print(json.dumps(results, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
