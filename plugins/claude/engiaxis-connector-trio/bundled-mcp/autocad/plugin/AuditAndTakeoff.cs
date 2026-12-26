using System;
using System.Collections.Generic;
using System.Globalization;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;

namespace CadAgentHub.AutoCAD
{
    internal static class AuditAndTakeoff
    {
        internal static object AuditDrawing(Dictionary<string, object> p)
        {
            var tol = Math.Max(1e-7, JsonArgs.NumOr(p, "tolerance", 1e-4));
            var closedLayerList = JsonArgs.StrList(p, "closed_layers");
            if (closedLayerList.Count == 0)
                closedLayerList.AddRange(new[] { "A-AREA", "AREA", "ROOM", "OUTLINE", "0_OUTLINE" });
            var closedLayers = new HashSet<string>(closedLayerList, StringComparer.OrdinalIgnoreCase);

            var zeroLength = new List<string>();
            var duplicates = new List<string>();
            var defaultLayerEnts = new List<string>();
            var nonByLayer = new List<string>();
            var openContours = new List<string>();
            var unresolvedXrefs = new List<string>();
            var textHeights = new List<double>();
            var textSamples = new Dictionary<double, string>();
            var totalEntities = 0;

            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            List<string> purgeLayers = new List<string>();
            List<string> purgeBlocks = new List<string>();
            List<string> purgeTextStyles = new List<string>();

            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
            {
                var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                var seenLines = new HashSet<string>(StringComparer.Ordinal);
                var seenCircles = new HashSet<string>(StringComparer.Ordinal);

                foreach (ObjectId oid in ms)
                {
                    var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                    if (ent == null) continue;
                    totalEntities++;
                    var h = ent.Handle.ToString();

                    if (string.Equals(ent.Layer, "0", StringComparison.OrdinalIgnoreCase)
                        || string.Equals(ent.Layer, "Defpoints", StringComparison.OrdinalIgnoreCase))
                    {
                        if (!(ent is Viewport)) defaultLayerEnts.Add(h);
                    }
                    if (!ent.Color.IsByLayer || !string.Equals(ent.Linetype, "ByLayer", StringComparison.OrdinalIgnoreCase))
                        nonByLayer.Add(h);

                    if (ent is Line line)
                    {
                        if (line.Length < tol)
                        {
                            zeroLength.Add(h);
                        }
                        else
                        {
                            var k = CanonicalLineKey(line, tol);
                            if (!seenLines.Add(k)) duplicates.Add(h);
                        }
                    }
                    else if (ent is Circle circ)
                    {
                        if (circ.Radius < tol)
                        {
                            zeroLength.Add(h);
                        }
                        else
                        {
                            var k = CanonicalCircleKey(circ, tol);
                            if (!seenCircles.Add(k)) duplicates.Add(h);
                        }
                    }
                    else if (ent is Arc arc)
                    {
                        if (arc.Length < tol || arc.Radius < tol) zeroLength.Add(h);
                    }
                    else if (ent is Polyline pl)
                    {
                        if (pl.Length < tol) zeroLength.Add(h);
                        if (!pl.Closed && closedLayers.Contains(pl.Layer)) openContours.Add(h);
                    }
                    else if (ent is DBText dt)
                    {
                        var r = Math.Round(dt.Height, 2);
                        textHeights.Add(r);
                        if (!textSamples.ContainsKey(r)) textSamples[r] = h;
                    }
                    else if (ent is MText mt)
                    {
                        var r = Math.Round(mt.TextHeight, 2);
                        textHeights.Add(r);
                        if (!textSamples.ContainsKey(r)) textSamples[r] = h;
                    }
                }

                // Purge candidates (read-only)
                var candidates = new ObjectIdCollection();
                var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
                foreach (ObjectId id in lt) candidates.Add(id);
                foreach (ObjectId id in bt)
                {
                    var btr = (BlockTableRecord)tr.GetObject(id, OpenMode.ForRead);
                    if (btr.IsFromExternalReference && btr.XrefStatus != XrefStatus.Resolved)
                        unresolvedXrefs.Add(btr.Name);
                    if (!btr.IsLayout && !btr.IsAnonymous) candidates.Add(id);
                }
                var tst = (TextStyleTable)tr.GetObject(db.TextStyleTableId, OpenMode.ForRead);
                foreach (ObjectId id in tst) candidates.Add(id);
                db.Purge(candidates);
                foreach (ObjectId pid in candidates)
                {
                    var obj = tr.GetObject(pid, OpenMode.ForRead);
                    if (obj is LayerTableRecord lr) purgeLayers.Add(lr.Name);
                    else if (obj is BlockTableRecord br) purgeBlocks.Add(br.Name);
                    else if (obj is TextStyleTableRecord trc) purgeTextStyles.Add(trc.Name);
                }
            }

            // Text height outliers (> 5x median)
            var distinctHeights = new List<double>(textSamples.Keys);
            distinctHeights.Sort();
            var heightOutliers = new List<string>();
            if (textHeights.Count >= 3)
            {
                textHeights.Sort();
                var median = textHeights[textHeights.Count / 2];
                if (median > 0)
                {
                    foreach (var kv in textSamples)
                    {
                        if (kv.Key > median * 5.0 || kv.Key < median * 0.2)
                            heightOutliers.Add(kv.Value + " (h=" + kv.Key.ToString("0.##", CultureInfo.InvariantCulture) + ")");
                    }
                }
            }

            var penalty = Math.Min(25, zeroLength.Count * 5)
                + Math.Min(25, duplicates.Count * 5)
                + Math.Min(15, openContours.Count * 5)
                + Math.Min(15, unresolvedXrefs.Count * 15)
                + Math.Min(10, defaultLayerEnts.Count > 0 ? 5 : 0)
                + Math.Min(10, (purgeLayers.Count + purgeBlocks.Count) > 0 ? 5 : 0);
            var score = Math.Max(0, 100 - penalty);

            return new Dictionary<string, object>
            {
                { "score", score },
                { "total_entities", totalEntities },
                { "tolerance", tol },
                { "extents", DrawingCore.SerializeExtents(db) },
                {
                    "summary",
                    new Dictionary<string, object>
                    {
                        { "zero_length_count", zeroLength.Count },
                        { "duplicate_count", duplicates.Count },
                        { "default_layer_count", defaultLayerEnts.Count },
                        { "non_bylayer_count", nonByLayer.Count },
                        { "open_contour_count", openContours.Count },
                        { "unresolved_xref_count", unresolvedXrefs.Count },
                        { "purge_layer_count", purgeLayers.Count },
                        { "purge_block_count", purgeBlocks.Count },
                        { "purge_text_style_count", purgeTextStyles.Count },
                        { "text_height_outlier_count", heightOutliers.Count },
                    }
                },
                {
                    "issues",
                    new Dictionary<string, object>
                    {
                        { "zero_length_handles", Cap(zeroLength, 50) },
                        { "duplicate_handles", Cap(duplicates, 50) },
                        { "default_layer_handles", Cap(defaultLayerEnts, 50) },
                        { "non_bylayer_handles", Cap(nonByLayer, 50) },
                        { "open_contour_handles", Cap(openContours, 50) },
                        { "unresolved_xrefs", unresolvedXrefs },
                        { "purge_layers", Cap(purgeLayers, 50) },
                        { "purge_blocks", Cap(purgeBlocks, 50) },
                        { "purge_text_styles", Cap(purgeTextStyles, 50) },
                        { "distinct_text_heights", distinctHeights },
                        { "text_height_outliers", Cap(heightOutliers, 20) },
                    }
                },
            };
        }

        internal static object CleanupDrawing(Dictionary<string, object> p)
        {
            var dryRun = JsonArgs.Bool(p, "dry_run", true);
            var confirm = JsonArgs.Bool(p, "confirm", false);
            var apply = !dryRun && confirm;
            var tol = Math.Max(1e-7, JsonArgs.NumOr(p, "tolerance", 1e-4));
            var removeZero = JsonArgs.Bool(p, "remove_zero_length", true);
            var removeDup = JsonArgs.Bool(p, "remove_duplicates", true);
            var purgeUnused = JsonArgs.Bool(p, "purge_unused", true);
            var resetByLayer = JsonArgs.Bool(p, "reset_bylayer", false);

            var removedZero = new List<string>();
            var removedDup = new List<string>();
            var resetCount = 0;
            var purgedNames = new List<string>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                    var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                    var seenLines = new HashSet<string>(StringComparer.Ordinal);
                    var seenCircles = new HashSet<string>(StringComparer.Ordinal);

                    foreach (ObjectId oid in ms)
                    {
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        var erasedNow = false;
                        if (ent is Line line)
                        {
                            if (removeZero && line.Length < tol)
                            {
                                removedZero.Add(line.Handle.ToString());
                                if (apply) { line.UpgradeOpen(); line.Erase(); }
                                erasedNow = true;
                            }
                            else if (removeDup)
                            {
                                var k = CanonicalLineKey(line, tol);
                                if (!seenLines.Add(k))
                                {
                                    removedDup.Add(line.Handle.ToString());
                                    if (apply) { line.UpgradeOpen(); line.Erase(); }
                                    erasedNow = true;
                                }
                            }
                        }
                        else if (ent is Circle circ)
                        {
                            if (removeZero && circ.Radius < tol)
                            {
                                removedZero.Add(circ.Handle.ToString());
                                if (apply) { circ.UpgradeOpen(); circ.Erase(); }
                                erasedNow = true;
                            }
                            else if (removeDup)
                            {
                                var k = CanonicalCircleKey(circ, tol);
                                if (!seenCircles.Add(k))
                                {
                                    removedDup.Add(circ.Handle.ToString());
                                    if (apply) { circ.UpgradeOpen(); circ.Erase(); }
                                    erasedNow = true;
                                }
                            }
                        }
                        else if (ent is Polyline pl && removeZero && pl.Length < tol)
                        {
                            removedZero.Add(pl.Handle.ToString());
                            if (apply) { pl.UpgradeOpen(); pl.Erase(); }
                            erasedNow = true;
                        }

                        if (!erasedNow && resetByLayer && (!ent.Color.IsByLayer || !string.Equals(ent.Linetype, "ByLayer", StringComparison.OrdinalIgnoreCase)))
                        {
                            resetCount++;
                            if (apply)
                            {
                                ent.UpgradeOpen();
                                ent.ColorIndex = 256;
                                ent.Linetype = "ByLayer";
                                ent.LineWeight = LineWeight.ByLayer;
                            }
                        }
                    }

                    if (purgeUnused)
                    {
                        var cands = new ObjectIdCollection();
                        var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
                        foreach (ObjectId id in lt) cands.Add(id);
                        foreach (ObjectId id in bt)
                        {
                            var btr = (BlockTableRecord)tr.GetObject(id, OpenMode.ForRead);
                            if (!btr.IsLayout && !btr.IsAnonymous) cands.Add(id);
                        }
                        var tst = (TextStyleTable)tr.GetObject(db.TextStyleTableId, OpenMode.ForRead);
                        foreach (ObjectId id in tst) cands.Add(id);
                        db.Purge(cands);
                        foreach (ObjectId pid in cands)
                        {
                            var rec = tr.GetObject(pid, apply ? OpenMode.ForWrite : OpenMode.ForRead);
                            if (rec is SymbolTableRecord str)
                            {
                                purgedNames.Add(str.Name);
                                if (apply) str.Erase();
                            }
                        }
                    }

                    if (apply) tr.Commit();
                }
            }

            return new Dictionary<string, object>
            {
                { "dry_run", !apply },
                { "removed_zero_length", removedZero.Count },
                { "removed_duplicates", removedDup.Count },
                { "reset_bylayer", resetCount },
                { "purged_symbols", purgedNames.Count },
                { "sample_zero_length", Cap(removedZero, 30) },
                { "sample_duplicates", Cap(removedDup, 30) },
                { "purged_names", Cap(purgedNames, 50) },
            };
        }

        internal static object QuantityTakeoff(Dictionary<string, object> p)
        {
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var areasByLayer = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
            var lengthsByLayer = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
            var countsByLayer = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            var blockBom = new Dictionary<string, Dictionary<string, object>>(StringComparer.OrdinalIgnoreCase);
            var closedLoops = new List<Tuple<string, string, List<Point2d>, double>>();
            var labels = new List<Tuple<Point2d, string>>();

            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            var factorToM = UnitToMeterFactor(db.Insunits);

            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
            {
                var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                foreach (ObjectId oid in space)
                {
                    var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                    if (ent == null) continue;
                    countsByLayer[ent.Layer] = countsByLayer.TryGetValue(ent.Layer, out var lc) ? lc + 1 : 1;

                    if (ent is Curve curve)
                    {
                        try
                        {
                            var len = Math.Abs(curve.GetDistanceAtParameter(curve.EndParam) - curve.GetDistanceAtParameter(curve.StartParam));
                            lengthsByLayer[ent.Layer] = lengthsByLayer.TryGetValue(ent.Layer, out var sumL) ? sumL + len : len;
                        }
                        catch { }
                        if (curve.Closed)
                        {
                            try
                            {
                                var area = Math.Abs(curve.Area);
                                areasByLayer[ent.Layer] = areasByLayer.TryGetValue(ent.Layer, out var sumA) ? sumA + area : area;
                                if (ent is Polyline pl && pl.NumberOfVertices >= 3)
                                {
                                    var pts = new List<Point2d>();
                                    for (var i = 0; i < pl.NumberOfVertices; i++) pts.Add(pl.GetPoint2dAt(i));
                                    closedLoops.Add(Tuple.Create(pl.Handle.ToString(), pl.Layer, pts, area));
                                }
                            }
                            catch { }
                        }
                    }
                    else if (ent is Hatch hatch)
                    {
                        try
                        {
                            var area = Math.Abs(hatch.Area);
                            areasByLayer[ent.Layer] = areasByLayer.TryGetValue(ent.Layer, out var sumA) ? sumA + area : area;
                        }
                        catch { }
                    }
                    else if (ent is DBText dt)
                    {
                        labels.Add(Tuple.Create(new Point2d(dt.Position.X, dt.Position.Y), dt.TextString.Trim()));
                    }
                    else if (ent is MText mt)
                    {
                        labels.Add(Tuple.Create(new Point2d(mt.Location.X, mt.Location.Y), mt.Text.Trim()));
                    }
                    else if (ent is BlockReference br)
                    {
                        var bname = InspectAndMeasure.GetEffectiveBlockName(br, tr);
                        var attrs = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                        foreach (ObjectId attId in br.AttributeCollection)
                        {
                            var ar = tr.GetObject(attId, OpenMode.ForRead) as AttributeReference;
                            if (ar != null) attrs[ar.Tag] = ar.TextString;
                        }
                        var key = bname;
                        foreach (var kv in attrs) key += "|" + kv.Key + "=" + kv.Value;
                        if (blockBom.TryGetValue(key, out var existing))
                        {
                            existing["count"] = Convert.ToInt32(existing["count"]) + 1;
                        }
                        else
                        {
                            blockBom[key] = new Dictionary<string, object>
                            {
                                { "block_name", bname },
                                { "layer", br.Layer },
                                { "count", 1 },
                                { "attributes", attrs },
                            };
                        }
                    }
                }
            }

            // Detect interior text labels inside closed polylines (room schedules)
            var rooms = new List<object>();
            foreach (var loop in closedLoops)
            {
                var foundLabels = new List<string>();
                foreach (var lbl in labels)
                {
                    if (PointInPolygon(lbl.Item1, loop.Item3) && !string.IsNullOrEmpty(lbl.Item2))
                        foundLabels.Add(lbl.Item2);
                }
                if (foundLabels.Count > 0 || loop.Item2.IndexOf("AREA", StringComparison.OrdinalIgnoreCase) >= 0 || loop.Item2.IndexOf("ROOM", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    rooms.Add(new Dictionary<string, object>
                    {
                        { "handle", loop.Item1 },
                        { "layer", loop.Item2 },
                        { "label", foundLabels.Count > 0 ? string.Join(" / ", foundLabels) : "(unlabeled)" },
                        { "area_raw", Math.Round(loop.Item4, 4) },
                        { "area_m2", Math.Round(loop.Item4 * factorToM * factorToM, 4) },
                    });
                }
            }

            var layerSummary = new List<object>();
            foreach (var kv in countsByLayer)
            {
                var len = lengthsByLayer.TryGetValue(kv.Key, out var lv) ? lv : 0.0;
                var area = areasByLayer.TryGetValue(kv.Key, out var av) ? av : 0.0;
                layerSummary.Add(new Dictionary<string, object>
                {
                    { "layer", kv.Key },
                    { "entity_count", kv.Value },
                    { "total_length_raw", Math.Round(len, 4) },
                    { "total_length_m", Math.Round(len * factorToM, 4) },
                    { "total_area_raw", Math.Round(area, 4) },
                    { "total_area_m2", Math.Round(area * factorToM * factorToM, 4) },
                });
            }

            var bomList = new List<object>(blockBom.Values);
            string insertedTableHandle = null;
            var tablePt = JsonArgs.OptPt3(p, "insert_table_at");
            if (tablePt.HasValue && (bomList.Count > 0 || rooms.Count > 0))
            {
                var tblRows = new List<object>();
                foreach (var rObj in rooms)
                {
                    var rd = (Dictionary<string, object>)rObj;
                    tblRows.Add(new[] { Convert.ToString(rd["label"]), Convert.ToString(rd["layer"]), Convert.ToString(rd["area_m2"]) + " m2" });
                }
                foreach (var bObj in bomList)
                {
                    var bd = (Dictionary<string, object>)bObj;
                    tblRows.Add(new[] { Convert.ToString(bd["block_name"]), "Block", Convert.ToString(bd["count"]) });
                }
                var tblRes = (Dictionary<string, object>)AnnotationsWrite.DrawTable(new Dictionary<string, object>
                {
                    { "position", new[] { tablePt.Value.X, tablePt.Value.Y, tablePt.Value.Z } },
                    { "title", "Quantity Takeoff / BOM" },
                    { "headers", new[] { "Item", "Category", "Value / Qty" } },
                    { "rows", tblRows },
                    { "col_widths", new[] { 45.0, 30.0, 28.0 } },
                });
                insertedTableHandle = Convert.ToString(tblRes["handle"]);
            }

            return new Dictionary<string, object>
            {
                { "units", db.Insunits.ToString() },
                { "layers", layerSummary },
                { "rooms", rooms },
                { "block_bom", bomList },
                { "inserted_table_handle", insertedTableHandle },
            };
        }

        private static bool PointInPolygon(Point2d pt, List<Point2d> poly)
        {
            var inside = false;
            var n = poly.Count;
            for (int i = 0, j = n - 1; i < n; j = i++)
            {
                var xi = poly[i].X; var yi = poly[i].Y;
                var xj = poly[j].X; var yj = poly[j].Y;
                var intersect = ((yi > pt.Y) != (yj > pt.Y))
                    && (pt.X < (xj - xi) * (pt.Y - yi) / ((yj - yi) == 0 ? 1e-12 : (yj - yi)) + xi);
                if (intersect) inside = !inside;
            }
            return inside;
        }

        private static double UnitToMeterFactor(UnitsValue units)
        {
            switch (units)
            {
                case UnitsValue.Millimeters: return 0.001;
                case UnitsValue.Centimeters: return 0.01;
                case UnitsValue.Decimeters: return 0.1;
                case UnitsValue.Meters: return 1.0;
                case UnitsValue.Inches: return 0.0254;
                case UnitsValue.Feet: return 0.3048;
                default: return 0.001;
            }
        }

        private static string CanonicalLineKey(Line line, double tol)
        {
            var q = Math.Max(tol, 1e-6);
            var ax = Math.Round(line.StartPoint.X / q);
            var ay = Math.Round(line.StartPoint.Y / q);
            var bx = Math.Round(line.EndPoint.X / q);
            var by = Math.Round(line.EndPoint.Y / q);
            if (ax > bx || (ax == bx && ay > by))
            {
                var tx = ax; ax = bx; bx = tx;
                var ty = ay; ay = by; by = ty;
            }
            return string.Format(CultureInfo.InvariantCulture, "L:{0}:{1}:{2}:{3}:{4}", line.Layer, ax, ay, bx, by);
        }

        private static string CanonicalCircleKey(Circle c, double tol)
        {
            var q = Math.Max(tol, 1e-6);
            return string.Format(
                CultureInfo.InvariantCulture, "C:{0}:{1}:{2}:{3}",
                c.Layer,
                Math.Round(c.Center.X / q),
                Math.Round(c.Center.Y / q),
                Math.Round(c.Radius / q));
        }

        private static List<string> Cap(List<string> src, int max)
        {
            return src.Count <= max ? src : src.GetRange(0, max);
        }
    }
}
