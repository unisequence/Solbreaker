"""Import vehicle meshes, textures, and definitions from a user's World of Tanks PC packages.

Reads BigWorld PackedSection (0x62a14e45) XML/visual files and BinSection
(0x42a14e65) .primitives_processed geometry from local WoT PC .pkg archives,
converting them into Blitz 11.21 SC2/SCG models, DVPL textures, and XML
vehicle definitions.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
import zipfile

import numpy as np


from .bigworld import (
    BIN_SECTION_MAGIC,
    PACKED_XML_MAGIC,
    PackagePool,
    PrimitiveMesh,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    _decode_packed_value,
    _extract_submesh,
    _orient_tris,
    _parse_vec3,
    _unpack_norm_10_10_10_2,
    extract_pc_pitch_limits,
    extract_visual_hardpoints,
    load_primitives_from_bytes,
    parse_bin_sections,
    parse_packed_xml,
    parse_primitive_pair,
)
from .textures import (
    _dxt1_to_bc1_srgb,
    _dxt5nm_force_red,
    _make_bgra_dds,
    _make_pvr_l8,
    _make_solid_dds,
)
from .icons import _rasterize_tank_view, render_tank_icons
from .sc2_patcher import (
    _build_sc2_scg,
    _build_tank_sc2_from_template,
    _identity_transform,
    _ortho_tb,
    _pack_dava_vertices,
    select_donor_sc2,
)
from .blitz_xml import (
    _add_armor_block,
    _add_models,
    _build_shared_shots,
    _materialize_dir,
    _sub,
    build_vehicle_xml,
    register_component,
    register_tech_tree_entries,
)


# ---------------------------------------------------------------------------
# BigWorld PackedSection (binary XML / .visual_processed / .model)
# ---------------------------------------------------------------------------





# ---------------------------------------------------------------------------
# BigWorld BinSection (.primitives_processed)
# ---------------------------------------------------------------------------













# ---------------------------------------------------------------------------
# Blitz 11.21 SC2 / SCG tank model & collision mesh builder
# ---------------------------------------------------------------------------






































# ---------------------------------------------------------------------------
# Component XML registration, TechTree YAML, and 3D tank icon renderer
# ---------------------------------------------------------------------------



















