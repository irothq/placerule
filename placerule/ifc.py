# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""IFC (BIM) → Placerule-Pro zones, and the round-trip check (PLAN B3). Needs ifcopenshell.

Zones are the footprints of IfcSpace, in the IFC world frame, converted to metres. Supported
geometry: IfcExtrudedAreaSolid along +Z with IfcRectangleProfileDef or IfcArbitraryClosedProfileDef
(IfcPolyline, or IfcIndexedPolyCurve without arcs). Anything else is reported, never guessed.
"""

from __future__ import annotations  # annotations naming np must not need numpy at import time

import copy
import math
import re
import unicodedata

try:  # optional dependencies (pip install 'placerule[ifc]'); the zone-name helpers below need neither
    import ifcopenshell
    import ifcopenshell.util.element as ifc_element
    import ifcopenshell.util.placement as ifc_placement
    import ifcopenshell.util.unit as ifc_unit
    import numpy as np
except ImportError:  # pragma: no cover - optional dependency
    ifcopenshell = None
    np = None

from .vocab import CONTEXT_URL, zone_keywords

ZONE_KEYWORDS = zone_keywords()

DEFAULTS_TEMPLATE = {
    "enter": "allow", "traverse": "allow", "stop": "allow", "manipulate": "deny",
    "record_video": "deny", "record_audio": "deny", "speak": "allow", "charge": "deny",
    "use_lift": "deny", "open_door": "deny",
}


def _ascii(text: str) -> str:
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def _fold(text: str) -> str:
    return _ascii(text.lower())


def guess_zone_type(*names: str | None) -> str | None:
    tokens = [t for n in names if n for t in re.split(r"[^a-z0-9]+", _fold(n)) if t]
    for zone_type, keywords in ZONE_KEYWORDS:
        for t in tokens:
            if any(t == k or t.startswith(k) or t.endswith(k) for k in keywords):
                return zone_type
    return None


def _clean(text: str, maxlen: int) -> str:
    out = re.sub(r"[^A-Za-z0-9._-]+", "-", _ascii(text)).strip("-._")
    return out[:maxlen] or "X"


def _axis2d(placement) -> np.ndarray:
    m = np.eye(3)
    if placement is None:
        return m
    loc = placement.Location.Coordinates
    m[0, 2], m[1, 2] = loc[0], loc[1]
    ref = getattr(placement, "RefDirection", None)
    if ref is not None:
        dx, dy = ref.DirectionRatios[0], ref.DirectionRatios[1]
        n = math.hypot(dx, dy)
        if n > 0:  # a zero direction has no angle; keep the identity rather than divide by zero
            dx, dy = dx / n, dy / n
            m[0, 0], m[0, 1], m[1, 0], m[1, 1] = dx, -dy, dy, dx
    return m


def _profile_points(profile) -> list[tuple[float, float]] | None:
    if profile.is_a("IfcRectangleProfileDef"):
        w, h = profile.XDim / 2, profile.YDim / 2
        local = [(-w, -h), (w, -h), (w, h), (-w, h)]
        m = _axis2d(profile.Position)
        return [tuple((m @ np.array([x, y, 1.0]))[:2]) for x, y in local]
    if profile.is_a("IfcArbitraryClosedProfileDef"):
        curve = profile.OuterCurve
        if curve.is_a("IfcPolyline"):
            pts = [tuple(p.Coordinates[:2]) for p in curve.Points]
        elif curve.is_a("IfcIndexedPolyCurve") and not any(s.is_a("IfcArcIndex") for s in (curve.Segments or [])):
            pts = [tuple(c[:2]) for c in curve.Points.CoordList]
        else:
            return None
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        return pts
    return None


def footprint(space, scale: float) -> list[list[float]] | None:
    """World-frame footprint of an IfcSpace in metres, or None if the geometry is not supported."""
    if space.Representation is None or space.ObjectPlacement is None:
        return None
    obj = ifc_placement.get_local_placement(space.ObjectPlacement)
    for rep in space.Representation.Representations:
        if rep.RepresentationIdentifier not in ("Body", "FootPrint"):
            continue
        for item in rep.Items:
            if not item.is_a("IfcExtrudedAreaSolid"):
                continue
            d = item.ExtrudedDirection.DirectionRatios
            if abs(d[0]) > 1e-9 or abs(d[1]) > 1e-9 or d[2] <= 0:
                continue
            pts = _profile_points(item.SweptArea)
            if not pts:
                continue
            solid = ifc_placement.get_axis2placement(item.Position) if item.Position else np.eye(4)
            m = obj @ solid
            out = []
            for x, y in pts:
                w = m @ np.array([x, y, 0.0, 1.0])
                out.append([round(float(w[0]) * scale, 3) + 0.0, round(float(w[1]) * scale, 3) + 0.0])
            return out
    return None


def _storey_of(space):
    parent = ifc_element.get_aggregate(space) or ifc_element.get_container(space)
    while parent is not None and not parent.is_a("IfcBuildingStorey"):
        parent = ifc_element.get_aggregate(parent)
    return parent


def _open(path: str):
    if ifcopenshell is None:
        raise RuntimeError("ifcopenshell is not installed (pip install 'placerule[ifc]')")
    try:
        return ifcopenshell.open(path)
    except Exception as e:  # the parser raises its own exception types; the caller needs one message
        raise ValueError(f"cannot read {path} as an IFC model: {e}") from None


def read_zones(path: str, prefix: str = "B1", language: str = "de") -> tuple[list[dict], list[dict], list[dict]]:
    """Return (levels, zones, notes). Labels are written in `language`, the language of the document."""
    f = _open(path)
    scale = ifc_unit.calculate_unit_scale(f)
    notes, zones, levels, used = [], [], {}, set()
    for space in f.by_type("IfcSpace"):
        storey = _storey_of(space)
        if storey is None:
            notes.append({"kind": "no_storey", "global_id": space.GlobalId, "name": space.Name})
            continue
        level = _clean(storey.Name or storey.GlobalId, 16)
        if level not in levels:
            elev = storey.Elevation if storey.Elevation is not None else 0.0
            levels[level] = {"level": level, "label": {language: storey.Name or level},
                             "elevation_m": round(elev * scale, 3)}
        poly = footprint(space, scale)
        if poly is None:
            notes.append({"kind": "unsupported_geometry", "global_id": space.GlobalId, "name": space.Name})
            continue
        zone_type = guess_zone_type(space.LongName, space.Name)
        if zone_type is None:
            notes.append({"kind": "unmapped_type", "global_id": space.GlobalId, "name": space.Name,
                          "long_name": space.LongName})
            zone_type = "room"
        zone_id = base = f"{prefix}-{level}-{_clean(space.Name or space.GlobalId, 40)}"
        n = 1
        while zone_id in used:  # models repeat names ('WC', 'Buero'); zone ids must not
            n += 1
            zone_id = f"{base}-{n}"
        if n > 1:
            notes.append({"kind": "duplicate_zone_id", "global_id": space.GlobalId, "name": space.Name,
                          "zone_id": zone_id})
        used.add(zone_id)
        zone = {"zone_id": zone_id, "zone_type": zone_type,
                "level": level, "ifc_global_id": space.GlobalId, "polygon": poly}
        if space.LongName:
            zone["label"] = {language: space.LongName}
        zones.append(zone)
    ordered_levels = sorted(levels.values(), key=lambda lv: lv["elevation_m"])
    return ordered_levels, zones, notes


META_REQUIRED = ("id", "revision", "language", "valid_from", "publisher", "place", "responsible")


def from_ifc(path: str, meta: dict, prefix: str = "B1", ref: str | None = None) -> tuple[dict, list[dict]]:
    """Build a Placerule-Pro document. meta carries the owner's part: id, revision, language,
    valid_from, publisher, place, responsible, and optionally defaults, rules and zone_extras."""
    missing = [k for k in META_REQUIRED if k not in meta]
    if missing:
        raise ValueError(f"meta is missing: {', '.join(missing)}")
    levels, zones, notes = read_zones(path, prefix, meta["language"])
    extras = meta.get("zone_extras", {})
    for z in zones:
        z.update(copy.deepcopy(extras.get(z["zone_id"], {})))
    unknown = sorted(set(extras) - {z["zone_id"] for z in zones})
    for zid in unknown:
        notes.append({"kind": "extra_for_unknown_zone", "zone_id": zid})
    doc = {
        "@context": CONTEXT_URL,
        "type": "Placerule",
        "placerule_version": "0.1",
        "id": meta["id"],
        "revision": meta["revision"],
        "profile": "pro",
        "language": meta["language"],
        "valid_from": meta["valid_from"],
    }
    if "valid_until" in meta:
        doc["valid_until"] = meta["valid_until"]
    doc.update({
        "publisher": meta["publisher"],
        "place": meta["place"],
        "map": {"kind": "ifc", "ref": ref or path, "unit": "m", "levels": levels},
        "zones": zones,
        "rules": copy.deepcopy(meta.get("rules", [])),
        "defaults": dict(meta.get("defaults", DEFAULTS_TEMPLATE)),
        "responsible": meta["responsible"],
    })
    return doc, notes


def ifc_check(doc: dict, path: str) -> dict:
    """Round trip: every IfcSpace has a zone and every IFC-linked zone has an IfcSpace."""
    f = _open(path)
    spaces = {s.GlobalId: s for s in f.by_type("IfcSpace")}
    linked = {z["ifc_global_id"]: z["zone_id"] for z in doc["zones"] if "ifc_global_id" in z}
    return {
        "spaces_without_zone": sorted(
            ({"global_id": g, "name": s.Name, "long_name": s.LongName} for g, s in spaces.items() if g not in linked),
            key=lambda x: x["global_id"]),
        "zones_without_space": sorted(zid for g, zid in linked.items() if g not in spaces),
        "zones_without_ifc_link": sorted(z["zone_id"] for z in doc["zones"] if "ifc_global_id" not in z),
    }
