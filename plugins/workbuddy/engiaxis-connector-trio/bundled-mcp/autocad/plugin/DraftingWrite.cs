using System;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;

namespace CadAgentHub.AutoCAD
{
    internal static class DraftingWrite
    {
        internal static ObjectId AppendEntity(BlockTableRecord space, Transaction tr, Entity ent)
        {
            var id = space.AppendEntity(ent);
            tr.AddNewlyCreatedDBObject(ent, true);
            return id;
        }

        internal static Entity BuildEntityFromSpec(Dictionary<string, object> spec, Database db, Transaction tr, string defaultLayer = null)
        {
            var kind = JsonArgs.Str(spec, "type").ToLowerInvariant();
            Entity ent;

            switch (kind)
            {
                case "line":
                {
                    var s = JsonArgs.Pt3(spec, "start");
                    var e = JsonArgs.Pt3(spec, "end");
                    ent = new Line(s, e);
                    break;
                }
                case "circle":
                {
                    var c = JsonArgs.Pt3(spec, "center");
                    var r = JsonArgs.OptNum(spec, "radius");
                    var d = JsonArgs.OptNum(spec, "diameter");
                    var rad = r.HasValue ? r.Value : (d.HasValue ? d.Value * 0.5 : 0.0);
                    if (rad <= 0) throw new ArgumentException("circle requires positive radius or diameter.");
                    ent = new Circle(c, Vector3d.ZAxis, rad);
                    break;
                }
                case "arc":
                {
                    if (JsonArgs.Has(spec, "p1") && JsonArgs.Has(spec, "p2") && JsonArgs.Has(spec, "p3"))
                    {
                        var p1 = JsonArgs.Pt2(spec, "p1");
                        var p2 = JsonArgs.Pt2(spec, "p2");
                        var p3 = JsonArgs.Pt2(spec, "p3");
                        var circ = new CircularArc2d(p1, p2, p3);
                        var center = new Point3d(circ.Center.X, circ.Center.Y, 0);
                        var a1 = Math.Atan2(p1.Y - circ.Center.Y, p1.X - circ.Center.X);
                        var a3 = Math.Atan2(p3.Y - circ.Center.Y, p3.X - circ.Center.X);
                        ent = new Arc(center, circ.Radius, a1, a3);
                    }
                    else
                    {
                        var c = JsonArgs.Pt3(spec, "center");
                        var r = JsonArgs.Num(spec, "radius");
                        if (r <= 0) throw new ArgumentException("arc requires positive radius.");
                        var sa = JsonArgs.DegToRad(JsonArgs.Num(spec, "start_angle_deg"));
                        var ea = JsonArgs.DegToRad(JsonArgs.Num(spec, "end_angle_deg"));
                        ent = new Arc(c, r, sa, ea);
                    }
                    break;
                }
                case "ellipse":
                {
                    var c = JsonArgs.Pt3(spec, "center");
                    var majorPt = JsonArgs.Pt3(spec, "major_axis");
                    var majorVec = new Vector3d(majorPt.X, majorPt.Y, majorPt.Z);
                    if (majorVec.Length < 1e-8) throw new ArgumentException("ellipse major_axis must be non-zero.");
                    var ratio = JsonArgs.Num(spec, "radius_ratio");
                    if (ratio <= 0 || ratio > 1.0) throw new ArgumentException("ellipse radius_ratio must be in (0, 1].");
                    var sa = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "start_angle_deg", 0.0));
                    var ea = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "end_angle_deg", 360.0));
                    ent = new Ellipse(c, Vector3d.ZAxis, majorVec, ratio, sa, ea);
                    break;
                }
                case "polyline":
                case "lwpolyline":
                {
                    var pts = JsonArgs.Pt2List(spec, "points");
                    if (pts.Count < 2) throw new ArgumentException("polyline requires at least 2 points.");
                    var bulges = JsonArgs.DoubleList(spec, "bulges");
                    var width = JsonArgs.NumOr(spec, "width", 0.0);
                    var closed = JsonArgs.Bool(spec, "closed", false);
                    var pl = new Polyline(pts.Count);
                    for (var i = 0; i < pts.Count; i++)
                    {
                        var bulge = i < bulges.Count ? bulges[i] : 0.0;
                        pl.AddVertexAt(i, pts[i], bulge, width, width);
                    }
                    pl.Closed = closed;
                    ent = pl;
                    break;
                }
                case "rectangle":
                {
                    Point2d origin;
                    double w;
                    double h;
                    if (JsonArgs.Has(spec, "corner1") && JsonArgs.Has(spec, "corner2"))
                    {
                        var c1 = JsonArgs.Pt2(spec, "corner1");
                        var c2 = JsonArgs.Pt2(spec, "corner2");
                        origin = new Point2d(Math.Min(c1.X, c2.X), Math.Min(c1.Y, c2.Y));
                        w = Math.Abs(c2.X - c1.X);
                        h = Math.Abs(c2.Y - c1.Y);
                    }
                    else
                    {
                        origin = JsonArgs.Pt2(spec, "origin");
                        w = JsonArgs.Num(spec, "width");
                        h = JsonArgs.Num(spec, "height");
                    }
                    if (w <= 0 || h <= 0) throw new ArgumentException("rectangle requires positive width and height.");
                    var rot = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "rotation_deg", 0.0));
                    var filletR = JsonArgs.NumOr(spec, "fillet_radius", 0.0);
                    var pl = BuildRectanglePolyline(origin, w, h, rot, filletR);
                    ent = pl;
                    break;
                }
                case "polygon":
                {
                    var c = JsonArgs.Pt2(spec, "center");
                    var sides = JsonArgs.Int(spec, "sides");
                    if (sides < 3 || sides > 100) throw new ArgumentException("polygon sides must be between 3 and 100.");
                    var r = JsonArgs.Num(spec, "radius");
                    if (r <= 0) throw new ArgumentException("polygon radius must be positive.");
                    var inscribed = JsonArgs.Bool(spec, "inscribed", true);
                    var rot = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "rotation_deg", 0.0));
                    var vertexR = inscribed ? r : r / Math.Cos(Math.PI / sides);
                    var pl = new Polyline(sides);
                    for (var i = 0; i < sides; i++)
                    {
                        var ang = rot + (2.0 * Math.PI * i) / sides;
                        pl.AddVertexAt(i, new Point2d(c.X + vertexR * Math.Cos(ang), c.Y + vertexR * Math.Sin(ang)), 0, 0, 0);
                    }
                    pl.Closed = true;
                    ent = pl;
                    break;
                }
                case "spline":
                {
                    var pts = JsonArgs.Pt3List(spec, "fit_points");
                    if (pts.Count < 2) pts = JsonArgs.Pt3List(spec, "points");
                    if (pts.Count < 2) throw new ArgumentException("spline requires at least 2 fit_points.");
                    var closed = JsonArgs.Bool(spec, "closed", false);
                    var p3c = new Point3dCollection();
                    foreach (var pt in pts) p3c.Add(pt);
                    if (closed && pts[0].DistanceTo(pts[pts.Count - 1]) > 1e-6)
                        p3c.Add(pts[0]);
                    var order = Math.Max(2, Math.Min(11, JsonArgs.IntOr(spec, "degree", 3) + 1));
                    ent = new Spline(p3c, order, 0.0);
                    break;
                }
                case "point":
                {
                    ent = new DBPoint(JsonArgs.Pt3(spec, "position"));
                    break;
                }
                case "xline":
                {
                    var bp = JsonArgs.Pt3(spec, "base_point");
                    var dir = JsonArgs.Pt3(spec, "direction");
                    var vec = new Vector3d(dir.X, dir.Y, dir.Z);
                    if (vec.Length < 1e-8) throw new ArgumentException("xline direction must be non-zero.");
                    ent = new Xline { BasePoint = bp, UnitDir = vec.GetNormal() };
                    break;
                }
                case "ray":
                {
                    var bp = JsonArgs.Pt3(spec, "base_point");
                    var dir = JsonArgs.Pt3(spec, "direction");
                    var vec = new Vector3d(dir.X, dir.Y, dir.Z);
                    if (vec.Length < 1e-8) throw new ArgumentException("ray direction must be non-zero.");
                    ent = new Ray { BasePoint = bp, UnitDir = vec.GetNormal() };
                    break;
                }
                case "dimension":
                {
                    var p1 = JsonArgs.Pt3(spec, "start");
                    var p2 = JsonArgs.Pt3(spec, "end");
                    var dp = JsonArgs.OptPt3(spec, "dim_line_point") ?? new Point3d((p1.X + p2.X) * 0.5, (p1.Y + p2.Y) * 0.5 + 10.0, 0);
                    var ad = new AlignedDimension(p1, p2, dp, JsonArgs.OptStr(spec, "text", string.Empty), db.Dimstyle);
                    ent = ad;
                    break;
                }
                default:
                    throw new ArgumentException("Unsupported entity type: " + kind);
            }

            DrawingCore.ApplyCommonProps(ent, db, tr, spec, defaultLayer);
            return ent;
        }

        private static Polyline BuildRectanglePolyline(Point2d origin, double w, double h, double rotRad, double filletR)
        {
            var maxF = Math.Min(w, h) * 0.49;
            var r = Math.Max(0.0, Math.Min(filletR, maxF));
            var pl = new Polyline();
            if (r > 1e-6)
            {
                var bulge = Math.Tan(Math.PI * 0.25); // 90 deg CCW arc
                var local = new[]
                {
                    new Tuple<double, double, double>(r, 0, 0),
                    new Tuple<double, double, double>(w - r, 0, bulge),
                    new Tuple<double, double, double>(w, r, 0),
                    new Tuple<double, double, double>(w, h - r, bulge),
                    new Tuple<double, double, double>(w - r, h, 0),
                    new Tuple<double, double, double>(r, h, bulge),
                    new Tuple<double, double, double>(0, h - r, 0),
                    new Tuple<double, double, double>(0, r, bulge),
                };
                for (var i = 0; i < local.Length; i++)
                {
                    var p = RotateLocal(origin, local[i].Item1, local[i].Item2, rotRad);
                    pl.AddVertexAt(i, p, local[i].Item3, 0, 0);
                }
            }
            else
            {
                var corners = new[]
                {
                    new[] { 0.0, 0.0 },
                    new[] { w, 0.0 },
                    new[] { w, h },
                    new[] { 0.0, h },
                };
                for (var i = 0; i < corners.Length; i++)
                {
                    var p = RotateLocal(origin, corners[i][0], corners[i][1], rotRad);
                    pl.AddVertexAt(i, p, 0, 0, 0);
                }
            }
            pl.Closed = true;
            return pl;
        }

        internal static Point2d RotateLocal(Point2d origin, double lx, double ly, double rad)
        {
            var cos = Math.Cos(rad);
            var sin = Math.Sin(rad);
            return new Point2d(origin.X + lx * cos - ly * sin, origin.Y + lx * sin + ly * cos);
        }

        internal static object Draw(Dictionary<string, object> p)
        {
            var items = JsonArgs.List(p, "entities");
            if (items.Count == 0) throw new ArgumentException("draw requires non-empty entities[].");
            if (items.Count > 500) throw new ArgumentException("draw accepts at most 500 entities per call.");
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var defaultLayer = JsonArgs.OptStr(p, "default_layer", null);

            var created = new List<object>();
            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);
                    for (var i = 0; i < items.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(items[i], "entities[" + i + "]");
                        var ent = BuildEntityFromSpec(spec, db, tr, defaultLayer);
                        AppendEntity(space, tr, ent);
                        created.Add(new Dictionary<string, object>
                        {
                            { "index", i },
                            { "handle", ent.Handle.ToString() },
                            { "type", ent.GetType().Name },
                            { "layer", ent.Layer },
                        });
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "count", created.Count }, { "created", created } };
        }

        internal static object DrawHatch(Dictionary<string, object> p)
        {
            var pattern = JsonArgs.OptStr(p, "pattern", "ANSI31");
            var scale = JsonArgs.NumOr(p, "scale", 1.0);
            var angleDeg = JsonArgs.NumOr(p, "angle_deg", 0.0);
            var associative = JsonArgs.Bool(p, "associative", false);
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var boundaryHandles = JsonArgs.StrList(p, "boundary_handles");
            var islandHandles = JsonArgs.StrList(p, "island_handles");
            var boundaryLoops = JsonArgs.List(p, "boundary_loops");

            if (boundaryHandles.Count == 0 && boundaryLoops.Count == 0)
                throw new ArgumentException("draw_hatch requires boundary_handles[] or boundary_loops[].");

            var doc = DrawingCore.GetActiveDoc();
            var isSolid = string.Equals(pattern, "SOLID", StringComparison.OrdinalIgnoreCase);

            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);
                    var hatch = new Hatch();
                    hatch.SetDatabaseDefaults();
                    DrawingCore.ApplyCommonProps(hatch, db, tr, p);
                    AppendEntity(space, tr, hatch);

                    hatch.HatchStyle = HatchStyle.Normal;
                    var pType = isSolid ? HatchPatternType.PreDefined : HatchPatternType.PreDefined;
                    hatch.SetHatchPattern(pType, isSolid ? "SOLID" : pattern);
                    if (!isSolid)
                    {
                        if (scale > 0) hatch.PatternScale = scale;
                        hatch.PatternAngle = JsonArgs.DegToRad(angleDeg);
                    }
                    hatch.Associative = associative && boundaryHandles.Count > 0;

                    var tempIds = new List<ObjectId>();
                    if (boundaryHandles.Count > 0)
                    {
                        var outerIds = new ObjectIdCollection();
                        foreach (var h in boundaryHandles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, h);
                            if (oid.IsNull) throw new ArgumentException("Boundary entity handle not found: " + h);
                            outerIds.Add(oid);
                        }
                        hatch.AppendLoop(HatchLoopTypes.Outermost, outerIds);
                        foreach (var ih in islandHandles)
                        {
                            var oid = DrawingCore.TryGetObjectId(db, ih);
                            if (!oid.IsNull)
                            {
                                var innerIds = new ObjectIdCollection();
                                innerIds.Add(oid);
                                hatch.AppendLoop(HatchLoopTypes.Default, innerIds);
                            }
                        }
                    }
                    else
                    {
                        for (var i = 0; i < boundaryLoops.Count; i++)
                        {
                            var loopPtsRaw = JsonArgs.AsList(boundaryLoops[i], "boundary_loops[" + i + "]");
                            if (loopPtsRaw.Count < 3)
                                throw new ArgumentException("Hatch boundary loop requires at least 3 points.");
                            var p2c = new Point2dCollection();
                            var bulges = new DoubleCollection();
                            for (var j = 0; j < loopPtsRaw.Count; j++)
                            {
                                p2c.Add(JsonArgs.ToPt2(loopPtsRaw[j], "loop[" + j + "]"));
                                bulges.Add(0.0);
                            }
                            p2c.Add(p2c[0]);
                            bulges.Add(0.0);
                            var loopType = i == 0 ? HatchLoopTypes.Outermost : HatchLoopTypes.Default;
                            hatch.AppendLoop(loopType | HatchLoopTypes.Polyline, p2c, bulges);
                        }
                    }

                    hatch.EvaluateHatch(true);
                    double area = 0.0;
                    try { area = Math.Round(hatch.Area, 4); } catch { }
                    tr.Commit();

                    return new Dictionary<string, object>
                    {
                        { "handle", hatch.Handle.ToString() },
                        { "pattern", hatch.PatternName },
                        { "layer", hatch.Layer },
                        { "area", area },
                        { "associative", hatch.Associative },
                        { "temp_count", tempIds.Count },
                    };
                }
            }
        }

        internal static object DrawCenterlines(Dictionary<string, object> p)
        {
            var layer = JsonArgs.OptStr(p, "layer", "2_CENTER");
            var extension = JsonArgs.NumOr(p, "extension", 3.0);
            var ltScale = JsonArgs.NumOr(p, "linetype_scale", 1.0);
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var circleHandles = JsonArgs.StrList(p, "circle_handles");
            var linesSpec = JsonArgs.List(p, "axes");
            var handles = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLinetype(db, tr, "CENTER");
                    DrawingCore.EnsureLayer(db, tr, layer, 1, "CENTER", 0.18);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);

                    foreach (var ch in circleHandles)
                    {
                        var oid = DrawingCore.TryGetObjectId(db, ch);
                        if (oid.IsNull) continue;
                        var circ = tr.GetObject(oid, OpenMode.ForRead) as Circle;
                        if (circ == null) continue;
                        var r = circ.Radius + extension;
                        var c = circ.Center;
                        var hLine = new Line(new Point3d(c.X - r, c.Y, c.Z), new Point3d(c.X + r, c.Y, c.Z));
                        var vLine = new Line(new Point3d(c.X, c.Y - r, c.Z), new Point3d(c.X, c.Y + r, c.Z));
                        foreach (var l in new[] { hLine, vLine })
                        {
                            l.Layer = layer;
                            l.Linetype = "CENTER";
                            l.LinetypeScale = ltScale;
                            AppendEntity(space, tr, l);
                            handles.Add(l.Handle.ToString());
                        }
                    }

                    for (var i = 0; i < linesSpec.Count; i++)
                    {
                        var ax = JsonArgs.AsDict(linesSpec[i], "axes[" + i + "]");
                        var s = JsonArgs.Pt3(ax, "start");
                        var e = JsonArgs.Pt3(ax, "end");
                        var dir = (e - s);
                        if (dir.Length < 1e-8) continue;
                        var u = dir.GetNormal();
                        var ext = JsonArgs.NumOr(ax, "extension", extension);
                        var l = new Line(s - u * ext, e + u * ext)
                        {
                            Layer = layer,
                            Linetype = "CENTER",
                            LinetypeScale = ltScale,
                        };
                        AppendEntity(space, tr, l);
                        handles.Add(l.Handle.ToString());
                    }

                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "layer", layer }, { "count", handles.Count }, { "handles", handles } };
        }

        internal static object DrawWallsAndOpenings(Dictionary<string, object> p)
        {
            var segments = JsonArgs.List(p, "segments");
            if (segments.Count == 0) throw new ArgumentException("draw_walls_and_openings requires segments[].");
            var wallLayer = JsonArgs.OptStr(p, "wall_layer", "A-WALL");
            var pattLayer = JsonArgs.OptStr(p, "hatch_layer", "A-WALL-PATT");
            var doorLayer = JsonArgs.OptStr(p, "door_layer", "A-DOOR");
            var windLayer = JsonArgs.OptStr(p, "window_layer", "A-WIND");
            var defaultThickness = JsonArgs.NumOr(p, "default_thickness", 200.0);
            var addHatch = JsonArgs.Bool(p, "hatch_walls", true);
            var hatchPattern = JsonArgs.OptStr(p, "hatch_pattern", "SOLID");
            var hatchScale = JsonArgs.NumOr(p, "hatch_scale", 10.0);

            var wallHandles = new List<string>();
            var doorHandles = new List<string>();
            var windowHandles = new List<string>();
            var hatchHandles = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, wallLayer, 7, "Continuous", 0.50);
                    DrawingCore.EnsureLayer(db, tr, pattLayer, 8, "Continuous", 0.13);
                    DrawingCore.EnsureLayer(db, tr, doorLayer, 2, "Continuous", 0.25);
                    DrawingCore.EnsureLayer(db, tr, windLayer, 4, "Continuous", 0.25);
                    var space = DrawingCore.ResolveSpace(db, tr, "model", OpenMode.ForWrite);

                    for (var i = 0; i < segments.Count; i++)
                    {
                        var seg = JsonArgs.AsDict(segments[i], "segments[" + i + "]");
                        var p1 = JsonArgs.Pt2(seg, "start");
                        var p2 = JsonArgs.Pt2(seg, "end");
                        var t = JsonArgs.NumOr(seg, "thickness", defaultThickness);
                        var align = JsonArgs.OptStr(seg, "alignment", "center").ToLowerInvariant();
                        var dx = p2.X - p1.X;
                        var dy = p2.Y - p1.Y;
                        var len = Math.Sqrt(dx * dx + dy * dy);
                        if (len < 1e-4) continue;
                        var ux = dx / len;
                        var uy = dy / len;
                        var nx = -uy;
                        var ny = ux;
                        double leftOff = t * 0.5;
                        double rightOff = -t * 0.5;
                        if (align == "left") { leftOff = t; rightOff = 0; }
                        else if (align == "right") { leftOff = 0; rightOff = -t; }

                        var openingsRaw = JsonArgs.List(seg, "openings");
                        var openings = new List<Dictionary<string, object>>();
                        foreach (var o in openingsRaw) openings.Add(JsonArgs.AsDict(o, "openings[]"));
                        openings.Sort((a, b) => JsonArgs.Num(a, "offset").CompareTo(JsonArgs.Num(b, "offset")));

                        var cursor = 0.0;
                        foreach (var op in openings)
                        {
                            var off = Math.Max(cursor, JsonArgs.Num(op, "offset"));
                            var ow = Math.Max(1.0, JsonArgs.Num(op, "width"));
                            var endOff = Math.Min(len, off + ow);
                            if (off - cursor > 1e-3)
                            {
                                AddWallPiece(space, tr, p1, ux, uy, nx, ny, cursor, off, leftOff, rightOff, wallLayer, pattLayer, addHatch, hatchPattern, hatchScale, wallHandles, hatchHandles);
                            }
                            var kind = JsonArgs.OptStr(op, "kind", "door").ToLowerInvariant();
                            if (kind == "door")
                            {
                                var swingLeft = string.Equals(JsonArgs.OptStr(op, "swing_side", "left"), "left", StringComparison.OrdinalIgnoreCase);
                                var swingOut = string.Equals(JsonArgs.OptStr(op, "swing_dir", "in"), "out", StringComparison.OrdinalIgnoreCase);
                                var hingeDist = swingLeft ? off : endOff;
                                var hingeBase = new Point2d(p1.X + ux * hingeDist, p1.Y + uy * hingeDist);
                                var wallFace = swingOut ? rightOff : leftOff;
                                var hingePt = new Point3d(hingeBase.X + nx * wallFace, hingeBase.Y + ny * wallFace, 0);
                                var dirSign = swingLeft ? 1.0 : -1.0;
                                var normalSign = swingOut ? -1.0 : 1.0;
                                var leafEnd = new Point3d(hingePt.X + nx * normalSign * ow, hingePt.Y + ny * normalSign * ow, 0);
                                var leaf = new Line(hingePt, leafEnd) { Layer = doorLayer };
                                AppendEntity(space, tr, leaf);
                                doorHandles.Add(leaf.Handle.ToString());

                                var aLeaf = Math.Atan2(ny * normalSign, nx * normalSign);
                                var aJamb = Math.Atan2(uy * dirSign, ux * dirSign);
                                var sa = aJamb;
                                var ea = aLeaf;
                                var cross = (ux * dirSign) * (ny * normalSign) - (uy * dirSign) * (nx * normalSign);
                                if (cross < 0) { sa = aLeaf; ea = aJamb; }
                                var swingArc = new Arc(hingePt, ow, sa, ea) { Layer = doorLayer };
                                AppendEntity(space, tr, swingArc);
                                doorHandles.Add(swingArc.Handle.ToString());
                            }
                            else if (kind == "window")
                            {
                                var midOff = (leftOff + rightOff) * 0.5;
                                var w1 = new Point3d(p1.X + ux * off + nx * leftOff, p1.Y + uy * off + ny * leftOff, 0);
                                var w2 = new Point3d(p1.X + ux * endOff + nx * leftOff, p1.Y + uy * endOff + ny * leftOff, 0);
                                var w3 = new Point3d(p1.X + ux * off + nx * rightOff, p1.Y + uy * off + ny * rightOff, 0);
                                var w4 = new Point3d(p1.X + ux * endOff + nx * rightOff, p1.Y + uy * endOff + ny * rightOff, 0);
                                var wm1 = new Point3d(p1.X + ux * off + nx * midOff, p1.Y + uy * off + ny * midOff, 0);
                                var wm2 = new Point3d(p1.X + ux * endOff + nx * midOff, p1.Y + uy * endOff + ny * midOff, 0);
                                var wOffA = midOff + (leftOff - rightOff) * 0.15;
                                var wOffB = midOff - (leftOff - rightOff) * 0.15;
                                var pA1 = new Point3d(p1.X + ux * off + nx * wOffA, p1.Y + uy * off + ny * wOffA, 0);
                                var pA2 = new Point3d(p1.X + ux * endOff + nx * wOffA, p1.Y + uy * endOff + ny * wOffA, 0);
                                var pB1 = new Point3d(p1.X + ux * off + nx * wOffB, p1.Y + uy * off + ny * wOffB, 0);
                                var pB2 = new Point3d(p1.X + ux * endOff + nx * wOffB, p1.Y + uy * endOff + ny * wOffB, 0);
                                foreach (var ln in new[] { new Line(w1, w2), new Line(w3, w4), new Line(pA1, pA2), new Line(pB1, pB2), new Line(w1, w3), new Line(w2, w4) })
                                {
                                    ln.Layer = windLayer;
                                    AppendEntity(space, tr, ln);
                                    windowHandles.Add(ln.Handle.ToString());
                                }
                                var _unused = wm1.DistanceTo(wm2);
                            }
                            cursor = endOff;
                        }
                        if (len - cursor > 1e-3)
                        {
                            AddWallPiece(space, tr, p1, ux, uy, nx, ny, cursor, len, leftOff, rightOff, wallLayer, pattLayer, addHatch, hatchPattern, hatchScale, wallHandles, hatchHandles);
                        }
                    }

                    tr.Commit();
                }
            }
            return new Dictionary<string, object>
            {
                { "walls", wallHandles },
                { "doors", doorHandles },
                { "windows", windowHandles },
                { "hatches", hatchHandles },
            };
        }

        private static void AddWallPiece(
            BlockTableRecord space, Transaction tr, Point2d p1,
            double ux, double uy, double nx, double ny,
            double s0, double s1, double leftOff, double rightOff,
            string wallLayer, string pattLayer, bool addHatch, string hatchPattern, double hatchScale,
            List<string> wallHandles, List<string> hatchHandles)
        {
            var a = new Point2d(p1.X + ux * s0 + nx * leftOff, p1.Y + uy * s0 + ny * leftOff);
            var b = new Point2d(p1.X + ux * s1 + nx * leftOff, p1.Y + uy * s1 + ny * leftOff);
            var c = new Point2d(p1.X + ux * s1 + nx * rightOff, p1.Y + uy * s1 + ny * rightOff);
            var d = new Point2d(p1.X + ux * s0 + nx * rightOff, p1.Y + uy * s0 + ny * rightOff);
            var pl = new Polyline(4);
            pl.AddVertexAt(0, a, 0, 0, 0);
            pl.AddVertexAt(1, b, 0, 0, 0);
            pl.AddVertexAt(2, c, 0, 0, 0);
            pl.AddVertexAt(3, d, 0, 0, 0);
            pl.Closed = true;
            pl.Layer = wallLayer;
            var id = AppendEntity(space, tr, pl);
            wallHandles.Add(pl.Handle.ToString());

            if (addHatch)
            {
                var h = new Hatch();
                h.SetDatabaseDefaults();
                h.Layer = pattLayer;
                AppendEntity(space, tr, h);
                var solid = string.Equals(hatchPattern, "SOLID", StringComparison.OrdinalIgnoreCase);
                h.SetHatchPattern(HatchPatternType.PreDefined, solid ? "SOLID" : hatchPattern);
                if (!solid && hatchScale > 0) h.PatternScale = hatchScale;
                var ids = new ObjectIdCollection();
                ids.Add(id);
                h.AppendLoop(HatchLoopTypes.Outermost, ids);
                h.EvaluateHatch(true);
                hatchHandles.Add(h.Handle.ToString());
            }
        }

        internal static object DrawMechanicalFeatures(Dictionary<string, object> p)
        {
            var feature = JsonArgs.Str(p, "feature").ToLowerInvariant();
            var outlineLayer = JsonArgs.OptStr(p, "layer", "0_OUTLINE");
            var centerLayer = JsonArgs.OptStr(p, "center_layer", "2_CENTER");
            var hiddenLayer = JsonArgs.OptStr(p, "hidden_layer", "1_HIDDEN");
            var sectionLayer = JsonArgs.OptStr(p, "section_layer", "7_SECTION");
            var created = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, outlineLayer, 7, "Continuous", 0.50);
                    DrawingCore.EnsureLayer(db, tr, centerLayer, 1, "CENTER", 0.18);
                    var space = DrawingCore.ResolveSpace(db, tr, "model", OpenMode.ForWrite);

                    if (feature == "bolt_circle")
                    {
                        var center = JsonArgs.Pt2(p, "center");
                        var pcd = JsonArgs.Num(p, "pcd");
                        var holeD = JsonArgs.Num(p, "hole_diameter");
                        var count = Math.Max(1, JsonArgs.Int(p, "count"));
                        var startDeg = JsonArgs.NumOr(p, "start_angle_deg", 0.0);
                        var pitchR = pcd * 0.5;
                        var holeR = holeD * 0.5;

                        var pcdCirc = new Circle(new Point3d(center.X, center.Y, 0), Vector3d.ZAxis, pitchR)
                        {
                            Layer = centerLayer,
                            Linetype = "CENTER",
                        };
                        AppendEntity(space, tr, pcdCirc);
                        created.Add(pcdCirc.Handle.ToString());

                        for (var i = 0; i < count; i++)
                        {
                            var ang = JsonArgs.DegToRad(startDeg + 360.0 * i / count);
                            var hx = center.X + pitchR * Math.Cos(ang);
                            var hy = center.Y + pitchR * Math.Sin(ang);
                            var hole = new Circle(new Point3d(hx, hy, 0), Vector3d.ZAxis, holeR) { Layer = outlineLayer };
                            AppendEntity(space, tr, hole);
                            created.Add(hole.Handle.ToString());

                            var ext = Math.Max(2.0, holeR * 0.6);
                            var lx = new Line(new Point3d(hx - holeR - ext, hy, 0), new Point3d(hx + holeR + ext, hy, 0)) { Layer = centerLayer, Linetype = "CENTER" };
                            var ly = new Line(new Point3d(hx, hy - holeR - ext, 0), new Point3d(hx, hy + holeR + ext, 0)) { Layer = centerLayer, Linetype = "CENTER" };
                            AppendEntity(space, tr, lx);
                            AppendEntity(space, tr, ly);
                            created.Add(lx.Handle.ToString());
                            created.Add(ly.Handle.ToString());
                        }
                    }
                    else if (feature == "slotted_hole")
                    {
                        var center = JsonArgs.Pt2(p, "center");
                        var length = JsonArgs.Num(p, "length");
                        var width = JsonArgs.Num(p, "width");
                        var ang = JsonArgs.DegToRad(JsonArgs.NumOr(p, "angle_deg", 0.0));
                        if (length < width || width <= 0)
                            throw new ArgumentException("slotted_hole requires length >= width > 0.");
                        var halfStraight = (length - width) * 0.5;
                        var r = width * 0.5;
                        var pl = new Polyline(4);
                        pl.AddVertexAt(0, RotateLocal(center, -halfStraight, -r, ang), 0, 0, 0);
                        pl.AddVertexAt(1, RotateLocal(center, halfStraight, -r, ang), 1.0, 0, 0);
                        pl.AddVertexAt(2, RotateLocal(center, halfStraight, r, ang), 0, 0, 0);
                        pl.AddVertexAt(3, RotateLocal(center, -halfStraight, r, ang), 1.0, 0, 0);
                        pl.Closed = true;
                        pl.Layer = outlineLayer;
                        AppendEntity(space, tr, pl);
                        created.Add(pl.Handle.ToString());

                        var cExt = r + 3.0;
                        var axis = new Line(
                            new Point3d(RotateLocal(center, -halfStraight - cExt, 0, ang).X, RotateLocal(center, -halfStraight - cExt, 0, ang).Y, 0),
                            new Point3d(RotateLocal(center, halfStraight + cExt, 0, ang).X, RotateLocal(center, halfStraight + cExt, 0, ang).Y, 0))
                        {
                            Layer = centerLayer,
                            Linetype = "CENTER",
                        };
                        AppendEntity(space, tr, axis);
                        created.Add(axis.Handle.ToString());
                    }
                    else if (feature == "keyway_bore")
                    {
                        var center = JsonArgs.Pt2(p, "center");
                        var boreD = JsonArgs.Num(p, "bore_diameter");
                        var kw = JsonArgs.Num(p, "key_width");
                        var kd = JsonArgs.Num(p, "key_depth");
                        var ang = JsonArgs.DegToRad(JsonArgs.NumOr(p, "angle_deg", 0.0));
                        var r = boreD * 0.5;
                        if (r <= 0 || kw <= 0 || kw >= boreD || kd <= 0)
                            throw new ArgumentException("Invalid keyway_bore dimensions.");
                        var halfW = kw * 0.5;
                        var yIntersect = Math.Sqrt(r * r - halfW * halfW);
                        var yTop = r + kd;
                        var alpha = Math.Atan2(yIntersect, halfW);
                        var sweep = 2.0 * Math.PI - (Math.PI - 2.0 * alpha);
                        var bulge = Math.Tan(sweep * 0.25);

                        var pl = new Polyline(4);
                        pl.AddVertexAt(0, RotateLocal(center, -halfW, yIntersect, ang), bulge, 0, 0);
                        pl.AddVertexAt(1, RotateLocal(center, halfW, yIntersect, ang), 0, 0, 0);
                        pl.AddVertexAt(2, RotateLocal(center, halfW, yTop, ang), 0, 0, 0);
                        pl.AddVertexAt(3, RotateLocal(center, -halfW, yTop, ang), 0, 0, 0);
                        pl.Closed = true;
                        pl.Layer = outlineLayer;
                        AppendEntity(space, tr, pl);
                        created.Add(pl.Handle.ToString());

                        var ext = r + kd + 4.0;
                        var ch = new Line(new Point3d(center.X - ext, center.Y, 0), new Point3d(center.X + ext, center.Y, 0)) { Layer = centerLayer, Linetype = "CENTER" };
                        var cv = new Line(new Point3d(center.X, center.Y - ext, 0), new Point3d(center.X, center.Y + ext, 0)) { Layer = centerLayer, Linetype = "CENTER" };
                        AppendEntity(space, tr, ch);
                        AppendEntity(space, tr, cv);
                        created.Add(ch.Handle.ToString());
                        created.Add(cv.Handle.ToString());
                    }
                    else if (feature == "gear_schematic")
                    {
                        var center = JsonArgs.Pt2(p, "center");
                        var mod = JsonArgs.Num(p, "module");
                        var teeth = Math.Max(6, JsonArgs.Int(p, "teeth"));
                        var boreD = JsonArgs.NumOr(p, "bore_diameter", 0.0);
                        var d = mod * teeth;
                        var da = d + 2.0 * mod;
                        var df = d - 2.5 * mod;
                        DrawingCore.EnsureLayer(db, tr, hiddenLayer, 4, "HIDDEN", 0.25);
                        var c3 = new Point3d(center.X, center.Y, 0);
                        var tip = new Circle(c3, Vector3d.ZAxis, da * 0.5) { Layer = outlineLayer };
                        var pitch = new Circle(c3, Vector3d.ZAxis, d * 0.5) { Layer = centerLayer, Linetype = "CENTER" };
                        var root = new Circle(c3, Vector3d.ZAxis, Math.Max(1.0, df * 0.5)) { Layer = hiddenLayer, Linetype = "HIDDEN" };
                        AppendEntity(space, tr, tip);
                        AppendEntity(space, tr, pitch);
                        AppendEntity(space, tr, root);
                        created.Add(tip.Handle.ToString());
                        created.Add(pitch.Handle.ToString());
                        created.Add(root.Handle.ToString());
                        if (boreD > 0)
                        {
                            var bore = new Circle(c3, Vector3d.ZAxis, boreD * 0.5) { Layer = outlineLayer };
                            AppendEntity(space, tr, bore);
                            created.Add(bore.Handle.ToString());
                        }
                    }
                    else if (feature == "section_cut_line")
                    {
                        var p1 = JsonArgs.Pt2(p, "start");
                        var p2 = JsonArgs.Pt2(p, "end");
                        var label = JsonArgs.OptStr(p, "label", "A");
                        var arrowLen = JsonArgs.NumOr(p, "arrow_length", 10.0);
                        var stubLen = JsonArgs.NumOr(p, "stub_length", 8.0);
                        var arrowSide = JsonArgs.OptStr(p, "arrow_side", "left").ToLowerInvariant();
                        DrawingCore.EnsureLayer(db, tr, sectionLayer, 6, "PHANTOM", 0.50);

                        var dx = p2.X - p1.X;
                        var dy = p2.Y - p1.Y;
                        var len = Math.Sqrt(dx * dx + dy * dy);
                        if (len < 1e-4) throw new ArgumentException("section_cut_line start/end must differ.");
                        var ux = dx / len;
                        var uy = dy / len;
                        var nx = arrowSide == "right" ? uy : -uy;
                        var ny = arrowSide == "right" ? -ux : ux;

                        var cut = new Line(new Point3d(p1.X, p1.Y, 0), new Point3d(p2.X, p2.Y, 0)) { Layer = sectionLayer, Linetype = "PHANTOM" };
                        var stub1 = new Polyline(2);
                        stub1.AddVertexAt(0, p1, 0, 1.0, 1.0);
                        stub1.AddVertexAt(1, new Point2d(p1.X + ux * stubLen, p1.Y + uy * stubLen), 0, 1.0, 1.0);
                        stub1.Layer = outlineLayer;
                        var stub2 = new Polyline(2);
                        stub2.AddVertexAt(0, p2, 0, 1.0, 1.0);
                        stub2.AddVertexAt(1, new Point2d(p2.X - ux * stubLen, p2.Y - uy * stubLen), 0, 1.0, 1.0);
                        stub2.Layer = outlineLayer;
                        var arr1 = new Line(new Point3d(p1.X, p1.Y, 0), new Point3d(p1.X + nx * arrowLen, p1.Y + ny * arrowLen, 0)) { Layer = outlineLayer };
                        var arr2 = new Line(new Point3d(p2.X, p2.Y, 0), new Point3d(p2.X + nx * arrowLen, p2.Y + ny * arrowLen, 0)) { Layer = outlineLayer };
                        var t1 = new DBText { TextString = label, Height = Math.Max(3.5, arrowLen * 0.5), Position = new Point3d(p1.X + nx * (arrowLen + 2.0), p1.Y + ny * (arrowLen + 2.0), 0), Layer = outlineLayer };
                        var t2 = new DBText { TextString = label, Height = Math.Max(3.5, arrowLen * 0.5), Position = new Point3d(p2.X + nx * (arrowLen + 2.0), p2.Y + ny * (arrowLen + 2.0), 0), Layer = outlineLayer };

                        foreach (var e in new Entity[] { cut, stub1, stub2, arr1, arr2, t1, t2 })
                        {
                            AppendEntity(space, tr, e);
                            created.Add(e.Handle.ToString());
                        }
                    }
                    else
                    {
                        throw new ArgumentException("Unsupported mechanical feature: " + feature);
                    }

                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "feature", feature }, { "count", created.Count }, { "handles", created } };
        }
    }
}
