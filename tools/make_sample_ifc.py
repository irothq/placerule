# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Write examples/ifc/musterhaus-b.ifc from tools/sample_building.json (IFC4, millimetres).

Spaces from 'rect' get an IfcRectangleProfileDef (centred, as IFC defines it) and an object
placement at the rectangle's corner; 'poly' gets an IfcArbitraryClosedProfileDef; 'local_rect'
uses an explicit placement with rotation about Z. GlobalIds are derived from the space name so
the file is reproducible.
"""

import hashlib
import json
import math
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "tools" / "sample_building.json"
OUT = ROOT / "examples" / "ifc" / "musterhaus-b.ifc"
MM = 1000.0
HEIGHT_MM = 3000.0


def guid(seed: str) -> str:
    return ifcopenshell.guid.compress(hashlib.md5(seed.encode()).hexdigest())


def build(table: dict) -> ifcopenshell.file:
    f = ifcopenshell.file(schema="IFC4")
    origin = f.createIfcCartesianPoint((0.0, 0.0, 0.0))
    z = f.createIfcDirection((0.0, 0.0, 1.0))
    x = f.createIfcDirection((1.0, 0.0, 0.0))
    world = f.createIfcAxis2Placement3D(origin, z, x)
    ctx = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1.0e-5, world, None)
    body = f.createIfcGeometricRepresentationSubContext("Body", "Model", None, None, None, None, ctx, None, "MODEL_VIEW", None)
    units = f.createIfcUnitAssignment([
        f.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE"),
        f.createIfcSIUnit(None, "AREAUNIT", None, "SQUARE_METRE"),
    ])
    project = f.createIfcProject(guid("project"), None, table["project"], None, None, None, None, [ctx], units)

    def placement(relative_to, px=0.0, py=0.0, pz=0.0, rot_deg=0.0):
        a = math.radians(rot_deg)
        ref = f.createIfcDirection((round(math.cos(a), 12), round(math.sin(a), 12), 0.0))
        axis = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((px, py, pz)), z, ref)
        return f.createIfcLocalPlacement(relative_to, axis)

    site = f.createIfcSite(guid("site"), None, "Grundstueck", None, None, placement(None), None, None, "ELEMENT",
                           None, None, None, None, None)
    building = f.createIfcBuilding(guid("building"), None, "Haus B", None, None, placement(site.ObjectPlacement),
                                   None, None, "ELEMENT", None, None, None)
    f.createIfcRelAggregates(guid("rel-project"), None, None, None, project, [site])
    f.createIfcRelAggregates(guid("rel-site"), None, None, None, site, [building])

    storeys = []
    for st in table["storeys"]:
        elev = st["elevation_m"] * MM
        storey = f.createIfcBuildingStorey(guid("storey-" + st["name"]), None, st["name"], None, None,
                                           placement(building.ObjectPlacement, 0.0, 0.0, elev), None, None,
                                           "ELEMENT", elev)
        storeys.append(storey)
        spaces = []
        for sp in st["spaces"]:
            if "rect" in sp:
                rx, ry, w, h = (v * MM for v in sp["rect"])
                pos2d = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((w / 2, h / 2)), None)
                profile = f.createIfcRectangleProfileDef("AREA", None, pos2d, w, h)
                obj_pl = placement(storey.ObjectPlacement, rx, ry)
            elif "local_rect" in sp:
                lx, ly, w, h = (v * MM for v in sp["local_rect"])
                pos2d = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((lx + w / 2, ly + h / 2)), None)
                profile = f.createIfcRectangleProfileDef("AREA", None, pos2d, w, h)
                pl = sp["placement"]
                obj_pl = placement(storey.ObjectPlacement, pl["x"] * MM, pl["y"] * MM, 0.0, pl["rot_deg"])
            else:
                pts = [f.createIfcCartesianPoint((px * MM, py * MM)) for px, py in sp["poly"]]
                profile = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcPolyline(pts + [pts[0]]))
                obj_pl = placement(storey.ObjectPlacement)
            solid = f.createIfcExtrudedAreaSolid(profile, f.createIfcAxis2Placement3D(origin, None, None), z, HEIGHT_MM)
            rep = f.createIfcShapeRepresentation(body, "Body", "SweptSolid", [solid])
            shape = f.createIfcProductDefinitionShape(None, None, [rep])
            space = f.createIfcSpace(guid(f"space-{st['name']}-{sp['name']}"), None, sp["name"], None, None, obj_pl,
                                     shape, sp["long_name"], "ELEMENT", "INTERNAL", None)
            spaces.append(space)
        f.createIfcRelAggregates(guid("rel-storey-" + st["name"]), None, None, None, storey, spaces)
    f.createIfcRelAggregates(guid("rel-building"), None, None, None, building, storeys)
    return f


def main() -> int:
    table = json.loads(TABLE.read_text("utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    f = build(table)
    f.header.file_name.name = "musterhaus-b.ifc"
    f.header.file_name.time_stamp = "2026-11-06T00:00:00"
    f.header.file_name.author = ("irot",)
    f.header.file_name.organization = ("irot",)
    f.header.file_name.preprocessor_version = "IfcOpenShell"
    f.header.file_name.originating_system = "placerule tools/make_sample_ifc.py"
    f.write(str(OUT))
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
