"""UI marker opacity patch for the recon bridge.

The native recon hooks live in solbreaker/native/client_dll/recon_bridge.c.
"""
from __future__ import annotations

MARKER_OPACITY = {
    "UI/Screens/Battle/Minimap.yaml.dvpl": "VehicleMarker",
    "UI/Screens/Battle/VehicleUIObjectMarker/VehicleUIObjectMarker.yaml.dvpl":
        "VehicleUIObjectMarker",
}


def add_marker_opacity(document, relative):
    """Give one marker prototype the UIOpacityComponent the bridge drives.

    Pure transform of a parsed DAVA UI document. Opacity 1 keeps the native
    look; the component is the only addition. An unexpected existing
    component is refused rather than overwritten.
    """
    name = MARKER_OPACITY[relative]
    matches = [item for item in document.get("Prototypes", []) if item.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"Unsupported marker prototype: {name}")
    components = matches[0].setdefault("components", {})
    existing = components.get("UIOpacityComponent")
    if existing is None:
        components["UIOpacityComponent"] = {"opacity": 1.0}
    elif existing != {"opacity": 1.0}:
        raise ValueError(f"Unexpected native opacity on {name}")
    return document
