using System;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.GraphicsInterface;

namespace CadAgentHub.AutoCAD
{
    internal static class StandardsAndBlocks
    {
        internal static List<object> ReadLayers(Database db, Transaction tr)
        {
            var outList = new List<object>();
            var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
            foreach (ObjectId id in lt)
            {
                var rec = (LayerTableRecord)tr.GetObject(id, OpenMode.ForRead);
                string ltName = "Continuous";
                try
                {
                    var ltr = (LinetypeTableRecord)tr.GetObject(rec.LinetypeObjectId, OpenMode.ForRead);
                    ltName = ltr.Name;
                }
                catch { }
                outList.Add(new Dictionary<string, object>
                {
                    { "name", rec.Name },
                    { "color", DrawingCore.ColorToString(rec.Color) },
                    { "linetype", ltName },
                    { "lineweight_mm", DrawingCore.LineWeightToMm(rec.LineWeight) },
                    { "is_off", rec.IsOff },
                    { "is_frozen", rec.IsFrozen },
                    { "is_locked", rec.IsLocked },
                    { "is_plottable", rec.IsPlottable },
                    { "is_current", id == db.Clayer },
                });
            }
            return outList;
        }

        internal static List<object> ReadTextStyles(Database db, Transaction tr)
        {
            var outList = new List<object>();
            var tst = (TextStyleTable)tr.GetObject(db.TextStyleTableId, OpenMode.ForRead);
            foreach (ObjectId id in tst)
            {
                var rec = (TextStyleTableRecord)tr.GetObject(id, OpenMode.ForRead);
                outList.Add(new Dictionary<string, object>
                {
                    { "name", rec.Name },
                    { "font_file", rec.FileName },
                    { "big_font", rec.BigFontFileName },
                    { "typeface", rec.Font.TypeFace },
                    { "height", Math.Round(rec.TextSize, 4) },
                    { "width_factor", Math.Round(rec.XScale, 4) },
                    { "is_current", id == db.Textstyle },
                });
            }
            return outList;
        }

        internal static List<object> ReadDimStyles(Database db, Transaction tr)
        {
            var outList = new List<object>();
            var dst = (DimStyleTable)tr.GetObject(db.DimStyleTableId, OpenMode.ForRead);
            foreach (ObjectId id in dst)
            {
                var rec = (DimStyleTableRecord)tr.GetObject(id, OpenMode.ForRead);
                outList.Add(new Dictionary<string, object>
                {
                    { "name", rec.Name },
                    { "dimtxt", Math.Round(rec.Dimtxt, 4) },
                    { "dimasz", Math.Round(rec.Dimasz, 4) },
                    { "dimscale", Math.Round(rec.Dimscale, 4) },
                    { "dimdec", rec.Dimdec },
                    { "is_current", id == db.Dimstyle },
                });
            }
            return outList;
        }

        internal static List<object> ReadBlocks(Database db, Transaction tr)
        {
            var instanceCounts = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
            foreach (ObjectId id in ms)
            {
                var br = tr.GetObject(id, OpenMode.ForRead) as BlockReference;
                if (br == null) continue;
                var name = InspectAndMeasure.GetEffectiveBlockName(br, tr);
                instanceCounts[name] = instanceCounts.TryGetValue(name, out var c) ? c + 1 : 1;
            }

            var outList = new List<object>();
            foreach (ObjectId bId in bt)
            {
                var btr = (BlockTableRecord)tr.GetObject(bId, OpenMode.ForRead);
                if (btr.IsLayout || btr.IsAnonymous) continue;
                var entCount = 0;
                var tags = new List<string>();
                foreach (ObjectId eid in btr)
                {
                    entCount++;
                    var att = tr.GetObject(eid, OpenMode.ForRead) as AttributeDefinition;
                    if (att != null && !att.Constant) tags.Add(att.Tag);
                }
                outList.Add(new Dictionary<string, object>
                {
                    { "name", btr.Name },
                    { "entity_count", entCount },
                    { "model_instances", instanceCounts.TryGetValue(btr.Name, out var ic) ? ic : 0 },
                    { "attribute_tags", tags },
                    { "is_dynamic", btr.IsDynamicBlock },
                    { "is_xref", btr.IsFromExternalReference },
                    { "xref_status", btr.IsFromExternalReference ? btr.XrefStatus.ToString() : "None" },
                });
            }
            return outList;
        }

        internal static object ManageLayers(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                if (action == "list")
                {
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                        return new Dictionary<string, object> { { "layers", ReadLayers(db, tr) } };
                }

                using (var tr = db.TransactionManager.StartTransaction())
                {
                    if (action == "create_or_update")
                    {
                        var layersRaw = JsonArgs.List(p, "layers");
                        var applied = new List<string>();
                        foreach (var item in layersRaw)
                        {
                            var spec = JsonArgs.AsDict(item, "layers[]");
                            var name = JsonArgs.Str(spec, "name");
                            var id = DrawingCore.EnsureLayer(
                                db, tr, name,
                                spec.ContainsKey("color") ? spec["color"] : null,
                                JsonArgs.OptStr(spec, "linetype", null),
                                JsonArgs.OptNum(spec, "lineweight"),
                                JsonArgs.Has(spec, "is_plottable") ? (bool?)JsonArgs.Bool(spec, "is_plottable", true) : null,
                                JsonArgs.Has(spec, "is_off") ? (bool?)JsonArgs.Bool(spec, "is_off", false) : null,
                                JsonArgs.Has(spec, "is_frozen") ? (bool?)JsonArgs.Bool(spec, "is_frozen", false) : null,
                                JsonArgs.Has(spec, "is_locked") ? (bool?)JsonArgs.Bool(spec, "is_locked", false) : null,
                                JsonArgs.OptStr(spec, "description", null));
                            if (JsonArgs.Bool(spec, "set_current", false)) db.Clayer = id;
                            applied.Add(name);
                        }
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "applied", applied } };
                    }
                    if (action == "set_current")
                    {
                        var name = JsonArgs.Str(p, "name");
                        var id = DrawingCore.EnsureLayer(db, tr, name);
                        db.Clayer = id;
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "current_layer", name } };
                    }
                    if (action == "delete")
                    {
                        var name = JsonArgs.Str(p, "name");
                        if (string.Equals(name, "0", StringComparison.OrdinalIgnoreCase))
                            throw new ArgumentException("Layer '0' cannot be deleted.");
                        var moveTo = JsonArgs.OptStr(p, "move_to_layer", null);
                        var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
                        if (!lt.Has(name)) return new Dictionary<string, object> { { "action", action }, { "deleted", false }, { "reason", "not_found" } };
                        var targetId = lt[name];
                        var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                        var ms = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                        var moved = 0;
                        foreach (ObjectId eid in ms)
                        {
                            var ent = tr.GetObject(eid, OpenMode.ForRead) as Entity;
                            if (ent == null || !string.Equals(ent.Layer, name, StringComparison.OrdinalIgnoreCase)) continue;
                            if (string.IsNullOrEmpty(moveTo))
                                throw new InvalidOperationException("Layer '" + name + "' still contains entities. Specify move_to_layer to reassign.");
                            DrawingCore.EnsureLayer(db, tr, moveTo);
                            ent.UpgradeOpen();
                            ent.Layer = moveTo;
                            moved++;
                        }
                        if (db.Clayer == targetId) db.Clayer = lt["0"];
                        var rec = (LayerTableRecord)tr.GetObject(targetId, OpenMode.ForWrite);
                        rec.Erase();
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "deleted", true }, { "moved_entities", moved } };
                    }
                    if (action == "apply_preset")
                    {
                        var preset = JsonArgs.Str(p, "preset").ToLowerInvariant();
                        var defs = GetLayerPreset(preset);
                        var names = new List<string>();
                        foreach (var def in defs)
                        {
                            DrawingCore.EnsureLayer(db, tr, def.Name, def.Color, def.Linetype, def.Lineweight, def.Plottable, false, false, false, def.Desc);
                            names.Add(def.Name);
                        }
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "preset", preset }, { "layers", names } };
                    }
                }
            }
            throw new ArgumentException("Unsupported manage_layers action: " + action);
        }

        private sealed class LayerDef
        {
            internal string Name;
            internal int Color;
            internal string Linetype;
            internal double Lineweight;
            internal bool Plottable;
            internal string Desc;
        }

        private static LayerDef[] GetLayerPreset(string preset)
        {
            if (preset == "gb_architectural")
            {
                return new[]
                {
                    new LayerDef { Name = "A-WALL", Color = 7, Linetype = "Continuous", Lineweight = 0.50, Plottable = true, Desc = "Walls" },
                    new LayerDef { Name = "A-WALL-PATT", Color = 8, Linetype = "Continuous", Lineweight = 0.13, Plottable = true, Desc = "Wall Hatch" },
                    new LayerDef { Name = "A-DOOR", Color = 2, Linetype = "Continuous", Lineweight = 0.25, Plottable = true, Desc = "Doors" },
                    new LayerDef { Name = "A-WIND", Color = 4, Linetype = "Continuous", Lineweight = 0.25, Plottable = true, Desc = "Windows" },
                    new LayerDef { Name = "A-AXIS", Color = 1, Linetype = "CENTER", Lineweight = 0.18, Plottable = true, Desc = "Grid Axis" },
                    new LayerDef { Name = "A-DIM", Color = 3, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Dimensions" },
                    new LayerDef { Name = "A-TEXT", Color = 2, Linetype = "Continuous", Lineweight = 0.25, Plottable = true, Desc = "Room Labels & Notes" },
                    new LayerDef { Name = "A-FURN", Color = 9, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Furniture" },
                    new LayerDef { Name = "A-AREA", Color = 6, Linetype = "DASHED", Lineweight = 0.18, Plottable = false, Desc = "Room Area Polylines" },
                    new LayerDef { Name = "A-TITLEBLOCK", Color = 7, Linetype = "Continuous", Lineweight = 0.35, Plottable = true, Desc = "Sheet Title Block" },
                };
            }
            if (preset == "iso_general")
            {
                return new[]
                {
                    new LayerDef { Name = "ISO-VISIBLE", Color = 7, Linetype = "Continuous", Lineweight = 0.50, Plottable = true, Desc = "Visible Edges" },
                    new LayerDef { Name = "ISO-HIDDEN", Color = 4, Linetype = "HIDDEN", Lineweight = 0.25, Plottable = true, Desc = "Hidden Edges" },
                    new LayerDef { Name = "ISO-CENTER", Color = 1, Linetype = "CENTER", Lineweight = 0.18, Plottable = true, Desc = "Centerlines" },
                    new LayerDef { Name = "ISO-DIM", Color = 3, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Dimensions" },
                    new LayerDef { Name = "ISO-HATCH", Color = 8, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Section Hatch" },
                    new LayerDef { Name = "ISO-TEXT", Color = 2, Linetype = "Continuous", Lineweight = 0.25, Plottable = true, Desc = "Annotations" },
                    new LayerDef { Name = "ISO-BORDER", Color = 7, Linetype = "Continuous", Lineweight = 0.35, Plottable = true, Desc = "Frame & Title Block" },
                };
            }
            // default: gb_mechanical
            return new[]
            {
                new LayerDef { Name = "0_OUTLINE", Color = 7, Linetype = "Continuous", Lineweight = 0.50, Plottable = true, Desc = "Visible Outline" },
                new LayerDef { Name = "1_HIDDEN", Color = 4, Linetype = "HIDDEN", Lineweight = 0.25, Plottable = true, Desc = "Hidden Lines" },
                new LayerDef { Name = "2_CENTER", Color = 1, Linetype = "CENTER", Lineweight = 0.18, Plottable = true, Desc = "Centerlines" },
                new LayerDef { Name = "3_DIM", Color = 3, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Dimensions" },
                new LayerDef { Name = "4_HATCH", Color = 8, Linetype = "Continuous", Lineweight = 0.18, Plottable = true, Desc = "Hatch" },
                new LayerDef { Name = "5_TEXT", Color = 2, Linetype = "Continuous", Lineweight = 0.25, Plottable = true, Desc = "Notes & Callouts" },
                new LayerDef { Name = "6_TITLEBLOCK", Color = 7, Linetype = "Continuous", Lineweight = 0.35, Plottable = true, Desc = "Title Block & Border" },
                new LayerDef { Name = "7_SECTION", Color = 6, Linetype = "PHANTOM", Lineweight = 0.50, Plottable = true, Desc = "Cutting Plane" },
            };
        }

        internal static object ManageStyles(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                if (action == "list_text_styles")
                {
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                        return new Dictionary<string, object> { { "text_styles", ReadTextStyles(db, tr) } };
                }
                if (action == "list_dim_styles")
                {
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                        return new Dictionary<string, object> { { "dim_styles", ReadDimStyles(db, tr) } };
                }
                if (action == "list_linetypes")
                {
                    var list = new List<string>();
                    using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                    {
                        var ltt = (LinetypeTable)tr.GetObject(db.LinetypeTableId, OpenMode.ForRead);
                        foreach (ObjectId id in ltt)
                        {
                            var rec = (LinetypeTableRecord)tr.GetObject(id, OpenMode.ForRead);
                            list.Add(rec.Name);
                        }
                    }
                    return new Dictionary<string, object> { { "linetypes", list } };
                }

                using (var tr = db.TransactionManager.StartTransaction())
                {
                    if (action == "load_linetypes")
                    {
                        var names = JsonArgs.StrList(p, "linetypes");
                        var loaded = new List<string>();
                        foreach (var n in names)
                        {
                            DrawingCore.EnsureLinetype(db, tr, n);
                            loaded.Add(n);
                        }
                        tr.Commit();
                        return new Dictionary<string, object> { { "loaded", loaded } };
                    }
                    if (action == "upsert_text_style")
                    {
                        var name = JsonArgs.Str(p, "name");
                        var tst = (TextStyleTable)tr.GetObject(db.TextStyleTableId, OpenMode.ForRead);
                        TextStyleTableRecord rec;
                        ObjectId id;
                        if (tst.Has(name))
                        {
                            id = tst[name];
                            rec = (TextStyleTableRecord)tr.GetObject(id, OpenMode.ForWrite);
                        }
                        else
                        {
                            tst.UpgradeOpen();
                            rec = new TextStyleTableRecord { Name = name };
                            id = tst.Add(rec);
                            tr.AddNewlyCreatedDBObject(rec, true);
                        }
                        var typeface = JsonArgs.OptStr(p, "typeface", null);
                        var fontFile = JsonArgs.OptStr(p, "font_file", null);
                        var bigFont = JsonArgs.OptStr(p, "big_font", null);
                        if (!string.IsNullOrEmpty(typeface))
                        {
                            rec.Font = new FontDescriptor(typeface, false, false, 0, 0);
                        }
                        else if (!string.IsNullOrEmpty(fontFile))
                        {
                            rec.FileName = fontFile;
                            if (!string.IsNullOrEmpty(bigFont)) rec.BigFontFileName = bigFont;
                        }
                        var height = JsonArgs.OptNum(p, "height");
                        if (height.HasValue && height.Value >= 0) rec.TextSize = height.Value;
                        var wf = JsonArgs.OptNum(p, "width_factor");
                        if (wf.HasValue && wf.Value > 0) rec.XScale = wf.Value;
                        if (JsonArgs.Bool(p, "set_current", false)) db.Textstyle = id;
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "name", name } };
                    }
                    if (action == "upsert_dim_style")
                    {
                        var name = JsonArgs.Str(p, "name");
                        var dst = (DimStyleTable)tr.GetObject(db.DimStyleTableId, OpenMode.ForRead);
                        DimStyleTableRecord rec;
                        ObjectId id;
                        if (dst.Has(name))
                        {
                            id = dst[name];
                            rec = (DimStyleTableRecord)tr.GetObject(id, OpenMode.ForWrite);
                        }
                        else
                        {
                            dst.UpgradeOpen();
                            rec = new DimStyleTableRecord { Name = name };
                            id = dst.Add(rec);
                            tr.AddNewlyCreatedDBObject(rec, true);
                        }
                        if (JsonArgs.Has(p, "dimtxt")) rec.Dimtxt = JsonArgs.Num(p, "dimtxt");
                        if (JsonArgs.Has(p, "dimasz")) rec.Dimasz = JsonArgs.Num(p, "dimasz");
                        if (JsonArgs.Has(p, "dimscale")) rec.Dimscale = JsonArgs.Num(p, "dimscale");
                        if (JsonArgs.Has(p, "dimdec")) rec.Dimdec = JsonArgs.Int(p, "dimdec");
                        if (JsonArgs.Has(p, "dimexo")) rec.Dimexo = JsonArgs.Num(p, "dimexo");
                        if (JsonArgs.Has(p, "dimexe")) rec.Dimexe = JsonArgs.Num(p, "dimexe");
                        if (JsonArgs.Has(p, "dimtad")) rec.Dimtad = JsonArgs.Int(p, "dimtad");
                        var tsName = JsonArgs.OptStr(p, "text_style", null);
                        if (!string.IsNullOrEmpty(tsName))
                            rec.Dimtxsty = AnnotationsWrite.FindTextStyle(db, tr, tsName);
                        if (JsonArgs.Bool(p, "set_current", false))
                        {
                            db.Dimstyle = id;
                            db.SetDimstyleData(rec);
                        }
                        tr.Commit();
                        return new Dictionary<string, object> { { "action", action }, { "name", name } };
                    }
                }
            }
            throw new ArgumentException("Unsupported manage_styles action: " + action);
        }

        internal static object StandardizeLayers(Dictionary<string, object> p)
        {
            var layerMap = JsonArgs.OptDict(p, "layer_map") ?? new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
            var typeMap = JsonArgs.OptDict(p, "type_to_layer") ?? new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
            var resetByLayer = JsonArgs.Bool(p, "reset_bylayer", true);
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var remapped = 0;

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                    foreach (ObjectId oid in space)
                    {
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        string target = null;
                        foreach (var kv in typeMap)
                        {
                            if (string.Equals(kv.Key, ent.GetType().Name, StringComparison.OrdinalIgnoreCase)
                                || (ent is Dimension && string.Equals(kv.Key, "Dimension", StringComparison.OrdinalIgnoreCase))
                                || (ent is DBText && string.Equals(kv.Key, "Text", StringComparison.OrdinalIgnoreCase))
                                || (ent is MText && string.Equals(kv.Key, "Text", StringComparison.OrdinalIgnoreCase)))
                            {
                                target = Convert.ToString(kv.Value);
                                break;
                            }
                        }
                        if (target == null)
                        {
                            foreach (var kv in layerMap)
                            {
                                if (string.Equals(kv.Key, ent.Layer, StringComparison.OrdinalIgnoreCase))
                                {
                                    target = Convert.ToString(kv.Value);
                                    break;
                                }
                            }
                        }
                        if (!string.IsNullOrEmpty(target) && !string.Equals(target, ent.Layer, StringComparison.Ordinal))
                        {
                            DrawingCore.EnsureLayer(db, tr, target);
                            ent.UpgradeOpen();
                            ent.Layer = target;
                            if (resetByLayer)
                            {
                                ent.ColorIndex = 256;
                                ent.Linetype = "ByLayer";
                                ent.LineWeight = LineWeight.ByLayer;
                            }
                            remapped++;
                        }
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "remapped_count", remapped } };
        }

        internal static object ListBlocks(Dictionary<string, object> p)
        {
            var doc = DrawingCore.GetActiveDoc();
            var db = doc.Database;
            using (var tr = db.TransactionManager.StartOpenCloseTransaction())
                return new Dictionary<string, object> { { "blocks", ReadBlocks(db, tr) } };
        }

        internal static object CreateBlock(Dictionary<string, object> p)
        {
            var name = JsonArgs.Str(p, "name");
            var basePt = JsonArgs.OptPt3(p, "base_point") ?? Point3d.Origin;
            var overwrite = JsonArgs.Bool(p, "overwrite", true);
            var sourceHandles = JsonArgs.StrList(p, "source_handles");
            var entitiesSpec = JsonArgs.List(p, "entities");
            var attrsSpec = JsonArgs.List(p, "attributes");

            if (sourceHandles.Count == 0 && entitiesSpec.Count == 0 && attrsSpec.Count == 0)
                throw new ArgumentException("create_block requires source_handles[], entities[], or attributes[].");

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForWrite);
                    BlockTableRecord btr;
                    if (bt.Has(name))
                    {
                        if (!overwrite) throw new InvalidOperationException("Block already exists: " + name);
                        btr = (BlockTableRecord)tr.GetObject(bt[name], OpenMode.ForWrite);
                        var toErase = new List<ObjectId>();
                        foreach (ObjectId eid in btr) toErase.Add(eid);
                        foreach (var eid in toErase)
                        {
                            var old = tr.GetObject(eid, OpenMode.ForWrite);
                            old.Erase();
                        }
                    }
                    else
                    {
                        btr = new BlockTableRecord { Name = name, Origin = Point3d.Origin };
                        bt.Add(btr);
                        tr.AddNewlyCreatedDBObject(btr, true);
                    }

                    var shift = Matrix3d.Displacement(Point3d.Origin - basePt);
                    var entCount = 0;
                    foreach (var h in sourceHandles)
                    {
                        var oid = DrawingCore.TryGetObjectId(db, h);
                        if (oid.IsNull) continue;
                        var ent = tr.GetObject(oid, OpenMode.ForRead) as Entity;
                        if (ent == null) continue;
                        var clone = (Entity)ent.Clone();
                        clone.TransformBy(shift);
                        DraftingWrite.AppendEntity(btr, tr, clone);
                        entCount++;
                    }
                    for (var i = 0; i < entitiesSpec.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(entitiesSpec[i], "entities[" + i + "]");
                        var ent = DraftingWrite.BuildEntityFromSpec(spec, db, tr);
                        if (basePt != Point3d.Origin) ent.TransformBy(shift);
                        DraftingWrite.AppendEntity(btr, tr, ent);
                        entCount++;
                    }
                    var attrTags = new List<string>();
                    for (var i = 0; i < attrsSpec.Count; i++)
                    {
                        var aspec = JsonArgs.AsDict(attrsSpec[i], "attributes[" + i + "]");
                        var tag = JsonArgs.Str(aspec, "tag");
                        var prompt = JsonArgs.OptStr(aspec, "prompt", tag);
                        var defVal = JsonArgs.OptStr(aspec, "default_value", string.Empty);
                        var pos = JsonArgs.OptPt3(aspec, "position") ?? Point3d.Origin;
                        var h = JsonArgs.NumOr(aspec, "height", 2.5);
                        var ad = new AttributeDefinition(pos, defVal, tag, prompt, AnnotationsWrite.FindTextStyle(db, tr, JsonArgs.OptStr(aspec, "style", null)))
                        {
                            Height = h,
                        };
                        DrawingCore.ApplyCommonProps(ad, db, tr, aspec);
                        DraftingWrite.AppendEntity(btr, tr, ad);
                        attrTags.Add(tag);
                    }
                    tr.Commit();
                    return new Dictionary<string, object>
                    {
                        { "name", name },
                        { "entity_count", entCount },
                        { "attribute_tags", attrTags },
                    };
                }
            }
        }

        internal static object InsertBlock(Dictionary<string, object> p)
        {
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var inserts = JsonArgs.List(p, "insertions");
            if (inserts.Count == 0 && JsonArgs.Has(p, "block_name"))
                inserts.Add(p);
            if (inserts.Count == 0)
                throw new ArgumentException("insert_block requires block_name+position or insertions[].");

            var created = new List<object>();
            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);

                    for (var i = 0; i < inserts.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(inserts[i], "insertions[" + i + "]");
                        var bname = JsonArgs.Str(spec, "block_name");
                        if (!bt.Has(bname)) throw new ArgumentException("Block definition not found: " + bname);
                        var btrId = bt[bname];
                        var btr = (BlockTableRecord)tr.GetObject(btrId, OpenMode.ForRead);
                        var pos = JsonArgs.Pt3(spec, "position");
                        var scale = JsonArgs.NumOr(spec, "scale", 1.0);
                        var sx = JsonArgs.NumOr(spec, "scale_x", scale);
                        var sy = JsonArgs.NumOr(spec, "scale_y", scale);
                        var sz = JsonArgs.NumOr(spec, "scale_z", scale);
                        var rot = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "rotation_deg", 0.0));

                        var br = new BlockReference(pos, btrId)
                        {
                            ScaleFactors = new Scale3d(sx, sy, sz),
                            Rotation = rot,
                        };
                        DrawingCore.ApplyCommonProps(br, db, tr, spec);
                        DraftingWrite.AppendEntity(space, tr, br);

                        var attrValues = JsonArgs.OptDict(spec, "attributes") ?? new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
                        var appliedAttrs = new Dictionary<string, string>(StringComparer.Ordinal);
                        if (btr.HasAttributeDefinitions)
                        {
                            foreach (ObjectId eid in btr)
                            {
                                var ad = tr.GetObject(eid, OpenMode.ForRead) as AttributeDefinition;
                                if (ad == null || ad.Constant) continue;
                                var ar = new AttributeReference();
                                ar.SetAttributeFromBlock(ad, br.BlockTransform);
                                var val = ad.TextString;
                                foreach (var kv in attrValues)
                                {
                                    if (string.Equals(kv.Key, ad.Tag, StringComparison.OrdinalIgnoreCase))
                                    {
                                        val = kv.Value == null ? string.Empty : Convert.ToString(kv.Value);
                                        break;
                                    }
                                }
                                ar.TextString = val;
                                br.AttributeCollection.AppendAttribute(ar);
                                tr.AddNewlyCreatedDBObject(ar, true);
                                appliedAttrs[ad.Tag] = val;
                            }
                        }

                        created.Add(new Dictionary<string, object>
                        {
                            { "handle", br.Handle.ToString() },
                            { "block_name", bname },
                            { "layer", br.Layer },
                            { "attributes", appliedAttrs },
                        });
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "count", created.Count }, { "inserted", created } };
        }

        internal static object ManageAttributes(Dictionary<string, object> p)
        {
            var action = JsonArgs.Str(p, "action").ToLowerInvariant();
            var handles = new HashSet<string>(JsonArgs.StrList(p, "handles"), StringComparer.OrdinalIgnoreCase);
            var blockFilter = JsonArgs.OptStr(p, "block_name", null);
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var updates = JsonArgs.OptDict(p, "values");

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForRead);
                    var items = new List<object>();
                    var updatedFields = 0;

                    foreach (ObjectId oid in space)
                    {
                        var br = tr.GetObject(oid, OpenMode.ForRead) as BlockReference;
                        if (br == null) continue;
                        if (handles.Count > 0 && !handles.Contains(br.Handle.ToString())) continue;
                        var bname = InspectAndMeasure.GetEffectiveBlockName(br, tr);
                        if (!string.IsNullOrEmpty(blockFilter) && !string.Equals(bname, blockFilter, StringComparison.OrdinalIgnoreCase)) continue;

                        var attrs = new Dictionary<string, string>(StringComparer.Ordinal);
                        foreach (ObjectId attId in br.AttributeCollection)
                        {
                            var ar = tr.GetObject(attId, action == "update" ? OpenMode.ForWrite : OpenMode.ForRead) as AttributeReference;
                            if (ar == null) continue;
                            if (action == "update" && updates != null)
                            {
                                foreach (var kv in updates)
                                {
                                    if (string.Equals(kv.Key, ar.Tag, StringComparison.OrdinalIgnoreCase))
                                    {
                                        ar.TextString = kv.Value == null ? string.Empty : Convert.ToString(kv.Value);
                                        updatedFields++;
                                        break;
                                    }
                                }
                            }
                            attrs[ar.Tag] = ar.TextString;
                        }
                        items.Add(new Dictionary<string, object>
                        {
                            { "handle", br.Handle.ToString() },
                            { "block_name", bname },
                            { "position", InspectAndMeasure.Pt(br.Position) },
                            { "attributes", attrs },
                        });
                    }
                    if (action == "update") tr.Commit();
                    return new Dictionary<string, object>
                    {
                        { "action", action },
                        { "matched_blocks", items.Count },
                        { "updated_fields", updatedFields },
                        { "blocks", items },
                    };
                }
            }
        }
    }
}
