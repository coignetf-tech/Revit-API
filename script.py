# -*- coding: utf-8 -*-
"""pyRevit button script.

Repère les éléments des catégories "tableaux/baies" qui intersectent
les plans de référence sélectionnés et écrit le nom des plans dans le
paramètre Commentaires.
"""

from pyrevit import revit, script
from Autodesk.Revit.DB import (
    BuiltInCategory,
    BuiltInParameter,
    ElementMulticategoryFilter,
    FamilyInstance,
    FilteredElementCollector,
    GeometryInstance,
    Options,
    ReferencePlane,
    Solid,
    Transform,
)
from System.Collections.Generic import List


logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc


# Adaptez cette liste si vos familles "tableaux/baies" sont dans d'autres catégories.
TARGET_CATEGORIES = [
    BuiltInCategory.OST_ElectricalEquipment,  # tableaux électriques
    BuiltInCategory.OST_MechanicalEquipment,  # baies techniques (si besoin)
]

# Tolérance en pieds Revit (~1 mm)
TOLERANCE = 0.00328


def multiply_transform(base_transform, extra_transform):
    """Compatibilité IronPython/Revit pour concaténer des transformations."""
    if base_transform is None:
        return extra_transform
    return base_transform.Multiply(extra_transform)


def get_solids(geometry_element, current_transform):
    """Récupère récursivement les solides d'un GeometryElement."""
    solids = []

    if geometry_element is None:
        return solids

    for geom_obj in geometry_element:
        if isinstance(geom_obj, Solid):
            if geom_obj.Volume > 1e-9 and geom_obj.Faces.Size > 0:
                if current_transform is not None and current_transform != Transform.Identity:
                    solids.append(SolidUtils_CreateTransformed(geom_obj, current_transform))
                else:
                    solids.append(geom_obj)

        elif isinstance(geom_obj, GeometryInstance):
            inst_geom = geom_obj.GetInstanceGeometry()
            next_transform = multiply_transform(current_transform, geom_obj.Transform)
            solids.extend(get_solids(inst_geom, next_transform))

    return solids


def SolidUtils_CreateTransformed(solid, transform):
    """Wrapper séparé pour éviter les imports globaux inutiles."""
    from Autodesk.Revit.DB import SolidUtils

    return SolidUtils.CreateTransformed(solid, transform)


def element_solids(element):
    """Récupère les solides d'un élément."""
    opts = Options()
    opts.IncludeNonVisibleObjects = False
    opts.DetailLevel = Autodesk_Revit_DB_ViewDetailLevel_Fine()

    geom = element.get_Geometry(opts)
    return get_solids(geom, None)


def Autodesk_Revit_DB_ViewDetailLevel_Fine():
    """Accès local pour limiter le nombre d'imports en tête de fichier."""
    from Autodesk.Revit.DB import ViewDetailLevel

    return ViewDetailLevel.Fine


def point_plane_signed_distance(plane, point):
    """Distance signée d'un point au plan."""
    normal = plane.Normal
    origin = plane.Origin
    vector = point - origin
    return normal.DotProduct(vector)


def solid_intersects_plane(solid, plane):
    """Détermine si un solide traverse un plan infini."""
    min_dist = None
    max_dist = None

    for edge in solid.Edges:
        curve = edge.AsCurve()
        p0 = curve.GetEndPoint(0)
        p1 = curve.GetEndPoint(1)

        d0 = point_plane_signed_distance(plane, p0)
        d1 = point_plane_signed_distance(plane, p1)

        if min_dist is None:
            min_dist = min(d0, d1)
            max_dist = max(d0, d1)
        else:
            min_dist = min(min_dist, d0, d1)
            max_dist = max(max_dist, d0, d1)

        if abs(d0) <= TOLERANCE or abs(d1) <= TOLERANCE:
            return True

    if min_dist is None or max_dist is None:
        return False

    return min_dist <= TOLERANCE and max_dist >= -TOLERANCE


def get_selected_reference_planes():
    """Retourne les plans de référence sélectionnés."""
    selected_ids = uidoc.Selection.GetElementIds()
    planes = []

    for elem_id in selected_ids:
        elem = doc.GetElement(elem_id)
        if isinstance(elem, ReferencePlane):
            planes.append(elem)

    return planes


def get_target_elements():
    """Retourne les éléments candidats (tableaux/baies)."""
    cat_ids = List[BuiltInCategory](TARGET_CATEGORIES)
    cat_filter = ElementMulticategoryFilter(cat_ids)

    return [
        e
        for e in FilteredElementCollector(doc)
        .WherePasses(cat_filter)
        .WhereElementIsNotElementType()
        if isinstance(e, FamilyInstance)
    ]


def set_comments(element, value):
    """Écrit la valeur dans le paramètre Commentaires instance."""
    param = element.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if param and not param.IsReadOnly:
        param.Set(value)
        return True
    return False


def main():
    ref_planes = get_selected_reference_planes()
    if not ref_planes:
        script.exit("Sélectionnez au moins un plan de référence avant de lancer le script.")

    target_elements = get_target_elements()
    if not target_elements:
        script.exit("Aucun élément cible trouvé dans les catégories configurées.")

    updated = 0

    with revit.Transaction("Commentaires depuis plans de référence"):
        for elem in target_elements:
            solids = element_solids(elem)
            if not solids:
                continue

            collided_plane_names = []

            for ref_plane in ref_planes:
                plane = ref_plane.GetPlane()
                intersects = False

                for solid in solids:
                    if solid_intersects_plane(solid, plane):
                        intersects = True
                        break

                if intersects:
                    collided_plane_names.append(ref_plane.Name)

            if collided_plane_names:
                comment_value = "; ".join(collided_plane_names)
                if set_comments(elem, comment_value):
                    updated += 1

    logger.info("Terminé. %s élément(s) mis à jour.", updated)


if __name__ == "__main__":
    main()
