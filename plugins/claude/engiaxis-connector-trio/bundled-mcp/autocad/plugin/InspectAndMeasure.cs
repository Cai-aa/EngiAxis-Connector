using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;

namespace CadAgentHub.AutoCAD
{
    internal static class InspectAndMeasure
    {
        internal static Dictionary<string, object> SerializeEntity(Entity ent, Transaction tr, bool includeBounds)
        {
            var data = new Dictionary<string, object>
            {
                { "handle", ent.Handle.ToString() },
                { "type", ent.GetType().Name },
                { "layer", ent.Layer },
                { "color", DrawingCore.ColorToString(ent.Color) },
                { "linetype", ent.Linetype },
                { "lineweight_mm", DrawingCore.LineWeightToMm(ent.LineWeight) },
            };
            if (!ent.Visible) data["visible"] = false;

            if (ent is Line line)
            {
                data["start"] = Pt(line.StartPoint);
                data["end"] = Pt(line.EndPoint);
                data["length"] = Math.Round(line.Length, 4);
                data["angle_deg"] = Math.Round(JsonArgs.RadToDeg(line.Angle), 4);
            }
            else if (ent is Circle circle)
            {
                data["center"] = Pt(circle.Center);
                data["radius"] = Math.Round(circle.Radius, 4);
                data["diameter"] = Math.Round(circle.Diameter, 4);
                data["area"] = Math.Round(circle.Area, 4);
            }
            else if (ent is Arc arc)
            {
                data["center"] = Pt(arc.Center);
                data["radius"] = Math.Round(arc.Radius, 4);
                data["start_angle_deg"] = Math.Round(JsonArgs.RadToDeg(arc.StartAngle), 4);
                data["end_angle_deg"] = Math.Round(JsonArgs.RadToDeg(arc.EndAngle), 4);
                data["length"] = Math.Round(arc.Length, 4);
            }
            else if (ent is Ellipse ellipse)
            {
                data["center"] = Pt(ellipse.Center);
                data["major_axis"] = new[] { Math.Round(ellipse.MajorAxis.X, 4), Math.Round(ellipse.MajorAxis.Y, 4), Math.Round(ellipse.MajorAxis.Z, 4) };
                data["major_radius"] = Math.Round(ellipse.MajorRadius, 4);
                data["minor_radius"] = Math.Round(ellipse.MinorRadius, 4);
                data["radius_ratio"] = Math.Round(ellipse.RadiusRatio, 4);
                data["start_angle_deg"] = Math.Round(JsonArgs.RadToDeg(ellipse.StartAngle), 4);
                data["end_angle_deg"] = Math.Round(JsonArgs.RadToDeg(ellipse.EndAngle), 4);
            }
            else if (ent is Polyline pl)
            {
                var pts = new List<double[]>();
                var bulges = new List<double>();
                var hasBulge = false;
                var n = pl.NumberOfVertices;
                var cap = Math.Min(n, 200);
                for (var i = 0; i < cap; i++)
                {
                    var p2 = pl.GetPoint2dAt(i);
                    pts.Add(new[] { Math.Round(p2.X, 4), Math.Round(p2.Y, 4) });
                    var b = pl.GetBulgeAt(i);
                    bulges.Add(Math.Round(b, 6));
                    if (Math.Abs(b) > 1e-8) hasBulge = true;
                }
                data["closed"] = pl.Closed;
                data["vertex_count"] = n;
                data["points"] = pts;
                if (hasBulge) data["bulges"] = bulges;
                data["length"] = Math.Round(pl.Length, 4);
                try { data["area"] = Math.Round(pl.Area, 4); } catch { }
            }
            else if (ent is Spline spline)
            {
                data["degree"] = spline.Degree;
                data["closed"] = spline.Closed;
                data["num_fit_points"] = spline.NumFitPoints;
                data["num_control_points"] = spline.NumControlPoints;
                try { data["length"] = Math.Round(spline.GetDistanceAtParameter(spline.EndParam), 4); } catch { }
            }
            else if (ent is DBPoint pt)
            {
                data["position"] = Pt(pt.Position);
            }
            else if (ent is Xline xl)
            {
                data["base_point"] = Pt(xl.BasePoint);
                data["direction"] = new[] { Math.Round(xl.UnitDir.X, 6), Math.Round(xl.UnitDir.Y, 6), Math.Round(xl.UnitDir.Z, 6) };
            }
            else if (ent is Ray ray)
            {
                data["base_point"] = Pt(ray.BasePoint);
                data["direction"] = new[] { Math.Round(ray.UnitDir.X, 6), Math.Round(ray.UnitDir.Y, 6), Math.Round(ray.UnitDir.Z, 6) };
            }
            else if (ent is DBText txt)
            {
                data["text"] = txt.TextString;
                data["position"] = Pt(txt.Position);
                data["height"] = Math.Round(txt.Height, 4);
                data["rotation_deg"] = Math.Round(JsonArgs.RadToDeg(txt.Rotation), 4);
                data["style"] = txt.TextStyleName;
            }
            else if (ent is MText mtxt)
            {
                data["text"] = mtxt.Text;
                data["contents"] = mtxt.Contents;
                data["position"] = Pt(mtxt.Location);
                data["height"] = Math.Round(mtxt.TextHeight, 4);
                data["width"] = Math.Round(mtxt.Width, 4);
                data["rotation_deg"] = Math.Round(JsonArgs.RadToDeg(mtxt.Rotation), 4);
                data["style"] = mtxt.TextStyleName;
            }
            else if (ent is Hatch hatch)
            {
                data["pattern"] = hatch.PatternName;
                data["pattern_scale"] = Math.Round(hatch.PatternScale, 4);
                data["pattern_angle_deg"] = Math.Round(JsonArgs.RadToDeg(hatch.PatternAngle), 4);
                data["associative"] = hatch.Associative;
                data["num_loops"] = hatch.NumberOfLoops;
                try { data["area"] = Math.Round(hatch.Area, 4); } catch { }
            }
            else if (ent is BlockReference br)
            {
                var btrName = br.Name;
                try
                {
                    var btr = (BlockTableRecord)tr.GetObject(br.DynamicBlockTableRecord, OpenMode.ForRead);
                    if (btr != null && !string.IsNullOrEmpty(btr.Name)) btrName = btr.Name;
                }
                catch { }
                data["block_name"] = btrName;
                data["position"] = Pt(br.Position);
                data["scale"] = new[] { Math.Round(br.ScaleFactors.X, 4), Math.Round(br.ScaleFactors.Y, 4), Math.Round(br.ScaleFactors.Z, 4) };
                data["rotation_deg"] = Math.Round(JsonArgs.RadToDeg(br.Rotation), 4);
                var attrs = new Dictionary<string, string>(StringComparer.Ordinal);
                foreach (ObjectId attId in br.AttributeCollection)
                {
                    var ar = tr.GetObject(attId, OpenMode.ForRead) as AttributeReference;
                    if (ar != null) attrs[ar.Tag] = ar.TextString;
                }
                if (attrs.Count > 0) data["attributes"] = attrs;
            }
            else if (ent is Dimension dim)
            {
                data["dimension_type"] = dim.GetType().Name;
                data["measurement"] = Math.Round(dim.Measurement, 4);
                data["text_override"] = dim.DimensionText;
                data["text_position"] = Pt(dim.TextPosition);
                if (dim is AlignedDimension ad)
                {
                    data["point1"] = Pt(ad.XLine1Point);
                    data["point2"] = Pt(ad.XLine2Point);
                    data["dim_line_point"] = Pt(ad.DimLinePoint);
                }
                else if (dim is RotatedDimension rd)
                {
                    data["point1"] = Pt(rd.XLine1Point);
                    data["point2"] = Pt(rd.XLine2Point);
                    data["dim_line_point"] = Pt(rd.DimLinePoint);
                    data["rotation_deg"] = Math.Round(JsonArgs.RadToDeg(rd.Rotation), 4);
                }
            }
            else if (ent is MLeader ml)
            {
                if (ml.ContentType == ContentType.MTextContent && ml.MText != null)
                {
                    data["text"] = ml.MText.Text;
                    data["location"] = Pt(ml.MText.Location);
                }
                data["leader_count"] = ml.LeaderCount;
            }
            else if (ent is Table tbl)
            {
                data["position"] = Pt(tbl.Position);
                data["rows"] = tbl.Rows.Count;
                data["columns"] = tbl.Columns.Count;
                if (tbl.Rows.Count > 0 && tbl.Columns.Count > 0)
                    data["first_cell"] = tbl.Cells[0, 0].TextString;
            }
            else if (ent is Viewport vp)
            {
                data["center"] = Pt(vp.CenterPoint);
                data["width"] = Math.Round(vp.Width, 4);
                data["height"] = Math.Round(vp.Height, 4);
                data["custom_scale"] = Math.Round(vp.CustomScale, 6);
                data["locked"] = vp.Locked;
                data["on"] = vp.On;
            }

            if (includeBounds)
            {
                var b = TryGetBounds(ent);
                if (b != null) data["bounds"] = b;
            }
            return data;
        }

        internal static double[] Pt(Point3d p)
        {
            return new[] { Math.Round(p.X, 4), Math.Round(p.Y, 4), Math.Round(p.Z, 4) };
        }

        internal static Dictionary<string, object> TryGetBounds(Entity ent)
        {
            try
            {
                var ext = ent.GeometricExtents;
                return new Dictionary<string, object>
                {
                    { "min", new[] { Math.Round(ext.MinPoint.X, 4), Math.Round(ext.MinPoint.Y, 4) } },
                    { "max", new[] { Math.Round(ext.MaxPoint.X, 4), Math.Round(ext.MaxPoint.Y, 4) } },
                };
            }
            catch
            {
                return null;
            }
        }

        internal static object Inspect(Dictionary<string, object> p)
        {
            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var layerFilter = JsonArgs.OptStr(p, "layer", null);
            var limit = Math.Max(1, Math.Min(1000, JsonArgs.IntOr(p, "limit", 100)));
            var sectionsReq = JsonArgs.StrList(p, "sections");
            var wantAll = sectionsReq.Count == 0;
            var want = new HashSet<string>(sectionsReq, StringComparer.OrdinalIgnoreCase);

            var result = new Dictionary<string, object>
            {
                { "document_name", doc.Name },
                { "units", db.Insunits.ToString() },
                { "space", spaceName },
            };

            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
            {
                var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                var countsByType = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
                var countsByLayer = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
                var entities = new List<object>();
                var total = 0;

                foreach (ObjectId id in space)
                {
                    var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                    if (ent == null) continue;
                    total++;
                    var t = ent.GetType().Name;
                    countsByType[t] = countsByType.TryGetValue(t, out var tc) ? tc + 1 : 1;
                    countsByLayer[ent.Layer] = countsByLayer.TryGetValue(ent.Layer, out var lc) ? lc + 1 : 1;
                    if ((wantAll || want.Contains("entities")) && entities.Count < limit)
                    {
                        if (string.IsNullOrEmpty(layerFilter) || string.Equals(ent.Layer, layerFilter, StringComparison.OrdinalIgnoreCase))
                            entities.Add(SerializeEntity(ent, tr, false));
                    }
                }

                if (wantAll || want.Contains("summary"))
                {
                    result["total_entities"] = total;
                    result["counts_by_type"] = countsByType;
                    result["counts_by_layer"] = countsByLayer;
                    result["extents"] = DrawingCore.SerializeExtents(db);
                }
                if (wantAll || want.Contains("entities"))
                {
                    result["entities"] = entities;
                    result["returned_entities"] = entities.Count;
                }
                if (wantAll || want.Contains("layers"))
                {
                    result["layers"] = StandardsAndBlocks.ReadLayers(db, tr);
                }
                if (wantAll || want.Contains("blocks"))
                {
                    result["blocks"] = StandardsAndBlocks.ReadBlocks(db, tr);
                }
                if (wantAll || want.Contains("layouts"))
                {
                    result["layouts"] = LayoutsAndPlot.ReadLayouts(db, tr);
                }
                if (want.Contains("styles"))
                {
                    result["text_styles"] = StandardsAndBlocks.ReadTextStyles(db, tr);
                    result["dim_styles"] = StandardsAndBlocks.ReadDimStyles(db, tr);
                }
                if (want.Contains("xrefs"))
                {
                    var xrefs = new List<object>();
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                    foreach (ObjectId bId in bt)
                    {
                        var btr = (BlockTableRecord)tr.GetObject(bId, OpenMode.ForRead);
                        if (btr.IsFromExternalReference)
                        {
                            xrefs.Add(new Dictionary<string, object>
                            {
                                { "name", btr.Name },
                                { "path", btr.PathName },
                                { "status", btr.XrefStatus.ToString() },
                            });
                        }
                    }
                    result["xrefs"] = xrefs;
                }
            }
            return result;
        }

        internal static object QueryEntities(Dictionary<string, object> p)
        {
            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var types = new HashSet<string>(JsonArgs.StrList(p, "types"), StringComparer.OrdinalIgnoreCase);
            var layers = new HashSet<string>(JsonArgs.StrList(p, "layers"), StringComparer.OrdinalIgnoreCase);
            var handles = new HashSet<string>(JsonArgs.StrList(p, "handles"), StringComparer.OrdinalIgnoreCase);
            var blockFilter = JsonArgs.OptStr(p, "block_name", null);
            var textPattern = JsonArgs.OptStr(p, "text_pattern", null);
            var colorFilter = JsonArgs.OptInt(p, "color_index");
            var window = JsonArgs.OptDict(p, "window");
            var offset = Math.Max(0, JsonArgs.IntOr(p, "offset", 0));
            var limit = Math.Max(1, Math.Min(2000, JsonArgs.IntOr(p, "limit", 200)));
            var includeBounds = JsonArgs.Bool(p, "include_bounds", false);

            Regex textRegex = null;
            if (!string.IsNullOrEmpty(textPattern))
            {
                try { textRegex = new Regex(textPattern, RegexOptions.IgnoreCase, TimeSpan.FromSeconds(2)); }
                catch { textRegex = new Regex(Regex.Escape(textPattern), RegexOptions.IgnoreCase); }
            }

            double winMinX = 0, winMinY = 0, winMaxX = 0, winMaxY = 0;
            var winInside = false;
            var hasWindow = window != null;
            if (hasWindow)
            {
                winMinX = JsonArgs.Num(window, "min_x");
                winMinY = JsonArgs.Num(window, "min_y");
                winMaxX = JsonArgs.Num(window, "max_x");
                winMaxY = JsonArgs.Num(window, "max_y");
                winInside = string.Equals(JsonArgs.OptStr(window, "mode", "crossing"), "inside", StringComparison.OrdinalIgnoreCase);
            }

            var items = new List<object>();
            var matched = 0;
            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
            {
                var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                foreach (ObjectId id in space)
                {
                    var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                    if (ent == null) continue;
                    if (handles.Count > 0 && !handles.Contains(ent.Handle.ToString())) continue;
                    if (types.Count > 0 && !MatchesType(ent, types)) continue;
                    if (layers.Count > 0 && !layers.Contains(ent.Layer)) continue;
                    if (colorFilter.HasValue && ent.ColorIndex != colorFilter.Value) continue;
                    if (!string.IsNullOrEmpty(blockFilter))
                    {
                        var br = ent as BlockReference;
                        if (br == null) continue;
                        var bname = GetEffectiveBlockName(br, tr);
                        if (!string.Equals(bname, blockFilter, StringComparison.OrdinalIgnoreCase)) continue;
                    }
                    if (textRegex != null)
                    {
                        var txt = ExtractText(ent);
                        if (txt == null || !textRegex.IsMatch(txt)) continue;
                    }
                    if (hasWindow && !MatchesWindow(ent, winMinX, winMinY, winMaxX, winMaxY, winInside)) continue;

                    if (matched >= offset && items.Count < limit)
                        items.Add(SerializeEntity(ent, tr, includeBounds));
                    matched++;
                }
            }

            return new Dictionary<string, object>
            {
                { "space", spaceName },
                { "matched", matched },
                { "offset", offset },
                { "returned", items.Count },
                { "has_more", offset + items.Count < matched },
                { "entities", items },
            };
        }

        private static bool MatchesType(Entity ent, HashSet<string> types)
        {
            var exact = ent.GetType().Name;
            if (types.Contains(exact)) return true;
            if (ent is Dimension && types.Contains("Dimension")) return true;
            if (ent is DBText && types.Contains("Text")) return true;
            if (ent is MText && types.Contains("Text")) return true;
            if (ent is BlockReference && types.Contains("Block")) return true;
            if (ent is Polyline && types.Contains("LWPolyline")) return true;
            return false;
        }

        internal static string GetEffectiveBlockName(BlockReference br, Transaction tr)
        {
            try
            {
                var btr = (BlockTableRecord)tr.GetObject(br.DynamicBlockTableRecord, OpenMode.ForRead);
                if (btr != null && !string.IsNullOrEmpty(btr.Name)) return btr.Name;
            }
            catch { }
            return br.Name;
        }

        internal static string ExtractText(Entity ent)
        {
            if (ent is DBText dt) return dt.TextString;
            if (ent is MText mt) return mt.Text;
            if (ent is Dimension d) return d.DimensionText;
            if (ent is MLeader ml && ml.ContentType == ContentType.MTextContent && ml.MText != null) return ml.MText.Text;
            return null;
        }

        private static bool MatchesWindow(Entity ent, double minX, double minY, double maxX, double maxY, bool inside)
        {
            try
            {
                var ext = ent.GeometricExtents;
                if (inside)
                {
                    return ext.MinPoint.X >= minX && ext.MaxPoint.X <= maxX
                        && ext.MinPoint.Y >= minY && ext.MaxPoint.Y <= maxY;
                }
                return !(ext.MaxPoint.X < minX || ext.MinPoint.X > maxX || ext.MaxPoint.Y < minY || ext.MinPoint.Y > maxY);
            }
            catch
            {
                return false;
            }
        }

        internal static object Measure(Dictionary<string, object> p)
        {
            var mode = JsonArgs.Str(p, "mode").ToLowerInvariant();
            if (mode == "distance_angle")
            {
                var p1 = JsonArgs.Pt2(p, "point1");
                var p2 = JsonArgs.Pt2(p, "point2");
                var dx = p2.X - p1.X;
                var dy = p2.Y - p1.Y;
                var dist = Math.Sqrt(dx * dx + dy * dy);
                var angleDeg = JsonArgs.RadToDeg(Math.Atan2(dy, dx));
                return new Dictionary<string, object>
                {
                    { "mode", mode },
                    { "distance", Math.Round(dist, 6) },
                    { "dx", Math.Round(dx, 6) },
                    { "dy", Math.Round(dy, 6) },
                    { "angle_deg", Math.Round(angleDeg, 4) },
                };
            }
            if (mode == "polygon_area")
            {
                var pts = JsonArgs.Pt2List(p, "points");
                if (pts.Count < 3) throw new ArgumentException("polygon_area requires at least 3 points.");
                var sum = 0.0;
                var perim = 0.0;
                for (var i = 0; i < pts.Count; i++)
                {
                    var a = pts[i];
                    var b = pts[(i + 1) % pts.Count];
                    sum += a.X * b.Y - b.X * a.Y;
                    perim += a.GetDistanceTo(b);
                }
                return new Dictionary<string, object>
                {
                    { "mode", mode },
                    { "area", Math.Round(Math.Abs(sum) * 0.5, 6) },
                    { "perimeter", Math.Round(perim, 6) },
                    { "vertex_count", pts.Count },
                };
            }
            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            if (mode == "extents")
            {
                return new Dictionary<string, object>
                {
                    { "mode", mode },
                    { "units", db.Insunits.ToString() },
                    { "extents", DrawingCore.SerializeExtents(db) },
                };
            }
            if (mode == "entity_metrics")
            {
                var handles = JsonArgs.StrList(p, "handles");
                if (handles.Count == 0) throw new ArgumentException("entity_metrics requires handles[].");
                var items = new List<object>();
                var totalLen = 0.0;
                var totalArea = 0.0;
                double minX = double.MaxValue, minY = double.MaxValue, maxX = double.MinValue, maxY = double.MinValue;
                var hasExt = false;
                using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                {
                    foreach (var h in handles)
                    {
                        var id = DrawingCore.TryGetObjectId(db, h);
                        if (id.IsNull) continue;
                        var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        var m = new Dictionary<string, object>
                        {
                            { "handle", h },
                            { "type", ent.GetType().Name },
                            { "layer", ent.Layer },
                        };
                        if (ent is Curve curve)
                        {
                            try
                            {
                                var len = curve.GetDistanceAtParameter(curve.EndParam) - curve.GetDistanceAtParameter(curve.StartParam);
                                m["length"] = Math.Round(len, 6);
                                totalLen += len;
                            }
                            catch { }
                            try
                            {
                                if (curve.Closed)
                                {
                                    var area = Math.Abs(curve.Area);
                                    m["area"] = Math.Round(area, 6);
                                    totalArea += area;
                                }
                            }
                            catch { }
                        }
                        else if (ent is Hatch hatch)
                        {
                            try
                            {
                                var area = Math.Abs(hatch.Area);
                                m["area"] = Math.Round(area, 6);
                                totalArea += area;
                            }
                            catch { }
                        }
                        try
                        {
                            var ext = ent.GeometricExtents;
                            minX = Math.Min(minX, ext.MinPoint.X);
                            minY = Math.Min(minY, ext.MinPoint.Y);
                            maxX = Math.Max(maxX, ext.MaxPoint.X);
                            maxY = Math.Max(maxY, ext.MaxPoint.Y);
                            hasExt = true;
                        }
                        catch { }
                        items.Add(m);
                    }
                }
                return new Dictionary<string, object>
                {
                    { "mode", mode },
                    { "units", db.Insunits.ToString() },
                    { "total_length", Math.Round(totalLen, 6) },
                    { "total_area", Math.Round(totalArea, 6) },
                    { "combined_bounds", hasExt ? new Dictionary<string, object> { { "min", new[] { Math.Round(minX, 4), Math.Round(minY, 4) } }, { "max", new[] { Math.Round(maxX, 4), Math.Round(maxY, 4) } }, { "width", Math.Round(maxX - minX, 4) }, { "height", Math.Round(maxY - minY, 4) } } : null },
                    { "entities", items },
                };
            }
            throw new ArgumentException("Unsupported measure mode: " + mode);
        }
    }
}
