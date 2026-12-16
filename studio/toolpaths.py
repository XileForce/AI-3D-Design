"""Stream Bambu plate extrusion, keeping only adjacent layer footprints."""
from collections import Counter, defaultdict
import math
import re

from PIL import Image, ImageDraw
import numpy as np
from scipy.ndimage import label, maximum_filter

_FIELDS = re.compile(r"([XYZE])([-+]?(?:\d+\.?\d*|\.\d+))")
_FEATURE = re.compile(r";\s*(?:TYPE|FEATURE):\s*(.*)", re.I)
_LAYER = re.compile(r";\s*(?:CHANGE_LAYER|LAYER_CHANGE|layer num/total_layer_count:|layer[: ]\s*\d)", re.I)


def inspect_plate(lines, nozzle):
    counts, tools = Counter(), Counter()
    positions = defaultdict(float)
    x = y = z = travel = 0.
    tool = 0
    absolute = e_absolute = True
    feature = "unknown"
    layer_z = previous = None
    pending = False
    layers = first = model = 0
    islands, unsupported_edges = [], []
    max_model_z = 0.
    bounds = [math.inf, math.inf, -math.inf, -math.inf]
    tool_features = defaultdict(Counter)
    segments = []
    arcs = 0
    first_area = 0.
    pitch = max(.15, nozzle)
    size = (math.ceil(370 / pitch), math.ceil(340 / pitch))

    def finish():
        nonlocal previous, first_area
        if not segments:
            return
        footprint = Image.new("L", size)
        draw = ImageDraw.Draw(footprint)
        for coords, kind in segments:
            draw.line(coords, fill=kind, width=2)
        box = footprint.getbbox()
        if box:
            pixels = np.asarray(footprint.crop(box))
            if layers == 1:
                first_area = round(float(np.count_nonzero(pixels % 2 == 1)) * pitch**2, 2)
            elif previous is not None:
                # Only flag entire unanchored components. Ordinary perimeter offsets
                # and partially supported bridges must not become floating islands.
                ids, n = label(pixels > 0, structure=np.ones((3, 3)))
                anchored = np.zeros(n+1, dtype=bool)
                prev = np.asarray(previous.crop(box))
                anchored[ids[prev > 0]] = True
                # External wall runs separated by more than a bead are suspect.
                # Keep bridge and infill paths out of this advisory measure.
                edges = pixels == 3
                if edges.any() and len(unsupported_edges) < 32:
                    unsupported = edges & (maximum_filter(prev, size=3) == 0)
                    area = float(unsupported.sum()) * pitch**2
                    if area > 6:
                        yy, xx = np.where(unsupported)
                        unsupported_edges.append(dict(layer=layers, estimated_area_mm2=round(area, 2),
                                                       xy_mm=[round((box[0]+xx.mean())*pitch, 2),
                                                              round((box[1]+yy.mean())*pitch, 2)]))
                masses = np.bincount(ids[pixels % 2 == 1], minlength=n+1)
                for idx in np.flatnonzero((~anchored) & (masses * pitch**2 >= 1.)):
                    if len(islands) < 24:
                        yy, xx = np.where(ids == idx)
                        islands.append({"layer": layers, "xy_mm": [round((box[0]+xx.mean())*pitch, 2),
                                                                  round((box[1]+yy.mean())*pitch, 2)]})
        previous = footprint
        segments.clear()

    for raw in lines:
        line = raw.decode("ascii", "ignore").strip()
        if line.startswith(";"):
            match = _FEATURE.match(line)
            if match:
                feature = match[1].strip().lower()
                counts[match[1].strip()] += 1
            elif _LAYER.match(line):
                pending = True
            continue
        line = line.partition(";")[0].strip().upper()
        if not line:
            continue
        op = line.split(None, 1)[0]
        if op in ("M82", "M83"):
            e_absolute = op == "M82"
        elif op in ("G90", "G91"):
            absolute = op == "G90"
        elif op.startswith("T") and op[1:].isdigit():
            tool = int(op[1:])
        elif op in ("G0", "G1", "G2", "G3", "G92"):
            fields = {k:float(v) for k,v in _FIELDS.findall(line)}
            if op == "G92":
                positions[tool] = fields.get("E", positions[tool])
                x, y, z = fields.get("X", x), fields.get("Y", y), fields.get("Z", z)
                continue
            ox, oy = x, y
            if absolute:
                x, y, z = fields.get("X", x), fields.get("Y", y), fields.get("Z", z)
            else:
                x += fields.get("X", 0)
                y += fields.get("Y", 0)
                z += fields.get("Z", 0)
            de = fields.get("E", 0.)
            if e_absolute and "E" in fields:
                de -= positions[tool]
            positions[tool] += de
            distance = math.hypot(x-ox, y-oy)
            if feature == "custom":
                continue
            if de <= 1e-7 or distance == 0:
                travel += distance
                continue
            if pending or layer_z is None or z > layer_z + .001:
                finish()
                layers += 1
                pending, layer_z = False, z
            if layers == 1:
                first += 1
            counts["moves:"+feature] += 1
            tools[str(tool)] += 1
            tool_features[str(tool)][feature] += 1
            if any(t in feature for t in ("purge", "prime tower", "wipe tower", "skirt")):
                counts["purge_or_skirt"] += 1
                continue
            auxiliary = "support" in feature or "brim" in feature
            bounds[0] = min(bounds[0], ox, x)
            bounds[1] = min(bounds[1], oy, y)
            bounds[2] = max(bounds[2], ox, x)
            bounds[3] = max(bounds[3], oy, y)
            if not auxiliary and feature != "ironing":
                max_model_z = max(max_model_z, z)
                model += 1
            if op in ("G2", "G3"):
                arcs += 1
            kind = 2 if auxiliary else 3 if feature in {"outer wall","overhang wall","external perimeter"} else 1
            segments.append(((ox/pitch, oy/pitch, x/pitch, y/pitch), kind))
    finish()
    return dict(layer_count=layers, first_layer_extrusion_moves=first, model_extrusion_segments=model,
                first_layer_contact_estimate_mm2=first_area, total_extrusion_moves=sum(tools.values()),
                tools=dict(tools), travel_mm=round(travel, 2), type_counts=dict(counts),
                unsupported_islands=islands, arcs_approximated=arcs, max_model_z_mm=max_model_z,
                unsupported_edge_estimates=unsupported_edges, tool_features=dict(tool_features),
                deposited_bounds_mm=bounds if model else None)
