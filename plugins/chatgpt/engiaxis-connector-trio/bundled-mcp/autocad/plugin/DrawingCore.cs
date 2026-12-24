using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.CompilerServices;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Application = Autodesk.AutoCAD.ApplicationServices.Core.Application;

namespace CadAgentHub.AutoCAD
{
    internal static class DrawingCore
    {
        internal static Document GetActiveDoc()
        {
            var doc = Application.DocumentManager.MdiActiveDocument;
            if (doc == null)
                throw new InvalidOperationException("No active AutoCAD document is open.");
            return doc;
        }

        internal static BlockTableRecord ResolveSpace(Database db, Transaction tr, string spaceName, OpenMode mode)
        {
            var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            if (string.IsNullOrWhiteSpace(spaceName) || string.Equals(spaceName, "model", StringComparison.OrdinalIgnoreCase) || string.Equals(spaceName, "*Model_Space", StringComparison.OrdinalIgnoreCase))
            {
                return (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], mode);
            }
            if (string.Equals(spaceName, "paper", StringComparison.OrdinalIgnoreCase) || string.Equals(spaceName, "*Paper_Space", StringComparison.OrdinalIgnoreCase))
            {
                return (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.PaperSpace], mode);
            }
            var layoutDict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
            if (layoutDict.Contains(spaceName))
            {
                var layout = (Layout)tr.GetObject(layoutDict.GetAt(spaceName), OpenMode.ForRead);
                return (BlockTableRecord)tr.GetObject(layout.BlockTableRecordId, mode);
            }
            throw new ArgumentException("Unknown space or layout: " + spaceName);
        }

        internal static string GetSpaceName(Database db, Transaction tr, string spaceArg)
        {
            if (string.IsNullOrWhiteSpace(spaceArg) || string.Equals(spaceArg, "model", StringComparison.OrdinalIgnoreCase))
                return "Model";
            if (string.Equals(spaceArg, "paper", StringComparison.OrdinalIgnoreCase))
                return LayoutManager.Current.CurrentLayout;
            var layoutDict = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
            if (layoutDict.Contains(spaceArg)) return spaceArg;
            return spaceArg;
        }

        internal static Color ParseColor(object raw)
        {
            if (raw == null) return Color.FromColorIndex(ColorMethod.ByLayer, 256);
            if (raw is int i)
                return Color.FromColorIndex(i == 256 ? ColorMethod.ByLayer : (i == 0 ? ColorMethod.ByBlock : ColorMethod.ByAci), (short)Math.Max(0, Math.Min(256, i)));
            if (raw is long l)
            {
                var ci = (int)Math.Max(0, Math.Min(256, l));
                return Color.FromColorIndex(ci == 256 ? ColorMethod.ByLayer : (ci == 0 ? ColorMethod.ByBlock : ColorMethod.ByAci), (short)ci);
            }
            if (raw is double d)
            {
                var ci = (int)Math.Max(0, Math.Min(256, Math.Round(d)));
                return Color.FromColorIndex(ci == 256 ? ColorMethod.ByLayer : (ci == 0 ? ColorMethod.ByBlock : ColorMethod.ByAci), (short)ci);
            }
            var s = Convert.ToString(raw, CultureInfo.InvariantCulture).Trim();
            if (string.IsNullOrEmpty(s) || string.Equals(s, "bylayer", StringComparison.OrdinalIgnoreCase))
                return Color.FromColorIndex(ColorMethod.ByLayer, 256);
            if (string.Equals(s, "byblock", StringComparison.OrdinalIgnoreCase))
                return Color.FromColorIndex(ColorMethod.ByBlock, 0);
            if (s.StartsWith("#") && s.Length == 7)
            {
                var r = Convert.ToByte(s.Substring(1, 2), 16);
                var g = Convert.ToByte(s.Substring(3, 2), 16);
                var b = Convert.ToByte(s.Substring(5, 2), 16);
                return Color.FromRgb(r, g, b);
            }
            if (int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out var parsedIdx))
            {
                var ci = Math.Max(0, Math.Min(256, parsedIdx));
                return Color.FromColorIndex(ci == 256 ? ColorMethod.ByLayer : (ci == 0 ? ColorMethod.ByBlock : ColorMethod.ByAci), (short)ci);
            }
            switch (s.ToLowerInvariant())
            {
                case "red": return Color.FromColorIndex(ColorMethod.ByAci, 1);
                case "yellow": return Color.FromColorIndex(ColorMethod.ByAci, 2);
                case "green": return Color.FromColorIndex(ColorMethod.ByAci, 3);
                case "cyan": return Color.FromColorIndex(ColorMethod.ByAci, 4);
                case "blue": return Color.FromColorIndex(ColorMethod.ByAci, 5);
                case "magenta": return Color.FromColorIndex(ColorMethod.ByAci, 6);
                case "white": return Color.FromColorIndex(ColorMethod.ByAci, 7);
                case "gray":
                case "grey": return Color.FromColorIndex(ColorMethod.ByAci, 8);
                case "lightgray":
                case "lightgrey": return Color.FromColorIndex(ColorMethod.ByAci, 9);
                case "orange": return Color.FromColorIndex(ColorMethod.ByAci, 30);
                default:
                    throw new ArgumentException("Unrecognized color value: " + s + ". Use ACI 0..256, color name, or #RRGGBB.");
            }
        }

        internal static string ColorToString(Color color)
        {
            if (color == null) return "bylayer";
            if (color.IsByLayer) return "bylayer";
            if (color.IsByBlock) return "byblock";
            if (color.ColorMethod == ColorMethod.ByColor)
                return "#" + color.Red.ToString("X2") + color.Green.ToString("X2") + color.Blue.ToString("X2");
            return color.ColorIndex.ToString(CultureInfo.InvariantCulture);
        }

        internal static LineWeight ParseLineWeight(double mm)
        {
            if (mm < -2.5) return LineWeight.ByLayer;
            if (mm < -1.5) return LineWeight.ByBlock;
            if (mm < 0) return LineWeight.ByLayer;
            var values = new[]
            {
                new KeyValuePair<double, LineWeight>(0.00, LineWeight.LineWeight000),
                new KeyValuePair<double, LineWeight>(0.05, LineWeight.LineWeight005),
                new KeyValuePair<double, LineWeight>(0.09, LineWeight.LineWeight009),
                new KeyValuePair<double, LineWeight>(0.13, LineWeight.LineWeight013),
                new KeyValuePair<double, LineWeight>(0.15, LineWeight.LineWeight015),
                new KeyValuePair<double, LineWeight>(0.18, LineWeight.LineWeight018),
                new KeyValuePair<double, LineWeight>(0.20, LineWeight.LineWeight020),
                new KeyValuePair<double, LineWeight>(0.25, LineWeight.LineWeight025),
                new KeyValuePair<double, LineWeight>(0.30, LineWeight.LineWeight030),
                new KeyValuePair<double, LineWeight>(0.35, LineWeight.LineWeight035),
                new KeyValuePair<double, LineWeight>(0.40, LineWeight.LineWeight040),
                new KeyValuePair<double, LineWeight>(0.50, LineWeight.LineWeight050),
                new KeyValuePair<double, LineWeight>(0.53, LineWeight.LineWeight053),
                new KeyValuePair<double, LineWeight>(0.60, LineWeight.LineWeight060),
                new KeyValuePair<double, LineWeight>(0.70, LineWeight.LineWeight070),
                new KeyValuePair<double, LineWeight>(0.80, LineWeight.LineWeight080),
                new KeyValuePair<double, LineWeight>(0.90, LineWeight.LineWeight090),
                new KeyValuePair<double, LineWeight>(1.00, LineWeight.LineWeight100),
                new KeyValuePair<double, LineWeight>(1.06, LineWeight.LineWeight106),
                new KeyValuePair<double, LineWeight>(1.20, LineWeight.LineWeight120),
                new KeyValuePair<double, LineWeight>(1.40, LineWeight.LineWeight140),
                new KeyValuePair<double, LineWeight>(1.58, LineWeight.LineWeight158),
                new KeyValuePair<double, LineWeight>(2.00, LineWeight.LineWeight200),
                new KeyValuePair<double, LineWeight>(2.11, LineWeight.LineWeight211),
            };
            var best = LineWeight.ByLayer;
            var bestDiff = double.MaxValue;
            foreach (var pair in values)
            {
                var diff = Math.Abs(mm - pair.Key);
                if (diff < bestDiff)
                {
                    bestDiff = diff;
                    best = pair.Value;
                }
            }
            return best;
        }

        internal static double LineWeightToMm(LineWeight lw)
        {
            var raw = (int)lw;
            if (raw < 0) return raw;
            return raw / 100.0;
        }

        internal static ObjectId EnsureLinetype(Database db, Transaction tr, string name)
        {
            var ltt = (LinetypeTable)tr.GetObject(db.LinetypeTableId, OpenMode.ForRead);
            if (string.IsNullOrWhiteSpace(name) || string.Equals(name, "Continuous", StringComparison.OrdinalIgnoreCase))
            {
                if (ltt.Has("Continuous")) return ltt["Continuous"];
            }
            if (string.Equals(name, "ByLayer", StringComparison.OrdinalIgnoreCase))
                return db.ByLayerLinetype;
            if (string.Equals(name, "ByBlock", StringComparison.OrdinalIgnoreCase))
                return db.ByBlockLinetype;

            var upper = name.Trim().ToUpperInvariant();
            if (ltt.Has(name)) return ltt[name];
            if (ltt.Has(upper)) return ltt[upper];

            foreach (var linFile in new[] { "acadiso.lin", "acad.lin" })
            {
                try
                {
                    db.LoadLineTypeFile(upper, linFile);
                    ltt = (LinetypeTable)tr.GetObject(db.LinetypeTableId, OpenMode.ForRead);
                    if (ltt.Has(upper)) return ltt[upper];
                }
                catch
                {
                    // Fallback to programmatic ISO definition below.
                }
            }

            ltt.UpgradeOpen();
            var ltr = new LinetypeTableRecord
            {
                Name = upper,
            };
            double[] pattern;
            string desc;
            switch (upper)
            {
                case "CENTER":
                case "CENTER2":
                    desc = "Center ____ _ ____ _ ____";
                    pattern = new[] { 12.0, -3.0, 2.0, -3.0 };
                    break;
                case "DASHED":
                case "DASHED2":
                    desc = "Dashed __ __ __ __";
                    pattern = new[] { 6.0, -3.0 };
                    break;
                case "HIDDEN":
                case "HIDDEN2":
                    desc = "Hidden _ _ _ _ _";
                    pattern = new[] { 3.0, -1.5 };
                    break;
                case "PHANTOM":
                case "PHANTOM2":
                    desc = "Phantom ____ _ _ ____";
                    pattern = new[] { 12.0, -2.5, 2.0, -2.5, 2.0, -2.5 };
                    break;
                case "DASHDOT":
                case "DASHDOT2":
                    desc = "Dash dot __ . __ . __";
                    pattern = new[] { 8.0, -2.0, 0.0, -2.0 };
                    break;
                case "DOT":
                case "DOT2":
                    desc = "Dot . . . . .";
                    pattern = new[] { 0.0, -2.0 };
                    break;
                case "BORDER":
                    desc = "Border __ __ . __ __ .";
                    pattern = new[] { 8.0, -2.0, 8.0, -2.0, 0.0, -2.0 };
                    break;
                default:
                    desc = "Custom dashed " + upper;
                    pattern = new[] { 5.0, -2.5 };
                    break;
            }
            var total = 0.0;
            for (var i = 0; i < pattern.Length; i++) total += Math.Abs(pattern[i]);
            ltr.AsciiDescription = desc;
            ltr.PatternLength = total;
            ltr.NumDashes = pattern.Length;
            for (var i = 0; i < pattern.Length; i++)
                ltr.SetDashLengthAt(i, pattern[i]);
            var id = ltt.Add(ltr);
            tr.AddNewlyCreatedDBObject(ltr, true);
            return id;
        }

        internal static ObjectId EnsureLayer(
            Database db,
            Transaction tr,
            string name,
            object colorObj = null,
            string linetype = null,
            double? lineweightMm = null,
            bool? isPlottable = null,
            bool? isOff = null,
            bool? isFrozen = null,
            bool? isLocked = null,
            string description = null)
        {
            if (string.IsNullOrWhiteSpace(name))
                return db.Clayer;
            var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
            LayerTableRecord rec;
            ObjectId id;
            if (lt.Has(name))
            {
                id = lt[name];
                var hasUpdates = colorObj != null || linetype != null || lineweightMm.HasValue || isPlottable.HasValue || isOff.HasValue || isFrozen.HasValue || isLocked.HasValue || description != null;
                if (!hasUpdates) return id;
                rec = (LayerTableRecord)tr.GetObject(id, OpenMode.ForWrite);
            }
            else
            {
                lt.UpgradeOpen();
                rec = new LayerTableRecord { Name = name };
                id = lt.Add(rec);
                tr.AddNewlyCreatedDBObject(rec, true);
            }

            if (colorObj != null)
            {
                var c = ParseColor(colorObj);
                if (!c.IsByLayer && !c.IsByBlock) rec.Color = c;
            }
            if (!string.IsNullOrWhiteSpace(linetype))
                rec.LinetypeObjectId = EnsureLinetype(db, tr, linetype);
            if (lineweightMm.HasValue)
                rec.LineWeight = ParseLineWeight(lineweightMm.Value);
            if (isPlottable.HasValue)
                rec.IsPlottable = isPlottable.Value;
            if (isOff.HasValue)
                rec.IsOff = isOff.Value;
            if (isFrozen.HasValue && !string.Equals(name, "0", StringComparison.OrdinalIgnoreCase))
            {
                if (db.Clayer != id || !isFrozen.Value)
                    rec.IsFrozen = isFrozen.Value;
            }
            if (isLocked.HasValue)
                rec.IsLocked = isLocked.Value;
            if (description != null)
            {
                try { rec.Description = description; } catch { }
            }
            return id;
        }

        internal static ObjectId TryGetObjectId(Database db, string handleHex)
        {
            if (string.IsNullOrWhiteSpace(handleHex)) return ObjectId.Null;
            var clean = handleHex.Trim();
            if (clean.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
                clean = clean.Substring(2);
            if (!long.TryParse(clean, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out var value) || value <= 0)
                return ObjectId.Null;
            var handle = new Handle(value);
            if (db.TryGetObjectId(handle, out var id) && !id.IsNull && !id.IsErased)
                return id;
            return ObjectId.Null;
        }

        internal static void ApplyCommonProps(Entity ent, Database db, Transaction tr, IDictionary<string, object> spec, string defaultLayer = null)
        {
            var layer = JsonArgs.OptStr(spec, "layer", defaultLayer);
            if (!string.IsNullOrWhiteSpace(layer))
            {
                EnsureLayer(db, tr, layer);
                ent.Layer = layer;
            }
            if (JsonArgs.Has(spec, "color"))
                ent.Color = ParseColor(spec["color"]);
            var lt = JsonArgs.OptStr(spec, "linetype", null);
            if (!string.IsNullOrWhiteSpace(lt))
            {
                EnsureLinetype(db, tr, lt);
                ent.Linetype = lt;
            }
            var ltScale = JsonArgs.OptNum(spec, "linetype_scale");
            if (ltScale.HasValue && ltScale.Value > 0)
                ent.LinetypeScale = ltScale.Value;
            var lw = JsonArgs.OptNum(spec, "lineweight");
            if (lw.HasValue)
                ent.LineWeight = ParseLineWeight(lw.Value);
            if (JsonArgs.Has(spec, "visible"))
                ent.Visible = JsonArgs.Bool(spec, "visible", true);
        }

        internal static Dictionary<string, object> SerializeExtents(Database db)
        {
            try
            {
                db.UpdateExt(false);
                var min = db.Extmin;
                var max = db.Extmax;
                if (min.X <= max.X && min.Y <= max.Y)
                {
                    return new Dictionary<string, object>
                    {
                        { "min", new[] { Math.Round(min.X, 4), Math.Round(min.Y, 4), Math.Round(min.Z, 4) } },
                        { "max", new[] { Math.Round(max.X, 4), Math.Round(max.Y, 4), Math.Round(max.Z, 4) } },
                        { "width", Math.Round(max.X - min.X, 4) },
                        { "height", Math.Round(max.Y - min.Y, 4) },
                    };
                }
            }
            catch
            {
                // Fall back to ModelSpace entity bounds scan below.
            }

            try
            {
                double minX = double.MaxValue, minY = double.MaxValue, minZ = double.MaxValue;
                double maxX = double.MinValue, maxY = double.MinValue, maxZ = double.MinValue;
                var found = false;
                using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                {
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                    var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                    foreach (ObjectId oid in ms)
                    {
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        try
                        {
                            var ext = ent.GeometricExtents;
                            minX = Math.Min(minX, ext.MinPoint.X);
                            minY = Math.Min(minY, ext.MinPoint.Y);
                            minZ = Math.Min(minZ, ext.MinPoint.Z);
                            maxX = Math.Max(maxX, ext.MaxPoint.X);
                            maxY = Math.Max(maxY, ext.MaxPoint.Y);
                            maxZ = Math.Max(maxZ, ext.MaxPoint.Z);
                            found = true;
                        }
                        catch { }
                    }
                }
                if (!found) return null;
                return new Dictionary<string, object>
                {
                    { "min", new[] { Math.Round(minX, 4), Math.Round(minY, 4), Math.Round(minZ, 4) } },
                    { "max", new[] { Math.Round(maxX, 4), Math.Round(maxY, 4), Math.Round(maxZ, 4) } },
                    { "width", Math.Round(maxX - minX, 4) },
                    { "height", Math.Round(maxY - minY, 4) },
                };
            }
            catch
            {
                return null;
            }
        }

        private static bool IsAcMgdLoaded()
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                var name = asm.GetName().Name;
                if (string.Equals(name, "Acmgd", StringComparison.OrdinalIgnoreCase))
                    return true;
            }
            return false;
        }

        private static int GetSdiMode()
        {
            try
            {
                var raw = Application.GetSystemVariable("SDI");
                return raw != null ? Convert.ToInt32(raw, CultureInfo.InvariantCulture) : 0;
            }
            catch
            {
                return 0;
            }
        }

        internal static object GetStatus()
        {
            var dm = Application.DocumentManager;
            var doc = dm.MdiActiveDocument;
            string versionText = string.Empty;
            try { versionText = Application.Version.ToString(); } catch { }
            var sdiMode = GetSdiMode();
            var isAppCtx = dm.IsApplicationContext;

            if (doc == null)
            {
                return new Dictionary<string, object>
                {
                    { "bridge_version", EntryPoint.BridgeVersion },
                    { "protocol_version", EntryPoint.ProtocolVersion },
                    { "pid", Process.GetCurrentProcess().Id },
                    { "pipe_name", EntryPoint.ActivePipeName },
                    { "autocad_version", versionText },
                    { "has_active_document", false },
                    { "sdi_mode", sdiMode },
                    { "is_application_context", isAppCtx },
                    { "capabilities", Router.Capabilities },
                };
            }

            var db = doc.Database;
            var modelCount = 0;
            var layerCount = 0;
            var blockCount = 0;
            var layoutCount = 0;
            string currentLayer = "0";
            string currentTextStyle = "Standard";
            string currentDimStyle = "Standard";
            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
            {
                var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                foreach (ObjectId _ in ms) modelCount++;
                foreach (ObjectId bId in bt)
                {
                    var btr = (BlockTableRecord)tr.GetObject(bId, OpenMode.ForRead);
                    if (!btr.IsLayout && !btr.IsAnonymous) blockCount++;
                }
                var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
                foreach (ObjectId _ in lt) layerCount++;
                var layouts = (DBDictionary)tr.GetObject(db.LayoutDictionaryId, OpenMode.ForRead);
                layoutCount = layouts.Count;
                var cl = (LayerTableRecord)tr.GetObject(db.Clayer, OpenMode.ForRead);
                currentLayer = cl.Name;
                var ts = (TextStyleTableRecord)tr.GetObject(db.Textstyle, OpenMode.ForRead);
                currentTextStyle = ts.Name;
                var ds = (DimStyleTableRecord)tr.GetObject(db.Dimstyle, OpenMode.ForRead);
                currentDimStyle = ds.Name;
            }

            return new Dictionary<string, object>
            {
                { "bridge_version", EntryPoint.BridgeVersion },
                { "protocol_version", EntryPoint.ProtocolVersion },
                { "pid", Process.GetCurrentProcess().Id },
                { "pipe_name", EntryPoint.ActivePipeName },
                { "autocad_version", versionText },
                { "has_active_document", true },
                { "sdi_mode", sdiMode },
                { "is_application_context", isAppCtx },
                { "document_name", doc.Name },
                { "document_path", File.Exists(db.Filename) ? db.Filename : doc.Name },
                { "is_read_only", doc.IsReadOnly },
                { "units", db.Insunits.ToString() },
                { "units_code", (int)db.Insunits },
                { "current_layer", currentLayer },
                { "current_text_style", currentTextStyle },
                { "current_dim_style", currentDimStyle },
                { "active_layout", LayoutManager.Current.CurrentLayout },
                { "extents", SerializeExtents(db) },
                {
                    "counts",
                    new Dictionary<string, object>
                    {
                        { "model_entities", modelCount },
                        { "layers", layerCount },
                        { "blocks", blockCount },
                        { "layouts", layoutCount },
                    }
                },
                { "capabilities", Router.Capabilities },
            };
        }

        internal static object DocumentManage(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var dm = Application.DocumentManager;

            if (action == "list")
            {
                var docs = new List<object>();
                foreach (Document d in dm)
                {
                    docs.Add(new Dictionary<string, object>
                    {
                        { "name", d.Name },
                        { "path", File.Exists(d.Database.Filename) ? d.Database.Filename : d.Name },
                        { "is_active", d == dm.MdiActiveDocument },
                        { "is_read_only", d.IsReadOnly },
                        { "units", d.Database.Insunits.ToString() },
                    });
                }
                return new Dictionary<string, object> { { "documents", docs }, { "count", docs.Count } };
            }

            if (action == "new")
            {
                if (!IsAcMgdLoaded())
                    throw new InvalidOperationException("Document new/open requires interactive AutoCAD (acad.exe); accoreconsole runs single-document mode.");
                var units = JsonArgs.OptStr(p, "units", "Millimeters");
                var sdi = GetSdiMode();
                if (sdi != 0)
                {
                    var cur = dm.MdiActiveDocument;
                    var curFile = cur != null ? (cur.Database.Filename ?? string.Empty) : string.Empty;
                    var isUnsavedOrTemplate = string.IsNullOrEmpty(curFile)
                        || !File.Exists(curFile)
                        || curFile.EndsWith(".dwt", StringComparison.OrdinalIgnoreCase);
                    if (cur != null && isUnsavedOrTemplate)
                    {
                        var modelCount = 0;
                        using (var tr = cur.Database.TransactionManager.StartOpenCloseTransaction())
                        {
                            var bt = (BlockTable)tr.GetObject(cur.Database.BlockTableId, OpenMode.ForRead);
                            var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                            foreach (ObjectId _ in ms) modelCount++;
                        }
                        if (modelCount == 0)
                        {
                            using (cur.LockDocument())
                            {
                                cur.Database.Insunits = ParseUnits(units);
                            }
                            return new Dictionary<string, object>
                            {
                                { "action", "new" },
                                { "document_name", cur.Name },
                                { "units", cur.Database.Insunits.ToString() },
                                { "reused_empty_sdi_document", true },
                                { "sdi_mode", sdi },
                            };
                        }
                    }
                    throw new InvalidOperationException("AutoCAD is in SDI mode (SDI=" + sdi + "); run SDI 0 in AutoCAD to allow multiple open drawings.");
                }

                var template = JsonArgs.OptStr(p, "template", string.Empty);
                var resolvedTemplate = !string.IsNullOrWhiteSpace(template) && File.Exists(template) ? template : "acadiso.dwt";
                Document createdDoc = null;
                System.Exception createErr = null;
                dm.ExecuteInApplicationContext(_ =>
                {
                    try
                    {
                        dm.AppContextNewDocument(resolvedTemplate);
                        createdDoc = dm.MdiActiveDocument;
                    }
                    catch (System.Exception firstErr)
                    {
                        try
                        {
                            dm.AppContextNewDocument(string.Empty);
                            createdDoc = dm.MdiActiveDocument;
                        }
                        catch
                        {
                            createErr = firstErr;
                        }
                    }
                }, null);
                if (createErr != null) throw createErr;
                var doc = createdDoc ?? dm.MdiActiveDocument;
                if (doc == null) throw new InvalidOperationException("Failed to create new AutoCAD document.");
                using (doc.LockDocument())
                {
                    doc.Database.Insunits = ParseUnits(units);
                }
                return new Dictionary<string, object>
                {
                    { "action", "new" },
                    { "document_name", doc.Name },
                    { "units", doc.Database.Insunits.ToString() },
                };
            }

            if (action == "open")
            {
                var path = JsonArgs.Str(p, "path");
                var fullPath = Path.GetFullPath(path);
                if (!File.Exists(fullPath))
                    throw new FileNotFoundException("Drawing file not found: " + fullPath);
                var readOnly = JsonArgs.Bool(p, "read_only", false);

                foreach (Document d in dm)
                {
                    if (string.Equals(d.Name, fullPath, StringComparison.OrdinalIgnoreCase)
                        || (File.Exists(d.Database.Filename) && string.Equals(Path.GetFullPath(d.Database.Filename), fullPath, StringComparison.OrdinalIgnoreCase)))
                    {
                        dm.MdiActiveDocument = d;
                        return new Dictionary<string, object>
                        {
                            { "action", "open" },
                            { "already_open", true },
                            { "document_name", d.Name },
                            { "path", fullPath },
                            { "is_read_only", d.IsReadOnly },
                        };
                    }
                }

                if (!IsAcMgdLoaded())
                    throw new InvalidOperationException("Document new/open requires interactive AutoCAD (acad.exe); accoreconsole runs single-document mode.");
                var sdi = GetSdiMode();
                if (sdi != 0)
                    throw new InvalidOperationException("AutoCAD is in SDI mode (SDI=" + sdi + "); set SDI=0 to open additional drawings alongside the active document.");

                Document openedDoc = null;
                System.Exception openErr = null;
                dm.ExecuteInApplicationContext(_ =>
                {
                    try
                    {
                        if (readOnly)
                        {
                            openedDoc = GuiDocumentOps.OpenDocument(dm, fullPath, true);
                        }
                        else
                        {
                            dm.AppContextOpenDocument(fullPath);
                            openedDoc = dm.MdiActiveDocument;
                        }
                        if (openedDoc != null && dm.MdiActiveDocument != openedDoc)
                            dm.MdiActiveDocument = openedDoc;
                    }
                    catch (System.Exception ex)
                    {
                        openErr = ex;
                    }
                }, null);
                if (openErr != null) throw openErr;
                var doc = openedDoc ?? dm.MdiActiveDocument;
                if (doc == null) throw new InvalidOperationException("Failed to open AutoCAD document: " + fullPath);
                return new Dictionary<string, object>
                {
                    { "action", "open" },
                    { "document_name", doc.Name },
                    { "path", fullPath },
                    { "is_read_only", doc.IsReadOnly },
                };
            }

            if (action == "activate")
            {
                var name = JsonArgs.Str(p, "name");
                foreach (Document d in dm)
                {
                    if (string.Equals(d.Name, name, StringComparison.OrdinalIgnoreCase)
                        || string.Equals(Path.GetFileName(d.Name), name, StringComparison.OrdinalIgnoreCase))
                    {
                        dm.MdiActiveDocument = d;
                        return new Dictionary<string, object> { { "action", "activate" }, { "document_name", d.Name } };
                    }
                }
                throw new ArgumentException("Open document not found: " + name);
            }

            var active = GetActiveDoc();
            using (active.LockDocument())
            {
                var db = active.Database;
                if (action == "set_units")
                {
                    var units = JsonArgs.Str(p, "units");
                    db.Insunits = ParseUnits(units);
                    return new Dictionary<string, object>
                    {
                        { "action", "set_units" },
                        { "units", db.Insunits.ToString() },
                        { "units_code", (int)db.Insunits },
                    };
                }
                if (action == "zoom_extents")
                {
                    db.UpdateExt(true);
                    var min = db.Extmin;
                    var max = db.Extmax;
                    if (min.X <= max.X && min.Y <= max.Y)
                    {
                        var ed = active.Editor;
                        using (var view = ed.GetCurrentView())
                        {
                            var w = Math.Max(max.X - min.X, 1.0) * 1.1;
                            var h = Math.Max(max.Y - min.Y, 1.0) * 1.1;
                            view.CenterPoint = new Point2d((min.X + max.X) * 0.5, (min.Y + max.Y) * 0.5);
                            view.Width = w;
                            view.Height = h;
                            ed.SetCurrentView(view);
                        }
                    }
                    return new Dictionary<string, object>
                    {
                        { "action", "zoom_extents" },
                        { "extents", SerializeExtents(db) },
                    };
                }
                if (action == "regen")
                {
                    active.Editor.Regen();
                    return new Dictionary<string, object> { { "action", "regen" }, { "ok", true } };
                }
                if (action == "undo")
                {
                    var steps = Math.Max(1, JsonArgs.IntOr(p, "steps", 1));
                    active.SendStringToExecute("_UNDO " + steps + " ", true, false, false);
                    return new Dictionary<string, object> { { "action", "undo" }, { "steps", steps } };
                }
            }
            throw new ArgumentException("Unsupported document_manage action: " + action);
        }

        internal static UnitsValue ParseUnits(string units)
        {
            if (string.IsNullOrWhiteSpace(units)) return UnitsValue.Millimeters;
            switch (units.Trim().ToLowerInvariant())
            {
                case "mm":
                case "millimeter":
                case "millimeters": return UnitsValue.Millimeters;
                case "cm":
                case "centimeter":
                case "centimeters": return UnitsValue.Centimeters;
                case "m":
                case "meter":
                case "meters": return UnitsValue.Meters;
                case "in":
                case "inch":
                case "inches": return UnitsValue.Inches;
                case "ft":
                case "foot":
                case "feet": return UnitsValue.Feet;
                case "unitless": return UnitsValue.Undefined;
                default:
                    if (Enum.TryParse<UnitsValue>(units, true, out var uv)) return uv;
                    throw new ArgumentException("Unsupported units: " + units);
            }
        }

        internal static DwgVersion ParseDwgVersion(string ver)
        {
            if (string.IsNullOrWhiteSpace(ver)) return DwgVersion.Current;
            switch (ver.Trim().ToUpperInvariant())
            {
                case "2018":
                case "R2018":
                case "AC1032": return DwgVersion.AC1032;
                case "2013":
                case "R2013":
                case "AC1027": return DwgVersion.AC1027;
                case "2010":
                case "R2010":
                case "AC1024": return DwgVersion.AC1024;
                case "2007":
                case "R2007":
                case "AC1021": return DwgVersion.AC1021;
                case "CURRENT": return DwgVersion.Current;
                default: return DwgVersion.Current;
            }
        }

        internal static object SaveCopy(Dictionary<string, object> p)
        {
            var path = JsonArgs.Str(p, "path");
            var overwrite = JsonArgs.Bool(p, "overwrite", false);
            var format = JsonArgs.OptStr(p, "format", string.Empty).ToLowerInvariant();
            var dwgVer = ParseDwgVersion(JsonArgs.OptStr(p, "dwg_version", "current"));

            var fullPath = Path.GetFullPath(path);
            var ext = Path.GetExtension(fullPath).ToLowerInvariant();
            if (string.IsNullOrEmpty(format))
                format = ext == ".dxf" ? "dxf" : "dwg";
            if (format == "dxf" && ext != ".dxf")
                fullPath += ".dxf";
            else if (format != "dxf" && ext != ".dwg")
                fullPath += ".dwg";

            if (File.Exists(fullPath) && !overwrite)
                throw new IOException("Target file already exists (pass overwrite=true to replace): " + fullPath);

            var dir = Path.GetDirectoryName(fullPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                Directory.CreateDirectory(dir);

            var doc = GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                if (format == "dxf")
                {
                    db.DxfOut(fullPath, 16, dwgVer);
                }
                else
                {
                    db.SaveAs(fullPath, false, dwgVer, db.SecurityParameters);
                }
            }

            var info = new FileInfo(fullPath);
            return new Dictionary<string, object>
            {
                { "path", fullPath },
                { "format", format },
                { "dwg_version", dwgVer.ToString() },
                { "bytes", info.Exists ? info.Length : 0 },
            };
        }
    }

    internal static class GuiDocumentOps
    {
        [MethodImpl(MethodImplOptions.NoInlining)]
        internal static Document AddDocument(DocumentCollection dm, string template)
        {
            return dm.Add(template);
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        internal static Document OpenDocument(DocumentCollection dm, string path, bool readOnly)
        {
            return dm.Open(path, readOnly);
        }
    }
}
