# -*- coding: utf-8 -*-
# process_breps.py
# Run inside Rhino 8 via _RunPythonScript
# Processes the active document's polysurfaces and outputs area data to CSV.

import rhinoscriptsyntax as rs
import scriptcontext as sc
import Rhino
import csv
import os


def get_annotation_info(obj_id):
    """Return (text_string, Point3d) for a text annotation, or (None, None)."""
    rhobj = sc.doc.Objects.Find(obj_id)
    if rhobj is None:
        return None, None
    geom = rhobj.Geometry

    # TextDot: 3D point with text
    if isinstance(geom, Rhino.Geometry.TextDot):
        return geom.Text, geom.Point

    # TextEntity: annotation text with a plane
    if isinstance(geom, Rhino.Geometry.TextEntity):
        return geom.PlainText, geom.Plane.Origin

    return None, None


def get_centroid_point(ps_id):
    """Return a Rhino.Geometry.Point3d for the polysurface's bounding-box center."""
    bbox = rs.BoundingBox(ps_id)
    if bbox is None:
        return None
    # bbox[0] = min corner, bbox[6] = max corner
    return Rhino.Geometry.Point3d(
        (bbox[0].X + bbox[6].X) / 2.0,
        (bbox[0].Y + bbox[6].Y) / 2.0,
        (bbox[0].Z + bbox[6].Z) / 2.0
    )


def is_object_visible(obj_id):
    """Return True if object is visible: not individually hidden and on a visible layer."""
    rhobj = sc.doc.Objects.Find(obj_id)
    if rhobj is None:
        return False
    # Check object-level hidden state
    try:
        if getattr(rhobj, 'IsHidden', False):
            return False
    except:
        pass
    # Check layer visibility
    layer = sc.doc.Layers.FindIndex(rhobj.Attributes.LayerIndex)
    if layer is not None and not layer.IsVisible:
        return False
    return True


def collect_objects():
    """Return (polysurface_ids, text_annotation_ids) from visible objects only."""
    polysurfaces = []
    annotations = []
    for obj_id in rs.AllObjects():
        if not is_object_visible(obj_id):
            continue
        if rs.IsPolysurface(obj_id):
            polysurfaces.append(obj_id)
        else:
            rhobj = sc.doc.Objects.Find(obj_id)
            if rhobj:
                geom = rhobj.Geometry
                if isinstance(geom, (Rhino.Geometry.TextDot, Rhino.Geometry.TextEntity)):
                    annotations.append(obj_id)
    return polysurfaces, annotations


def match_by_proximity(polysurfaces, ann_map, max_distance=None):
    """Match each polysurface to the nearest text annotation using one-to-one matching.

    Pairs are formed greedily by global distance order: the closest
    (polysurface, annotation) pair is matched first, then both are
    removed from the pool.  No annotation or polysurface is ever reused.

    ann_map: {obj_id: (text_string, Point3d)}
    max_distance: optional distance threshold; pairs beyond this are dropped.
    Returns: [(ps_id, annotation_text), ...]
    """
    # Build all valid candidate pairs with their distances
    candidates = []  # (distance, ps_id, ann_id, ann_text)
    for ps_id in polysurfaces:
        centroid = get_centroid_point(ps_id)
        if centroid is None:
            continue
        for ann_id, (text, point) in ann_map.iteritems():
            if not text or not text.strip():
                continue
            dist = centroid.DistanceTo(point)
            candidates.append((dist, ps_id, ann_id, text.strip()))

    # Sort by distance ascending — closest pairs get priority
    candidates.sort(key=lambda x: x[0])

    used_ps = set()
    used_ann = set()
    result = []

    for dist, ps_id, ann_id, ann_text in candidates:
        if max_distance is not None and dist > max_distance:
            continue
        if ps_id in used_ps:
            continue
        if ann_id in used_ann:
            continue
        result.append((ps_id, ann_text))
        used_ps.add(ps_id)
        used_ann.add(ann_id)

    return result


def get_face_areas(ps_id):
    """Return all individual face areas of a polysurface sorted descending.

    Uses the RhinoCommon API to iterate brep.Faces directly instead of
    rs.ExplodePolysurfaces, which can miss faces on some geometry types.
    """
    rhobj = sc.doc.Objects.Find(ps_id)
    if rhobj is None:
        return []
    geom = rhobj.Geometry

    # Extrusion is a lightweight object — convert to Brep first
    if isinstance(geom, Rhino.Geometry.Extrusion):
        brep = geom.ToBrep()
    elif isinstance(geom, Rhino.Geometry.Brep):
        brep = geom
    else:
        return []

    areas = []
    for face in brep.Faces:
        amp = Rhino.Geometry.AreaMassProperties.Compute(face)
        if amp is not None:
            areas.append(amp.Area)

    areas.sort(reverse=True)
    return areas


def main():
    doc_path = sc.doc.Path
    if not doc_path:
        print "ERROR: Document not saved. Save the .3dm file before running."
        return

    rs.EnableRedraw(False)

    polysurfaces, annotations = collect_objects()
    total_all = len(rs.AllObjects())
    print "Total objects in document: {}".format(total_all)
    print "Visible polysurfaces: {}, Visible text annotations: {}".format(len(polysurfaces), len(annotations))

    # Build annotation lookup: {id: (text, point)}
    ann_map = {}
    for ann_id in annotations:
        text, point = get_annotation_info(ann_id)
        if text is not None and point is not None:
            ann_map[ann_id] = (text, point)

    matches = match_by_proximity(polysurfaces, ann_map)
    print "Matched: {} polysurfaces to text annotations".format(len(matches))

    # Compute face areas for each matched polysurface
    # rows: [(annotation_text, total_area, [face_areas_sorted_desc]), ...]
    rows = []
    max_faces = 0
    for ps_id, ann_text in matches:
        face_areas = get_face_areas(ps_id)
        total_area = sum(face_areas)
        rows.append((ann_text, total_area, face_areas))
        if len(face_areas) > max_faces:
            max_faces = len(face_areas)

    # Output CSV beside the .3dm file
    folder = os.path.dirname(doc_path)
    basename = os.path.splitext(os.path.basename(doc_path))[0]
    output_path = os.path.join(folder, basename + ".csv")

    with open(output_path, "wb") as f:
        writer = csv.writer(f)
        # Header
        header = ["annotation_number", "total_surface_area"]
        for i in range(1, max_faces + 1):
            header.append("face_{}_area".format(i))
        writer.writerow(header)
        # Data rows
        for ann_text, total_area, face_areas in rows:
            row = [ann_text, str(total_area)]
            for area in face_areas:
                row.append(str(area))
            # Pad remaining face columns with empty string
            for _ in range(len(face_areas), max_faces):
                row.append("")
            writer.writerow(row)

    rs.EnableRedraw(True)
    print "Done. Output: " + output_path


if __name__ == "__main__":
    main()
