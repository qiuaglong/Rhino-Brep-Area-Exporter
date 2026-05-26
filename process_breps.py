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


def match_by_proximity(polysurfaces, ann_map):
    """Match each polysurface to the nearest text annotation.

    ann_map: {obj_id: (text_string, Point3d)}
    Returns: [(ps_id, annotation_text), ...]
    """
    result = []
    for ps_id in polysurfaces:
        centroid = get_centroid_point(ps_id)
        if centroid is None:
            continue
        best_dist = float('inf')
        best_text = None
        for ann_id, (text, point) in ann_map.iteritems():
            if not text or not text.strip():
                continue
            dist = centroid.DistanceTo(point)
            if dist < best_dist:
                best_dist = dist
                best_text = text.strip()
        if best_text is not None:
            result.append((ps_id, best_text))
    return result


def get_face_areas(ps_id):
    """Explode a polysurface and return all individual face areas sorted descending."""
    face_ids = rs.ExplodePolysurfaces(ps_id, False)
    if not face_ids:
        return []
    areas = []
    for face_id in face_ids:
        a = rs.SurfaceArea(face_id)
        if isinstance(a, (list, tuple)):
            a = a[0]
        if a is not None:
            areas.append(a)
    rs.DeleteObjects(face_ids)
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
