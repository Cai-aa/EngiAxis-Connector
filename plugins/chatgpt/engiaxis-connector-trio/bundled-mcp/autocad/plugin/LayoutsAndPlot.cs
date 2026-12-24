using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.PlottingServices;
using Application = Autodesk.AutoCAD.ApplicationServices.Core.Application;

namespace CadAgentHub.AutoCAD
{
    internal static class LayoutsAndPlot
    {
        private static void GetSheetDims(string size, string orientation, out double width, out double height, out double marginA, out double marginC)
        {
            var s = (size ?? "A3").Trim().ToUpperInvariant();
            double baseW;
            double baseH;
            switch (s)
            {
                case "A0": baseW = 1189; baseH = 841; marginA = 25; marginC = 10; break;
                case "A1": baseW = 841; baseH = 594; marginA = 25; marginC = 10; break;
                case "A2": baseW = 594; baseH = 420; marginA = 25; marginC = 10; break;
                case "A4": baseW = 297; baseH = 210; marginA = 25; marginC = 5; break;
                default: baseW = 420; baseH = 297; marginA = 25; marginC = 5; break;
            }
            var portrait = string.Equals(orientation, "portrait", StringComparison.OrdinalIgnoreCase);
            width = portrait ? baseH : baseW;
            height = portrait ? baseW : baseH;
        }

        internal static List<object> ReadLayouts(Database db, Transaction tr)
        {
            var outList = new List<object>();
            var dict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
            foreach (DBDictionaryEntry entry in dict)
            {
                var layout = (Layout)tr.GetObject(entry.Value, OpenMode.ForRead);
                var btr = (BlockTableRecord)tr.GetObject(layout.BlockTableRecordId, OpenMode.ForRead);
                var vpCount = 0;
                foreach (ObjectId eid in btr)
                {
                    if (tr.GetObject(eid, OpenMode.ForRead) is Viewport vp && vp.Number > 1) vpCount++;
                }
                outList.Add(new Dictionary<string, object>
                {
                    { "name", layout.LayoutName },
                    { "tab_order", layout.TabOrder },
                    { "is_model", layout.ModelType },
                    { "paper_media", layout.CanonicalMediaName },
                    { "plot_device", layout.PlotConfigurationName },
                    { "viewport_count", vpCount },
                });
            }
            return outList;
        }

        internal static object CreateTitleBlock(Dictionary<string, object> p)
        {
            var size = JsonArgs.OptStr(p, "paper_size", "A3").ToUpperInvariant();
            var orientation = JsonArgs.OptStr(p, "orientation", "landscape").ToLowerInvariant();
            var standard = JsonArgs.OptStr(p, "standard", "GB").ToUpperInvariant();
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var scale = Math.Max(0.01, JsonArgs.NumOr(p, "scale", 1.0));
            var origin = JsonArgs.OptPt3(p, "origin") ?? Point3d.Origin;
            var layer = JsonArgs.OptStr(p, "layer", "6_TITLEBLOCK");
            var fields = JsonArgs.OptDict(p, "fields") ?? new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);

            GetSheetDims(size, orientation, out var sw, out var sh, out var ma, out var mc);
            var blockName = "EA_TITLEBLOCK_" + standard + "_" + size + "_" + (orientation == "portrait" ? "P" : "L");

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, layer, 7, "Continuous", 0.35);
                    var tsId = AnnotationsWrite.FindTextStyle(db, tr, JsonArgs.OptStr(p, "text_style", null));
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForWrite);
                    BlockTableRecord btr;
                    if (bt.Has(blockName))
                    {
                        btr = (BlockTableRecord)tr.GetObject(bt[blockName], OpenMode.ForWrite);
                        var oldIds = new List<ObjectId>();
                        foreach (ObjectId oid in btr) oldIds.Add(oid);
                        foreach (var oid in oldIds) tr.GetObject(oid, OpenMode.ForWrite).Erase();
                    }
                    else
                    {
                        btr = new BlockTableRecord { Name = blockName };
                        bt.Add(btr);
                        tr.AddNewlyCreatedDBObject(btr, true);
                    }

                    // Outer trim border (thin)
                    var outer = new Polyline(4);
                    outer.AddVertexAt(0, new Point2d(0, 0), 0, 0, 0);
                    outer.AddVertexAt(1, new Point2d(sw, 0), 0, 0, 0);
                    outer.AddVertexAt(2, new Point2d(sw, sh), 0, 0, 0);
                    outer.AddVertexAt(3, new Point2d(0, sh), 0, 0, 0);
                    outer.Closed = true;
                    outer.Layer = layer;
                    outer.LineWeight = LineWeight.LineWeight018;
                    DraftingWrite.AppendEntity(btr, tr, outer);

                    // Inner drawing frame (GB binding margin a=25mm, other edges c)
                    var ix0 = ma;
                    var iy0 = mc;
                    var ix1 = sw - mc;
                    var iy1 = sh - mc;
                    var inner = new Polyline(4);
                    inner.AddVertexAt(0, new Point2d(ix0, iy0), 0, 0, 0);
                    inner.AddVertexAt(1, new Point2d(ix1, iy0), 0, 0, 0);
                    inner.AddVertexAt(2, new Point2d(ix1, iy1), 0, 0, 0);
                    inner.AddVertexAt(3, new Point2d(ix0, iy1), 0, 0, 0);
                    inner.Closed = true;
                    inner.Layer = layer;
                    inner.LineWeight = LineWeight.LineWeight050;
                    DraftingWrite.AppendEntity(btr, tr, inner);

                    // Standard GB/T 10609.1 title block 180 x 56 mm at lower right
                    var tbW = Math.Min(180.0, (ix1 - ix0) * 0.9);
                    var tbH = 56.0;
                    var tx0 = ix1 - tbW;
                    var ty0 = iy0;
                    var tbBox = new Polyline(4);
                    tbBox.AddVertexAt(0, new Point2d(tx0, ty0), 0, 0, 0);
                    tbBox.AddVertexAt(1, new Point2d(ix1, ty0), 0, 0, 0);
                    tbBox.AddVertexAt(2, new Point2d(ix1, ty0 + tbH), 0, 0, 0);
                    tbBox.AddVertexAt(3, new Point2d(tx0, ty0 + tbH), 0, 0, 0);
                    tbBox.Closed = true;
                    tbBox.Layer = layer;
                    DraftingWrite.AppendEntity(btr, tr, tbBox);

                    // Internal grid lines
                    foreach (var ry in new[] { 14.0, 28.0, 42.0 })
                        DraftingWrite.AppendEntity(btr, tr, new Line(new Point3d(tx0, ty0 + ry, 0), new Point3d(ix1, ty0 + ry, 0)) { Layer = layer });
                    var splitX = tx0 + tbW * 0.55;
                    var midX = tx0 + tbW * 0.28;
                    DraftingWrite.AppendEntity(btr, tr, new Line(new Point3d(splitX, ty0, 0), new Point3d(splitX, ty0 + tbH, 0)) { Layer = layer });
                    DraftingWrite.AppendEntity(btr, tr, new Line(new Point3d(midX, ty0, 0), new Point3d(midX, ty0 + 28.0, 0)) { Layer = layer });
                    DraftingWrite.AppendEntity(btr, tr, new Line(new Point3d(splitX + tbW * 0.22, ty0, 0), new Point3d(splitX + tbW * 0.22, ty0 + 28.0, 0)) { Layer = layer });

                    // Editable attribute definitions
                    var defs = new[]
                    {
                        new Tuple<string, string, double, double, double>("DRAWING_TITLE", "Title", splitX + 2, ty0 + 44.5, 4.5),
                        new Tuple<string, string, double, double, double>("DRAWING_NO", "No.", splitX + 2, ty0 + 30.5, 3.5),
                        new Tuple<string, string, double, double, double>("MATERIAL", "Material", tx0 + 2, ty0 + 30.5, 3.2),
                        new Tuple<string, string, double, double, double>("COMPANY", "Company", tx0 + 2, ty0 + 44.5, 3.5),
                        new Tuple<string, string, double, double, double>("DESIGNER", "Designer", tx0 + 2, ty0 + 16.5, 2.8),
                        new Tuple<string, string, double, double, double>("CHECKER", "Checker", midX + 2, ty0 + 16.5, 2.8),
                        new Tuple<string, string, double, double, double>("DATE", "Date", tx0 + 2, ty0 + 2.5, 2.8),
                        new Tuple<string, string, double, double, double>("REMARKS", "Remarks", midX + 2, ty0 + 2.5, 2.8),
                        new Tuple<string, string, double, double, double>("SCALE", "Scale", splitX + 2, ty0 + 16.5, 2.8),
                        new Tuple<string, string, double, double, double>("MASS", "Mass", splitX + tbW * 0.22 + 2, ty0 + 16.5, 2.8),
                        new Tuple<string, string, double, double, double>("SHEET", "Sheet", splitX + 2, ty0 + 2.5, 2.8),
                    };

                    var defaults = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        { "SCALE", "1:" + scale.ToString("0.##", CultureInfo.InvariantCulture) },
                        { "SHEET", "1 / 1" },
                        { "DATE", DateTime.Now.ToString("yyyy-MM-dd") },
                    };

                    foreach (var d in defs)
                    {
                        var val = defaults.TryGetValue(d.Item1, out var dv) ? dv : string.Empty;
                        foreach (var kv in fields)
                        {
                            if (string.Equals(kv.Key, d.Item1, StringComparison.OrdinalIgnoreCase))
                            {
                                val = kv.Value == null ? string.Empty : Convert.ToString(kv.Value);
                                break;
                            }
                        }
                        var ad = new AttributeDefinition(new Point3d(d.Item3, d.Item4, 0), val, d.Item1, d.Item2, tsId)
                        {
                            Height = d.Item5,
                            Layer = layer,
                        };
                        DraftingWrite.AppendEntity(btr, tr, ad);
                    }

                    // Insert block reference in target space
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);
                    var br = new BlockReference(origin, btr.ObjectId)
                    {
                        ScaleFactors = new Scale3d(scale),
                        Layer = layer,
                    };
                    DraftingWrite.AppendEntity(space, tr, br);
                    var applied = new Dictionary<string, string>(StringComparer.Ordinal);
                    foreach (ObjectId eid in btr)
                    {
                        var ad = tr.GetObject(eid, OpenMode.ForRead) as AttributeDefinition;
                        if (ad == null || ad.Constant) continue;
                        var ar = new AttributeReference();
                        ar.SetAttributeFromBlock(ad, br.BlockTransform);
                        ar.TextString = ad.TextString;
                        br.AttributeCollection.AppendAttribute(ar);
                        tr.AddNewlyCreatedDBObject(ar, true);
                        applied[ad.Tag] = ar.TextString;
                    }
                    tr.Commit();

                    return new Dictionary<string, object>
                    {
                        { "handle", br.Handle.ToString() },
                        { "block_name", blockName },
                        { "paper_size", size },
                        { "orientation", orientation },
                        { "sheet_mm", new[] { sw, sh } },
                        { "usable_area_mm", new Dictionary<string, object> { { "min", new[] { origin.X + ix0 * scale, origin.Y + iy0 * scale } }, { "max", new[] { origin.X + ix1 * scale, origin.Y + iy1 * scale } } } },
                        { "scale", scale },
                        { "attributes", applied },
                    };
                }
            }
        }

        internal static object ManageLayouts(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                var lm = LayoutManager.Current;

                if (action == "list")
                {
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                        return new Dictionary<string, object> { { "active_layout", lm.CurrentLayout }, { "layouts", ReadLayouts(db, tr) } };
                }
                if (action == "create")
                {
                    var name = JsonArgs.Str(p, "name");
                    if (lm.GetLayoutId(name).IsNull)
                        lm.CreateLayout(name);
                    if (JsonArgs.Bool(p, "activate", true))
                        lm.CurrentLayout = name;
                    var paperSize = JsonArgs.OptStr(p, "paper_size", "A3");
                    var orientation = JsonArgs.OptStr(p, "orientation", "landscape");
                    ConfigureLayoutPageSetup(db, name, paperSize, orientation, JsonArgs.OptStr(p, "plot_device", null));
                    return new Dictionary<string, object> { { "action", action }, { "name", name }, { "active_layout", lm.CurrentLayout } };
                }
                if (action == "activate")
                {
                    var name = JsonArgs.Str(p, "name");
                    lm.CurrentLayout = name;
                    return new Dictionary<string, object> { { "action", action }, { "active_layout", lm.CurrentLayout } };
                }
                if (action == "rename")
                {
                    var oldName = JsonArgs.Str(p, "name");
                    var newName = JsonArgs.Str(p, "new_name");
                    lm.RenameLayout(oldName, newName);
                    return new Dictionary<string, object> { { "action", action }, { "old_name", oldName }, { "new_name", newName } };
                }
                if (action == "delete")
                {
                    var name = JsonArgs.Str(p, "name");
                    if (string.Equals(name, "Model", StringComparison.OrdinalIgnoreCase))
                        throw new ArgumentException("Model layout cannot be deleted.");
                    lm.DeleteLayout(name);
                    return new Dictionary<string, object> { { "action", action }, { "deleted", name } };
                }
                if (action == "configure_page_setup")
                {
                    var name = JsonArgs.OptStr(p, "name", lm.CurrentLayout);
                    var media = ConfigureLayoutPageSetup(db, name, JsonArgs.OptStr(p, "paper_size", "A3"), JsonArgs.OptStr(p, "orientation", "landscape"), JsonArgs.OptStr(p, "plot_device", null));
                    return new Dictionary<string, object> { { "action", action }, { "layout", name }, { "media", media } };
                }
            }
            throw new ArgumentException("Unsupported manage_layouts action: " + action);
        }

        private static string ConfigureLayoutPageSetup(Database db, string layoutName, string paperSize, string orientation, string requestedDevice)
        {
            string chosenMedia = string.Empty;
            using (var tr = db.TransactionManager.StartTransaction())
            {
                var dict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
                if (!dict.Contains(layoutName)) throw new ArgumentException("Layout not found: " + layoutName);
                var layout = (Layout)tr.GetObject(dict.GetAt(layoutName), OpenMode.ForWrite);
                var psv = PlotSettingsValidator.Current;
                var device = ResolvePlotDevice(psv, layout, "pdf", requestedDevice);
                psv.SetPlotConfigurationName(layout, device, null);
                psv.RefreshLists(layout);
                chosenMedia = ResolveCanonicalMedia(psv, layout, paperSize);
                if (!string.IsNullOrEmpty(chosenMedia))
                    psv.SetCanonicalMediaName(layout, chosenMedia);
                psv.SetPlotPaperUnits(layout, PlotPaperUnit.Millimeters);
                psv.SetPlotRotation(layout, PlotRotation.Degrees000);
                tr.Commit();
            }
            return chosenMedia;
        }

        internal static object ManageViewports(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var layoutName = JsonArgs.OptStr(p, "layout", LayoutManager.Current.CurrentLayout);
            if (string.Equals(layoutName, "Model", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Viewports require a PaperSpace layout name, not 'Model'.");

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                if (action == "list")
                {
                    var items = new List<object>();
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                    {
                        var space = DrawingCore.ResolveSpace(db, tr, layoutName, OpenMode.ForRead);
                        foreach (ObjectId oid in space)
                        {
                            var vp = tr.GetObject(oid, OpenMode.ForRead) as Viewport;
                            if (vp == null || vp.Number <= 1) continue;
                            items.Add(InspectAndMeasure.SerializeEntity(vp, tr, false));
                        }
                    }
                    return new Dictionary<string, object> { { "layout", layoutName }, { "viewports", items } };
                }

                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var space = DrawingCore.ResolveSpace(db, tr, layoutName, OpenMode.ForWrite);
                    if (action == "create")
                    {
                        var center = JsonArgs.Pt3(p, "paper_center");
                        var w = JsonArgs.Num(p, "paper_width");
                        var h = JsonArgs.Num(p, "paper_height");
                        var vp = new Viewport
                        {
                            CenterPoint = center,
                            Width = w,
                            Height = h,
                        };
                        var layer = JsonArgs.OptStr(p, "layer", "Defpoints");
                        DrawingCore.EnsureLayer(db, tr, layer, 7, "Continuous", 0.0, false);
                        vp.Layer = layer;
                        DraftingWrite.AppendEntity(space, tr, vp);

                        var autoFit = JsonArgs.Bool(p, "auto_fit_extents", false);
                        if (JsonArgs.Has(p, "view_center"))
                        {
                            var vc = JsonArgs.Pt2(p, "view_center");
                            vp.ViewCenter = vc;
                        }
                        if (autoFit)
                        {
                            db.UpdateExt(true);
                            var min = db.Extmin;
                            var max = db.Extmax;
                            if (min.X < max.X && min.Y < max.Y)
                            {
                                vp.ViewCenter = new Point2d((min.X + max.X) * 0.5, (min.Y + max.Y) * 0.5);
                                var sx = w / (max.X - min.X);
                                var sy = h / (max.Y - min.Y);
                                vp.CustomScale = Math.Min(sx, sy) * 0.9;
                            }
                        }
                        else if (JsonArgs.Has(p, "scale"))
                        {
                            vp.CustomScale = ParseScale(p["scale"]);
                        }
                        vp.Locked = JsonArgs.Bool(p, "locked", true);
                        try { vp.On = true; } catch { }
                        tr.Commit();
                        return new Dictionary<string, object>
                        {
                            { "action", action },
                            { "handle", vp.Handle.ToString() },
                            { "layout", layoutName },
                            { "custom_scale", Math.Round(vp.CustomScale, 6) },
                            { "locked", vp.Locked },
                        };
                    }
                    if (action == "update")
                    {
                        var h = JsonArgs.Str(p, "handle");
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) throw new ArgumentException("Viewport handle not found: " + h);
                        var vp = tr.GetObject(oid, OpenMode.ForWrite) as Viewport;
                        if (vp == null) throw new ArgumentException("Handle is not a Viewport: " + h);
                        if (JsonArgs.Has(p, "paper_width")) vp.Width = JsonArgs.Num(p, "paper_width");
                        if (JsonArgs.Has(p, "paper_height")) vp.Height = JsonArgs.Num(p, "paper_height");
                        if (JsonArgs.Has(p, "scale")) vp.CustomScale = ParseScale(p["scale"]);
                        if (JsonArgs.Has(p, "view_center")) vp.ViewCenter = JsonArgs.Pt2(p, "view_center");
                        if (JsonArgs.Has(p, "locked")) vp.Locked = JsonArgs.Bool(p, "locked", vp.Locked);
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "handle", h }, { "custom_scale", Math.Round(vp.CustomScale, 6) } };
                    }
                    if (action == "delete")
                    {
                        var h = JsonArgs.Str(p, "handle");
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) throw new ArgumentException("Viewport handle not found: " + h);
                        var vp = tr.GetObject(oid, OpenMode.ForWrite) as Viewport;
                        if (vp == null) throw new ArgumentException("Handle is not a Viewport: " + h);
                        vp.Erase();
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "deleted", h } };
                    }
                }
            }
            throw new ArgumentException("Unsupported manage_viewports action: " + action);
        }

        private static double ParseScale(object raw)
        {
            if (raw is double d && d > 0) return d;
            if (raw is int i && i > 0) return i;
            var s = Convert.ToString(raw, CultureInfo.InvariantCulture).Trim();
            if (s.Contains(":"))
            {
                var parts = s.Split(':');
                if (parts.Length == 2
                    && double.TryParse(parts[0], NumberStyles.Float, CultureInfo.InvariantCulture, out var num)
                    && double.TryParse(parts[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var den)
                    && num > 0 && den > 0)
                {
                    return num / den;
                }
            }
            if (double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed) && parsed > 0)
                return parsed;
            throw new ArgumentException("Invalid viewport scale: " + s + ". Use e.g. '1:50', '1:100', or 0.02.");
        }

        private static string ResolvePlotDevice(PlotSettingsValidator psv, PlotSettings ps, string format, string preferred)
        {
            var devices = new List<string>();
            foreach (string d in psv.GetPlotDeviceList()) devices.Add(d);
            if (!string.IsNullOrWhiteSpace(preferred))
            {
                foreach (var d in devices)
                    if (string.Equals(d, preferred, StringComparison.OrdinalIgnoreCase)) return d;
            }
            if (format == "png")
            {
                foreach (var d in devices)
                    if (d.IndexOf("PNG", StringComparison.OrdinalIgnoreCase) >= 0) return d;
            }
            foreach (var cand in new[] { "DWG To PDF.pc3", "AutoCAD PDF (General Documentation).pc3", "AutoCAD PDF (High Quality Print).pc3" })
            {
                foreach (var d in devices)
                    if (string.Equals(d, cand, StringComparison.OrdinalIgnoreCase)) return d;
            }
            foreach (var d in devices)
                if (d.IndexOf("PDF", StringComparison.OrdinalIgnoreCase) >= 0) return d;
            return devices.Count > 0 ? devices[0] : "DWG To PDF.pc3";
        }

        private static string ResolveCanonicalMedia(PlotSettingsValidator psv, PlotSettings ps, string paperSize)
        {
            var s = (paperSize ?? "A3").Trim().ToUpperInvariant();
            var list = new List<string>();
            foreach (string m in psv.GetCanonicalMediaNameList(ps)) list.Add(m);

            foreach (var m in list)
                if (m.IndexOf("ISO_full_bleed_" + s + "_", StringComparison.OrdinalIgnoreCase) >= 0) return m;
            foreach (var m in list)
                if (m.IndexOf("ISO_expand_" + s + "_", StringComparison.OrdinalIgnoreCase) >= 0) return m;
            foreach (var m in list)
                if (m.IndexOf("ISO_" + s + "_", StringComparison.OrdinalIgnoreCase) >= 0) return m;
            foreach (var m in list)
                if (m.IndexOf(s, StringComparison.OrdinalIgnoreCase) >= 0) return m;
            return list.Count > 0 ? list[0] : string.Empty;
        }

        internal static object PlotPdf(Dictionary<string, object> p)
        {
            var target = JsonArgs.OptStr(p, "target", "model").ToLowerInvariant();
            var outputPath = JsonArgs.Str(p, "output_path");
            var paperSize = JsonArgs.OptStr(p, "paper_size", "A3");
            var orientation = JsonArgs.OptStr(p, "orientation", "landscape").ToLowerInvariant();
            var format = JsonArgs.OptStr(p, "format", "pdf").ToLowerInvariant();
            var layoutName = JsonArgs.OptStr(p, "layout_name", null);
            var deviceHint = JsonArgs.OptStr(p, "plot_device", null);
            var ctb = JsonArgs.OptStr(p, "style_sheet", null);

            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            var prevBgPlot = Application.GetSystemVariable("BACKGROUNDPLOT");
            var files = new List<object>();

            try
            {
                Application.SetSystemVariable("BACKGROUNDPLOT", 0);
                using (doc.LockDocument())
                {
                    var targets = new List<Tuple<string, string>>();
                    if (target == "all_layouts")
                    {
                        var outDir = Path.GetFullPath(outputPath);
                        if (Path.HasExtension(outDir)) outDir = Path.GetDirectoryName(outDir);
                        if (!Directory.Exists(outDir)) Directory.CreateDirectory(outDir);
                        var stem = Path.GetFileNameWithoutExtension(doc.Name);
                        if (string.IsNullOrWhiteSpace(stem)) stem = "drawing";
                        using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                        {
                            var dict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
                            foreach (DBDictionaryEntry entry in dict)
                            {
                                var l = (Layout)tr.GetObject(entry.Value, OpenMode.ForRead);
                                if (l.ModelType) continue;
                                var safeName = l.LayoutName.Replace(' ', '_').Replace('/', '_').Replace('\\', '_');
                                targets.Add(Tuple.Create(l.LayoutName, Path.Combine(outDir, stem + "_" + safeName + "." + format)));
                            }
                        }
                    }
                    else if (target == "layout")
                    {
                        var name = !string.IsNullOrWhiteSpace(layoutName) ? layoutName : LayoutManager.Current.CurrentLayout;
                        targets.Add(Tuple.Create(name, Path.GetFullPath(outputPath)));
                    }
                    else
                    {
                        targets.Add(Tuple.Create("Model", Path.GetFullPath(outputPath)));
                    }

                    foreach (var pair in targets)
                    {
                        var targetLayout = pair.Item1;
                        var fileOut = pair.Item2;
                        var dir = Path.GetDirectoryName(fileOut);
                        if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir)) Directory.CreateDirectory(dir);
                        if (File.Exists(fileOut)) File.Delete(fileOut);

                        PlotSingleLayout(db, targetLayout, fileOut, paperSize, orientation, format, deviceHint, ctb, p);
                        var fi = new FileInfo(fileOut);
                        if (!fi.Exists || fi.Length <= 0)
                            throw new IOException("Plot produced empty or missing output: " + fileOut);
                        files.Add(new Dictionary<string, object>
                        {
                            { "layout", targetLayout },
                            { "path", fileOut },
                            { "bytes", fi.Length },
                        });
                    }
                }
            }
            finally
            {
                try { Application.SetSystemVariable("BACKGROUNDPLOT", prevBgPlot); } catch { }
            }

            return new Dictionary<string, object> { { "format", format }, { "count", files.Count }, { "files", files } };
        }

        private static void PlotSingleLayout(
            Database db, string layoutName, string outputFile, string paperSize, string orientation, string format, string deviceHint, string ctb, Dictionary<string, object> p)
        {
            var prevLayout = LayoutManager.Current.CurrentLayout;
            if (!string.Equals(prevLayout, layoutName, StringComparison.OrdinalIgnoreCase))
            {
                LayoutManager.Current.CurrentLayout = layoutName;
            }

            using (var tr = db.TransactionManager.StartTransaction())
            {
                var dict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
                if (!dict.Contains(layoutName)) throw new ArgumentException("Layout not found: " + layoutName);
                var layout = (Layout)tr.GetObject(dict.GetAt(layoutName), OpenMode.ForRead);

                var pi = new PlotInfo { Layout = layout.ObjectId };
                var ps = new PlotSettings(layout.ModelType);
                ps.CopyFrom(layout);
                var psv = PlotSettingsValidator.Current;
                var device = ResolvePlotDevice(psv, ps, format, deviceHint);
                psv.SetPlotConfigurationName(ps, device, null);
                psv.RefreshLists(ps);
                var media = ResolveCanonicalMedia(psv, ps, paperSize);
                if (!string.IsNullOrEmpty(media)) psv.SetCanonicalMediaName(ps, media);
                psv.SetPlotPaperUnits(ps, PlotPaperUnit.Millimeters);
                if (!string.IsNullOrEmpty(ctb))
                {
                    try { psv.SetCurrentStyleSheet(ps, ctb); } catch { }
                }

                if (JsonArgs.Has(p, "window"))
                {
                    var w = JsonArgs.Dict(p, "window");
                    var ext = new Extents2d(JsonArgs.Num(w, "min_x"), JsonArgs.Num(w, "min_y"), JsonArgs.Num(w, "max_x"), JsonArgs.Num(w, "max_y"));
                    psv.SetPlotWindowArea(ps, ext);
                    psv.SetPlotType(ps, Autodesk.AutoCAD.DatabaseServices.PlotType.Window);
                }
                else
                {
                    if (layout.ModelType)
                    {
                        db.UpdateExt(true);
                        psv.SetPlotType(ps, Autodesk.AutoCAD.DatabaseServices.PlotType.Extents);
                    }
                    else
                    {
                        psv.SetPlotType(ps, Autodesk.AutoCAD.DatabaseServices.PlotType.Layout);
                    }
                }
                psv.SetUseStandardScale(ps, true);
                psv.SetStdScaleType(ps, StdScaleType.ScaleToFit);
                psv.SetPlotCentered(ps, true);
                psv.SetPlotRotation(ps, orientation == "portrait" ? PlotRotation.Degrees090 : PlotRotation.Degrees000);

                pi.OverrideSettings = ps;
                var piv = new PlotInfoValidator { MediaMatchingPolicy = MatchingPolicy.MatchEnabled };
                piv.Validate(pi);

                if (PlotFactory.ProcessPlotState != ProcessPlotState.NotPlotting)
                    throw new InvalidOperationException("AutoCAD plotter is currently busy.");

                using (var engine = PlotFactory.CreatePublishEngine())
                {
                    engine.BeginPlot(null, null);
                    engine.BeginDocument(pi, outputFile, null, 1, true, outputFile);
                    var pageInfo = new PlotPageInfo();
                    engine.BeginPage(pageInfo, pi, true, null);
                    engine.BeginGenerateGraphics(null);
                    engine.EndGenerateGraphics(null);
                    engine.EndPage(null);
                    engine.EndDocument(null);
                    engine.EndPlot(null);
                }
                tr.Commit();
            }

            if (!string.Equals(LayoutManager.Current.CurrentLayout, prevLayout, StringComparison.OrdinalIgnoreCase))
            {
                try { LayoutManager.Current.CurrentLayout = prevLayout; } catch { }
            }
        }
    }
}
