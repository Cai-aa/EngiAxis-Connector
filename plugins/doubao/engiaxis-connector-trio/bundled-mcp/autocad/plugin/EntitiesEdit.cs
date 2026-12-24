using System;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;

namespace CadAgentHub.AutoCAD
{
    internal static class EntitiesEdit
    {
        internal static object ModifyEntities(Dictionary<string, object> p)
        {
            var handles = JsonArgs.StrList(p, "handles");
            if (handles.Count == 0) throw new ArgumentException("modify_entities requires handles[].");
            var updated = new List<string>();
            var missing = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    foreach (var h in handles)
                    {
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) { missing.Add(h); continue; }
                        var ent = tr.GetObject(oid, OpenMode.ForWrite) as Entity;
                        if (ent == null) { missing.Add(h); continue; }

                        DrawingCore.ApplyCommonProps(ent, db, tr, p);

                        if (JsonArgs.Has(p, "text_content"))
                        {
                            var txt = JsonArgs.Str(p, "text_content");
                            if (ent is DBText dt) dt.TextString = txt;
                            else if (ent is MText mt) mt.Contents = txt;
                            else if (ent is Dimension dim) dim.DimensionText = txt;
                        }
                        if (JsonArgs.Has(p, "text_height"))
                        {
                            var th = JsonArgs.Num(p, "text_height");
                            if (th > 0)
                            {
                                if (ent is DBText dt) dt.Height = th;
                                else if (ent is MText mt) mt.TextHeight = th;
                            }
                        }
                        if (JsonArgs.Has(p, "rotation_deg"))
                        {
                            var rad = JsonArgs.DegToRad(JsonArgs.Num(p, "rotation_deg"));
                            if (ent is DBText dt) dt.Rotation = rad;
                            else if (ent is MText mt) mt.Rotation = rad;
                            else if (ent is BlockReference br) br.Rotation = rad;
                        }
                        if (JsonArgs.Has(p, "radius"))
                        {
                            var r = JsonArgs.Num(p, "radius");
                            if (r > 0)
                            {
                                if (ent is Circle c) c.Radius = r;
                                else if (ent is Arc a) a.Radius = r;
                            }
                        }
                        if (JsonArgs.Has(p, "closed") && ent is Polyline pl)
                        {
                            pl.Closed = JsonArgs.Bool(p, "closed", pl.Closed);
                        }
                        if (ent is Hatch hatch)
                        {
                            var hp = JsonArgs.OptStr(p, "hatch_pattern", null);
                            var hs = JsonArgs.OptNum(p, "hatch_scale");
                            if (!string.IsNullOrEmpty(hp))
                            {
                                hatch.SetHatchPattern(HatchPatternType.PreDefined, hp);
                            }
                            if (hs.HasValue && hs.Value > 0 && !string.Equals(hatch.PatternName, "SOLID", StringComparison.OrdinalIgnoreCase))
                            {
                                hatch.PatternScale = hs.Value;
                            }
                            try { hatch.EvaluateHatch(true); } catch { }
                        }
                        updated.Add(h);
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "updated", updated }, { "missing", missing } };
        }

        internal static object TransformEntities(Dictionary<string, object> p)
        {
            var handles = JsonArgs.StrList(p, "handles");
            if (handles.Count == 0) throw new ArgumentException("transform_entities requires handles[].");
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var keepSource = JsonArgs.Bool(p, "keep_source", false);
            var outHandles = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    foreach (var h in handles)
                    {
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) continue;
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        var owner = (BlockTableRecord)tr.GetObject(ent.OwnerId, OpenMode.ForWrite);

                        if (action == "copy")
                        {
                            var count = Math.Max(1, Math.Min(100, JsonArgs.IntOr(p, "count", 1)));
                            var disp = JsonArgs.Pt3(p, "displacement");
                            var vec = new Vector3d(disp.X, disp.Y, disp.Z);
                            for (var k = 1; k <= count; k++)
                            {
                                var clone = (Entity)ent.Clone();
                                clone.TransformBy(Matrix3d.Displacement(vec * k));
                                DraftingWrite.AppendEntity(owner, tr, clone);
                                outHandles.Add(clone.Handle.ToString());
                            }
                            continue;
                        }

                        Matrix3d matrix;
                        if (action == "move")
                        {
                            var disp = JsonArgs.Pt3(p, "displacement");
                            matrix = Matrix3d.Displacement(new Vector3d(disp.X, disp.Y, disp.Z));
                        }
                        else if (action == "rotate")
                        {
                            var bp = JsonArgs.Pt3(p, "base_point");
                            var ang = JsonArgs.DegToRad(JsonArgs.Num(p, "angle_deg"));
                            matrix = Matrix3d.Rotation(ang, Vector3d.ZAxis, bp);
                        }
                        else if (action == "scale")
                        {
                            var bp = JsonArgs.Pt3(p, "base_point");
                            var f = JsonArgs.Num(p, "factor");
                            if (Math.Abs(f) < 1e-8) throw new ArgumentException("scale factor must be non-zero.");
                            matrix = Matrix3d.Scaling(f, bp);
                        }
                        else if (action == "mirror")
                        {
                            var a1 = JsonArgs.Pt3(p, "axis_p1");
                            var a2 = JsonArgs.Pt3(p, "axis_p2");
                            matrix = Matrix3d.Mirroring(new Line3d(a1, a2));
                        }
                        else
                        {
                            throw new ArgumentException("Unsupported transform action: " + action);
                        }

                        if (keepSource)
                        {
                            var clone = (Entity)ent.Clone();
                            clone.TransformBy(matrix);
                            DraftingWrite.AppendEntity(owner, tr, clone);
                            outHandles.Add(clone.Handle.ToString());
                        }
                        else
                        {
                            ent.UpgradeOpen();
                            ent.TransformBy(matrix);
                            outHandles.Add(ent.Handle.ToString());
                        }
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "action", action }, { "count", outHandles.Count }, { "handles", outHandles } };
        }

        internal static object ArrayEntities(Dictionary<string, object> p)
        {
            var handles = JsonArgs.StrList(p, "handles");
            if (handles.Count == 0) throw new ArgumentException("array_entities requires handles[].");
            var kind = JsonArgs.Str(p, "kind").ToLowerInvariant();
            var created = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var sources = new List<Entity>();
                    foreach (var h in handles)
                    {
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) continue;
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent != null) sources.Add(ent);
                    }
                    if (sources.Count == 0) throw new ArgumentException("No valid source entities found.");

                    if (kind == "rectangular" || kind == "rect")
                    {
                        var rows = Math.Max(1, Math.Min(100, JsonArgs.Int(p, "rows")));
                        var cols = Math.Max(1, Math.Min(100, JsonArgs.Int(p, "columns")));
                        var rowSp = JsonArgs.Num(p, "row_spacing");
                        var colSp = JsonArgs.Num(p, "col_spacing");
                        var rot = JsonArgs.DegToRad(JsonArgs.NumOr(p, "angle_deg", 0.0));
                        var cos = Math.Cos(rot);
                        var sin = Math.Sin(rot);
                        for (var r = 0; r < rows; r++)
                        {
                            for (var c = 0; c < cols; c++)
                            {
                                if (r == 0 && c == 0) continue;
                                var lx = c * colSp;
                                var ly = r * rowSp;
                                var dx = lx * cos - ly * sin;
                                var dy = lx * sin + ly * cos;
                                var m = Matrix3d.Displacement(new Vector3d(dx, dy, 0));
                                foreach (var src in sources)
                                {
                                    var owner = (BlockTableRecord)tr.GetObject(src.OwnerId, OpenMode.ForWrite);
                                    var clone = (Entity)src.Clone();
                                    clone.TransformBy(m);
                                    DraftingWrite.AppendEntity(owner, tr, clone);
                                    created.Add(clone.Handle.ToString());
                                }
                            }
                        }
                    }
                    else if (kind == "polar")
                    {
                        var center = JsonArgs.Pt3(p, "center");
                        var count = Math.Max(2, Math.Min(360, JsonArgs.Int(p, "count")));
                        var fillDeg = JsonArgs.NumOr(p, "fill_angle_deg", 360.0);
                        var rotateItems = JsonArgs.Bool(p, "rotate_items", true);
                        var stepDeg = Math.Abs(fillDeg - 360.0) < 1e-6 ? 360.0 / count : fillDeg / (count - 1);
                        for (var k = 1; k < count; k++)
                        {
                            var ang = JsonArgs.DegToRad(stepDeg * k);
                            var m = rotateItems
                                ? Matrix3d.Rotation(ang, Vector3d.ZAxis, center)
                                : Matrix3d.Displacement(new Vector3d(0, 0, 0));
                            foreach (var src in sources)
                            {
                                var owner = (BlockTableRecord)tr.GetObject(src.OwnerId, OpenMode.ForWrite);
                                var clone = (Entity)src.Clone();
                                if (rotateItems)
                                {
                                    clone.TransformBy(m);
                                }
                                else
                                {
                                    var ext = src.GeometricExtents;
                                    var mid = new Point3d((ext.MinPoint.X + ext.MaxPoint.X) * 0.5, (ext.MinPoint.Y + ext.MaxPoint.Y) * 0.5, 0);
                                    var rotatedMid = mid.TransformBy(Matrix3d.Rotation(ang, Vector3d.ZAxis, center));
                                    clone.TransformBy(Matrix3d.Displacement(rotatedMid - mid));
                                }
                                DraftingWrite.AppendEntity(owner, tr, clone);
                                created.Add(clone.Handle.ToString());
                            }
                        }
                    }
                    else
                    {
                        throw new ArgumentException("Unsupported array kind: " + kind);
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "kind", kind }, { "created_count", created.Count }, { "handles", created } };
        }

        internal static object GeometryOps(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var doc = DrawingCore.GetActiveDoc();
            var created = new List<string>();
            var erased = new List<string>();

            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    if (action == "offset")
                    {
                        var handles = JsonArgs.StrList(p, "handles");
                        var distance = JsonArgs.Num(p, "distance");
                        var sidePt = JsonArgs.OptPt3(p, "side_point");
                        foreach (var h in handles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, h);
                            if (oid.IsNull) continue;
                            var curve = tr.GetObject(oid, OpenMode.ForRead) as Curve;
                            if (curve == null) continue;
                            var signedDist = distance;
                            if (sidePt.HasValue)
                            {
                                var closest = curve.GetClosestPointTo(sidePt.Value, false);
                                var param = curve.GetParameterAtPoint(closest);
                                var tangent = curve.GetFirstDerivative(param);
                                var toSide = sidePt.Value - closest;
                                var crossZ = tangent.X * toSide.Y - tangent.Y * toSide.X;
                                signedDist = crossZ >= 0 ? Math.Abs(distance) : -Math.Abs(distance);
                            }
                            var offsets = curve.GetOffsetCurves(signedDist);
                            var owner = (BlockTableRecord)tr.GetObject(curve.OwnerId, OpenMode.ForWrite);
                            foreach (DBObject obj in offsets)
                            {
                                var newEnt = obj as Entity;
                                if (newEnt != null)
                                {
                                    DraftingWrite.AppendEntity(owner, tr, newEnt);
                                    created.Add(newEnt.Handle.ToString());
                                }
                            }
                        }
                    }
                    else if (action == "fillet" || action == "chamfer")
                    {
                        var handles = JsonArgs.StrList(p, "handles");
                        if (handles.Count != 2) throw new ArgumentException(action + " requires exactly 2 line handles.");
                        var id1 = DrawingCore.TryGetObjectId(db, handles[0]);
                        var id2 = DrawingCore.TryGetObjectId(db, handles[1]);
                        if (id1.IsNull || id2.IsNull) throw new ArgumentException("One or both line handles not found.");
                        var l1 = tr.GetObject(id1, OpenMode.ForWrite) as Line;
                        var l2 = tr.GetObject(id2, OpenMode.ForWrite) as Line;
                        if (l1 == null || l2 == null) throw new ArgumentException(action + " supports two Line entities.");

                        if (!IntersectLines2d(l1, l2, out var inter))
                            throw new ArgumentException("Lines are parallel and cannot be " + action + "ed.");

                        var p1Far = l1.StartPoint.DistanceTo(inter) >= l1.EndPoint.DistanceTo(inter) ? l1.StartPoint : l1.EndPoint;
                        var p2Far = l2.StartPoint.DistanceTo(inter) >= l2.EndPoint.DistanceTo(inter) ? l2.StartPoint : l2.EndPoint;
                        var u1 = (p1Far - inter).GetNormal();
                        var u2 = (p2Far - inter).GetNormal();
                        var owner = (BlockTableRecord)tr.GetObject(l1.OwnerId, OpenMode.ForWrite);

                        if (action == "fillet")
                        {
                            var radius = Math.Max(0.0, JsonArgs.NumOr(p, "radius", 0.0));
                            if (radius < 1e-6)
                            {
                                SetLineEnd(l1, p1Far, inter);
                                SetLineEnd(l2, p2Far, inter);
                            }
                            else
                            {
                                var dot = Math.Max(-1.0, Math.Min(1.0, u1.DotProduct(u2)));
                                var theta = Math.Acos(dot);
                                var tanDist = radius / Math.Tan(theta * 0.5);
                                var t1 = inter + u1 * tanDist;
                                var t2 = inter + u2 * tanDist;
                                var bisector = (u1 + u2).GetNormal();
                                var centerDist = radius / Math.Sin(theta * 0.5);
                                var center = inter + bisector * centerDist;

                                SetLineEnd(l1, p1Far, t1);
                                SetLineEnd(l2, p2Far, t2);
                                var a1 = Math.Atan2(t1.Y - center.Y, t1.X - center.X);
                                var a2 = Math.Atan2(t2.Y - center.Y, t2.X - center.X);
                                var cross = (t1.X - center.X) * (t2.Y - center.Y) - (t1.Y - center.Y) * (t2.X - center.X);
                                var sa = cross >= 0 ? a1 : a2;
                                var ea = cross >= 0 ? a2 : a1;
                                var arc = new Arc(center, radius, sa, ea) { Layer = l1.Layer };
                                DraftingWrite.AppendEntity(owner, tr, arc);
                                created.Add(arc.Handle.ToString());
                            }
                        }
                        else
                        {
                            var d1 = Math.Max(0.0, JsonArgs.NumOr(p, "dist1", JsonArgs.NumOr(p, "distance", 2.0)));
                            var d2 = Math.Max(0.0, JsonArgs.NumOr(p, "dist2", d1));
                            var c1 = inter + u1 * d1;
                            var c2 = inter + u2 * d2;
                            SetLineEnd(l1, p1Far, c1);
                            SetLineEnd(l2, p2Far, c2);
                            var bevel = new Line(c1, c2) { Layer = l1.Layer };
                            DraftingWrite.AppendEntity(owner, tr, bevel);
                            created.Add(bevel.Handle.ToString());
                        }
                    }
                    else if (action == "explode")
                    {
                        var handles = JsonArgs.StrList(p, "handles");
                        var keepSource = JsonArgs.Bool(p, "keep_source", false);
                        foreach (var h in handles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, h);
                            if (oid.IsNull) continue;
                            var ent = tr.GetObject(oid, OpenMode.ForWrite) as Entity;
                            if (ent == null) continue;
                            var owner = (BlockTableRecord)tr.GetObject(ent.OwnerId, OpenMode.ForWrite);
                            var pieces = new DBObjectCollection();
                            ent.Explode(pieces);
                            foreach (DBObject obj in pieces)
                            {
                                var piece = obj as Entity;
                                if (piece != null)
                                {
                                    DraftingWrite.AppendEntity(owner, tr, piece);
                                    created.Add(piece.Handle.ToString());
                                }
                            }
                            if (!keepSource)
                            {
                                ent.Erase();
                                erased.Add(h);
                            }
                        }
                    }
                    else if (action == "join_polylines")
                    {
                        var handles = JsonArgs.StrList(p, "handles");
                        var tol = Math.Max(1e-6, JsonArgs.NumOr(p, "tolerance", 1e-3));
                        var lines = new List<Line>();
                        BlockTableRecord owner = null;
                        string targetLayer = "0";
                        foreach (var h in handles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, h);
                            if (oid.IsNull) continue;
                            var l = tr.GetObject(oid, OpenMode.ForWrite) as Line;
                            if (l != null)
                            {
                                if (owner == null) owner = (BlockTableRecord)tr.GetObject(l.OwnerId, OpenMode.ForWrite);
                                targetLayer = l.Layer;
                                lines.Add(l);
                            }
                        }
                        if (lines.Count < 2) throw new ArgumentException("join_polylines requires at least 2 contiguous Line handles.");
                        var used = new bool[lines.Count];
                        for (var startIdx = 0; startIdx < lines.Count; startIdx++)
                        {
                            if (used[startIdx]) continue;
                            used[startIdx] = true;
                            var pts = new List<Point2d>
                            {
                                new Point2d(lines[startIdx].StartPoint.X, lines[startIdx].StartPoint.Y),
                                new Point2d(lines[startIdx].EndPoint.X, lines[startIdx].EndPoint.Y),
                            };
                            var progressed = true;
                            while (progressed)
                            {
                                progressed = false;
                                for (var j = 0; j < lines.Count; j++)
                                {
                                    if (used[j]) continue;
                                    var s = new Point2d(lines[j].StartPoint.X, lines[j].StartPoint.Y);
                                    var e = new Point2d(lines[j].EndPoint.X, lines[j].EndPoint.Y);
                                    var tail = pts[pts.Count - 1];
                                    var head = pts[0];
                                    if (tail.GetDistanceTo(s) <= tol) { pts.Add(e); used[j] = true; progressed = true; }
                                    else if (tail.GetDistanceTo(e) <= tol) { pts.Add(s); used[j] = true; progressed = true; }
                                    else if (head.GetDistanceTo(e) <= tol) { pts.Insert(0, s); used[j] = true; progressed = true; }
                                    else if (head.GetDistanceTo(s) <= tol) { pts.Insert(0, e); used[j] = true; progressed = true; }
                                }
                            }
                            var closed = pts.Count >= 4 && pts[0].GetDistanceTo(pts[pts.Count - 1]) <= tol;
                            if (closed) pts.RemoveAt(pts.Count - 1);
                            var pl = new Polyline(pts.Count);
                            for (var k = 0; k < pts.Count; k++) pl.AddVertexAt(k, pts[k], 0, 0, 0);
                            pl.Closed = closed;
                            pl.Layer = targetLayer;
                            DraftingWrite.AppendEntity(owner, tr, pl);
                            created.Add(pl.Handle.ToString());
                        }
                        foreach (var l in lines) { erased.Add(l.Handle.ToString()); l.Erase(); }
                    }
                    else
                    {
                        throw new ArgumentException("Unsupported geometry_ops action: " + action);
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "action", action }, { "created", created }, { "erased", erased } };
        }

        private static bool IntersectLines2d(Line l1, Line l2, out Point3d intersection)
        {
            var x1 = l1.StartPoint.X; var y1 = l1.StartPoint.Y;
            var x2 = l1.EndPoint.X; var y2 = l1.EndPoint.Y;
            var x3 = l2.StartPoint.X; var y3 = l2.StartPoint.Y;
            var x4 = l2.EndPoint.X; var y4 = l2.EndPoint.Y;
            var denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4);
            if (Math.Abs(denom) < 1e-9)
            {
                intersection = Point3d.Origin;
                return false;
            }
            var det1 = x1 * y2 - y1 * x2;
            var det2 = x3 * y4 - y3 * x4;
            var ix = (det1 * (x3 - x4) - (x1 - x2) * det2) / denom;
            var iy = (det1 * (y3 - y4) - (y1 - y2) * det2) / denom;
            intersection = new Point3d(ix, iy, 0);
            return true;
        }

        private static void SetLineEnd(Line line, Point3d keepFar, Point3d newEnd)
        {
            if (line.StartPoint.DistanceTo(keepFar) < line.EndPoint.DistanceTo(keepFar))
                line.EndPoint = newEnd;
            else
                line.StartPoint = newEnd;
        }

        internal static object EraseEntities(Dictionary<string, object> p)
        {
            var handles = JsonArgs.StrList(p, "handles");
            var layer = JsonArgs.OptStr(p, "layer", null);
            var types = new HashSet<string>(JsonArgs.StrList(p, "types"), StringComparer.OrdinalIgnoreCase);
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var dryRun = JsonArgs.Bool(p, "dry_run", true);
            var confirm = JsonArgs.Bool(p, "confirm", false);

            if (handles.Count == 0 && string.IsNullOrEmpty(layer) && types.Count == 0)
                throw new ArgumentException("erase_entities requires handles[], layer, or types[].");

            var doc = DrawingCore.GetActiveDoc();
            var targets = new List<string>();
            var apply = !dryRun && confirm;

            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    if (handles.Count > 0)
                    {
                        foreach (var h in handles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, h);
                            if (oid.IsNull) continue;
                            var ent = tr.GetObject(oid, apply ? OpenMode.ForWrite : OpenMode.ForRead) as Entity;
                            if (ent == null) continue;
                            targets.Add(ent.Handle.ToString());
                            if (apply) ent.Erase();
                        }
                    }
                    else
                    {
                        var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                        foreach (ObjectId oid in space)
                        {
                            var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                            if (ent == null) continue;
                            if (!string.IsNullOrEmpty(layer) && !string.Equals(ent.Layer, layer, StringComparison.OrdinalIgnoreCase)) continue;
                            if (types.Count > 0 && !types.Contains(ent.GetType().Name)) continue;
                            targets.Add(ent.Handle.ToString());
                            if (apply)
                            {
                                ent.UpgradeOpen();
                                ent.Erase();
                            }
                        }
                    }
                    if (apply) tr.Commit();
                }
            }

            return new Dictionary<string, object>
            {
                { "dry_run", !apply },
                { "erased_count", apply ? targets.Count : 0 },
                { "candidate_count", targets.Count },
                { "sample_handles", targets.GetRange(0, Math.Min(50, targets.Count)) },
            };
        }
    }
}
