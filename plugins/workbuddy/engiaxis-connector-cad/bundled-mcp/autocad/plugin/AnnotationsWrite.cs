using System;
using System.Collections.Generic;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;

namespace CadAgentHub.AutoCAD
{
    internal static class AnnotationsWrite
    {
        internal static ObjectId FindTextStyle(Database db, Transaction tr, string styleName)
        {
            if (string.IsNullOrWhiteSpace(styleName)) return db.Textstyle;
            var tst = (TextStyleTable)tr.GetObject(db.TextStyleTableId, OpenMode.ForRead);
            if (tst.Has(styleName)) return tst[styleName];
            return db.Textstyle;
        }

        internal static ObjectId FindDimStyle(Database db, Transaction tr, string styleName)
        {
            if (string.IsNullOrWhiteSpace(styleName)) return db.Dimstyle;
            var dst = (DimStyleTable)tr.GetObject(db.DimStyleTableId, OpenMode.ForRead);
            if (dst.Has(styleName)) return dst[styleName];
            return db.Dimstyle;
        }

        internal static object DrawText(Dictionary<string, object> p)
        {
            var items = JsonArgs.List(p, "items");
            if (items.Count == 0) throw new ArgumentException("draw_text requires non-empty items[].");
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var defaultLayer = JsonArgs.OptStr(p, "default_layer", "5_TEXT");
            var created = new List<object>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, defaultLayer, 2, "Continuous", 0.25);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);

                    for (var i = 0; i < items.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(items[i], "items[" + i + "]");
                        var kind = JsonArgs.OptStr(spec, "kind", "text").ToLowerInvariant();
                        var text = JsonArgs.Str(spec, "text");
                        var pos = JsonArgs.Pt3(spec, "position");
                        var height = JsonArgs.NumOr(spec, "height", 3.5);
                        var rot = JsonArgs.DegToRad(JsonArgs.NumOr(spec, "rotation_deg", 0.0));
                        var styleId = FindTextStyle(db, tr, JsonArgs.OptStr(spec, "style", null));

                        Entity ent;
                        if (kind == "mtext")
                        {
                            var mt = new MText
                            {
                                Location = pos,
                                Contents = text,
                                TextHeight = height,
                                Rotation = rot,
                                TextStyleId = styleId,
                                Width = JsonArgs.NumOr(spec, "width", 0.0),
                                Attachment = ParseAttachment(JsonArgs.OptStr(spec, "attachment", "top_left")),
                            };
                            var lineSpacing = JsonArgs.OptNum(spec, "line_spacing");
                            if (lineSpacing.HasValue && lineSpacing.Value > 0)
                                mt.LineSpacingFactor = lineSpacing.Value;
                            if (JsonArgs.Bool(spec, "background_mask", false))
                            {
                                mt.BackgroundFill = true;
                                mt.UseBackgroundColor = true;
                            }
                            ent = mt;
                        }
                        else
                        {
                            var dt = new DBText
                            {
                                TextString = text,
                                Height = height,
                                Rotation = rot,
                                TextStyleId = styleId,
                                Position = pos,
                            };
                            var align = JsonArgs.OptStr(spec, "alignment", "left").ToLowerInvariant();
                            if (align == "center" || align == "middle_center")
                            {
                                dt.HorizontalMode = TextHorizontalMode.TextCenter;
                                dt.VerticalMode = align == "middle_center" ? TextVerticalMode.TextVerticalMid : TextVerticalMode.TextBase;
                                dt.AlignmentPoint = pos;
                                dt.AdjustAlignment(db);
                            }
                            else if (align == "right")
                            {
                                dt.HorizontalMode = TextHorizontalMode.TextRight;
                                dt.AlignmentPoint = pos;
                                dt.AdjustAlignment(db);
                            }
                            else if (align == "middle_left")
                            {
                                dt.VerticalMode = TextVerticalMode.TextVerticalMid;
                                dt.AlignmentPoint = pos;
                                dt.AdjustAlignment(db);
                            }
                            ent = dt;
                        }

                        DrawingCore.ApplyCommonProps(ent, db, tr, spec, defaultLayer);
                        DraftingWrite.AppendEntity(space, tr, ent);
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

        private static AttachmentPoint ParseAttachment(string raw)
        {
            switch (raw.Trim().ToLowerInvariant())
            {
                case "top_center": return AttachmentPoint.TopCenter;
                case "top_right": return AttachmentPoint.TopRight;
                case "middle_left": return AttachmentPoint.MiddleLeft;
                case "middle_center": return AttachmentPoint.MiddleCenter;
                case "middle_right": return AttachmentPoint.MiddleRight;
                case "bottom_left": return AttachmentPoint.BottomLeft;
                case "bottom_center": return AttachmentPoint.BottomCenter;
                case "bottom_right": return AttachmentPoint.BottomRight;
                default: return AttachmentPoint.TopLeft;
            }
        }

        internal static object DrawDimensions(Dictionary<string, object> p)
        {
            var items = JsonArgs.List(p, "dimensions");
            if (items.Count == 0) throw new ArgumentException("draw_dimensions requires non-empty dimensions[].");
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var defaultLayer = JsonArgs.OptStr(p, "default_layer", "3_DIM");
            var created = new List<object>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, defaultLayer, 3, "Continuous", 0.18);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);

                    for (var i = 0; i < items.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(items[i], "dimensions[" + i + "]");
                        var kind = JsonArgs.Str(spec, "kind").ToLowerInvariant();
                        var textOverride = JsonArgs.OptStr(spec, "text_override", string.Empty);
                        var dimStyleId = FindDimStyle(db, tr, JsonArgs.OptStr(spec, "dimstyle", null));
                        var scale = JsonArgs.OptNum(spec, "scale");
                        Dimension dim;

                        switch (kind)
                        {
                            case "aligned":
                            {
                                var p1 = JsonArgs.Pt3(spec, "point1");
                                var p2 = JsonArgs.Pt3(spec, "point2");
                                var dp = JsonArgs.Pt3(spec, "dim_line_point");
                                dim = new AlignedDimension(p1, p2, dp, textOverride, dimStyleId);
                                break;
                            }
                            case "linear":
                            case "rotated":
                            {
                                var p1 = JsonArgs.Pt3(spec, "point1");
                                var p2 = JsonArgs.Pt3(spec, "point2");
                                var dp = JsonArgs.Pt3(spec, "dim_line_point");
                                var orient = JsonArgs.OptStr(spec, "orientation", "horizontal").ToLowerInvariant();
                                var rotDeg = JsonArgs.OptNum(spec, "angle_deg");
                                var rotRad = rotDeg.HasValue
                                    ? JsonArgs.DegToRad(rotDeg.Value)
                                    : (orient == "vertical" ? Math.PI * 0.5 : 0.0);
                                dim = new RotatedDimension(rotRad, p1, p2, dp, textOverride, dimStyleId);
                                break;
                            }
                            case "radial":
                            {
                                var center = JsonArgs.Pt3(spec, "center");
                                var chord = JsonArgs.Pt3(spec, "chord_point");
                                var leaderLen = JsonArgs.NumOr(spec, "leader_length", 5.0);
                                dim = new RadialDimension(center, chord, leaderLen, textOverride, dimStyleId);
                                break;
                            }
                            case "diameter":
                            {
                                var chord = JsonArgs.Pt3(spec, "chord_point");
                                var farChord = JsonArgs.Pt3(spec, "far_chord_point");
                                var leaderLen = JsonArgs.NumOr(spec, "leader_length", 5.0);
                                dim = new DiametricDimension(chord, farChord, leaderLen, textOverride, dimStyleId);
                                break;
                            }
                            case "angular":
                            {
                                var vertex = JsonArgs.Pt3(spec, "vertex");
                                var p1 = JsonArgs.Pt3(spec, "point1");
                                var p2 = JsonArgs.Pt3(spec, "point2");
                                var arcPt = JsonArgs.Pt3(spec, "arc_point");
                                dim = new Point3AngularDimension(vertex, p1, p2, arcPt, textOverride, dimStyleId);
                                break;
                            }
                            case "ordinate":
                            {
                                var axis = JsonArgs.OptStr(spec, "axis", "x").ToLowerInvariant();
                                var useX = axis != "y";
                                var feat = JsonArgs.Pt3(spec, "feature_point");
                                var leaderEnd = JsonArgs.Pt3(spec, "leader_end_point");
                                dim = new OrdinateDimension(useX, feat, leaderEnd, textOverride, dimStyleId);
                                break;
                            }
                            case "arc_length":
                            {
                                var center = JsonArgs.Pt3(spec, "center");
                                var p1 = JsonArgs.Pt3(spec, "point1");
                                var p2 = JsonArgs.Pt3(spec, "point2");
                                var arcPt = JsonArgs.Pt3(spec, "arc_point");
                                dim = new ArcDimension(center, p1, p2, arcPt, textOverride, dimStyleId);
                                break;
                            }
                            default:
                                throw new ArgumentException("Unsupported dimension kind: " + kind);
                        }

                        if (scale.HasValue && scale.Value > 0) dim.Dimscale = scale.Value;
                        DrawingCore.ApplyCommonProps(dim, db, tr, spec, defaultLayer);
                        DraftingWrite.AppendEntity(space, tr, dim);
                        dim.RecomputeDimensionBlock(true);
                        created.Add(new Dictionary<string, object>
                        {
                            { "index", i },
                            { "handle", dim.Handle.ToString() },
                            { "kind", kind },
                            { "measurement", Math.Round(dim.Measurement, 4) },
                            { "layer", dim.Layer },
                        });
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "count", created.Count }, { "created", created } };
        }

        internal static object DrawLeaders(Dictionary<string, object> p)
        {
            var items = JsonArgs.List(p, "leaders");
            if (items.Count == 0) throw new ArgumentException("draw_leaders requires non-empty leaders[].");
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var defaultLayer = JsonArgs.OptStr(p, "default_layer", "5_TEXT");
            var created = new List<object>();

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, defaultLayer, 2, "Continuous", 0.25);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);

                    for (var i = 0; i < items.Count; i++)
                    {
                        var spec = JsonArgs.AsDict(items[i], "leaders[" + i + "]");
                        var kind = JsonArgs.OptStr(spec, "kind", "mleader").ToLowerInvariant();
                        var arrowPt = JsonArgs.Pt3(spec, "arrow_point");
                        var landingPt = JsonArgs.Pt3(spec, "landing_point");
                        var text = JsonArgs.Str(spec, "text");
                        var textHeight = JsonArgs.NumOr(spec, "text_height", 3.5);
                        var arrowSize = JsonArgs.NumOr(spec, "arrow_size", 2.5);

                        if (kind == "balloon")
                        {
                            var radius = JsonArgs.NumOr(spec, "balloon_radius", Math.Max(4.0, textHeight * 1.4));
                            var dir = landingPt - arrowPt;
                            var len = dir.Length;
                            var stopPt = len > radius ? landingPt - dir.GetNormal() * radius : arrowPt;
                            var ln = new Line(arrowPt, stopPt);
                            var circ = new Circle(landingPt, Vector3d.ZAxis, radius);
                            var lbl = new DBText
                            {
                                TextString = text,
                                Height = textHeight,
                                Position = landingPt,
                                HorizontalMode = TextHorizontalMode.TextCenter,
                                VerticalMode = TextVerticalMode.TextVerticalMid,
                                AlignmentPoint = landingPt,
                                TextStyleId = FindTextStyle(db, tr, JsonArgs.OptStr(spec, "style", null)),
                            };
                            lbl.AdjustAlignment(db);
                            foreach (var e in new Entity[] { ln, circ, lbl })
                            {
                                DrawingCore.ApplyCommonProps(e, db, tr, spec, defaultLayer);
                                DraftingWrite.AppendEntity(space, tr, e);
                            }
                            created.Add(new Dictionary<string, object>
                            {
                                { "index", i },
                                { "kind", "balloon" },
                                { "line_handle", ln.Handle.ToString() },
                                { "circle_handle", circ.Handle.ToString() },
                                { "text_handle", lbl.Handle.ToString() },
                            });
                        }
                        else
                        {
                            var ml = new MLeader();
                            ml.SetDatabaseDefaults();
                            ml.ContentType = ContentType.MTextContent;
                            var mt = new MText
                            {
                                Contents = text,
                                TextHeight = textHeight,
                                Location = landingPt,
                                TextStyleId = FindTextStyle(db, tr, JsonArgs.OptStr(spec, "style", null)),
                            };
                            ml.MText = mt;
                            ml.ArrowSize = arrowSize;
                            ml.TextHeight = textHeight;
                            ml.EnableLanding = true;
                            var ldIdx = ml.AddLeader();
                            var llIdx = ml.AddLeaderLine(ldIdx);
                            ml.AddFirstVertex(llIdx, arrowPt);
                            ml.AddLastVertex(llIdx, landingPt);
                            DrawingCore.ApplyCommonProps(ml, db, tr, spec, defaultLayer);
                            DraftingWrite.AppendEntity(space, tr, ml);
                            created.Add(new Dictionary<string, object>
                            {
                                { "index", i },
                                { "kind", "mleader" },
                                { "handle", ml.Handle.ToString() },
                                { "layer", ml.Layer },
                            });
                        }
                    }
                    tr.Commit();
                }
            }
            return new Dictionary<string, object> { { "count", created.Count }, { "created", created } };
        }

        internal static object DrawTable(Dictionary<string, object> p)
        {
            var position = JsonArgs.Pt3(p, "position");
            var title = JsonArgs.OptStr(p, "title", null);
            var headers = JsonArgs.StrList(p, "headers");
            var rowsRaw = JsonArgs.List(p, "rows");
            var colWidths = JsonArgs.DoubleList(p, "col_widths");
            var rowHeight = JsonArgs.NumOr(p, "row_height", 8.0);
            var headerHeight = JsonArgs.NumOr(p, "header_height", 10.0);
            var textHeight = JsonArgs.NumOr(p, "text_height", 3.5);
            var layer = JsonArgs.OptStr(p, "layer", "5_TEXT");
            var spaceName = JsonArgs.OptStr(p, "space", "model");
            var textStyleName = JsonArgs.OptStr(p, "text_style", null);

            var numCols = headers.Count;
            var rows = new List<List<string>>();
            for (var i = 0; i < rowsRaw.Count; i++)
            {
                var rList = JsonArgs.AsList(rowsRaw[i], "rows[" + i + "]");
                var row = new List<string>();
                foreach (var cell in rList) row.Add(cell == null ? string.Empty : Convert.ToString(cell));
                if (row.Count > numCols) numCols = row.Count;
                rows.Add(row);
            }
            if (numCols <= 0) throw new ArgumentException("draw_table requires headers[] or non-empty rows[].");

            var hasTitle = !string.IsNullOrEmpty(title);
            var hasHeaders = headers.Count > 0;
            var numRows = (hasTitle ? 1 : 0) + (hasHeaders ? 1 : 0) + rows.Count;

            var doc = DrawingCore.GetActiveDoc();
            using (doc.LockDocument())
            {
                var db = doc.Database;
                using (var tr = db.TransactionManager.StartTransaction())
                {
                    DrawingCore.EnsureLayer(db, tr, layer, 7, "Continuous", 0.25);
                    var space = DrawingCore.ResolveSpace(db, tr, spaceName, OpenMode.ForWrite);
                    var styleId = FindTextStyle(db, tr, textStyleName);

                    var tbl = new Table();
                    tbl.SetDatabaseDefaults();
                    tbl.TableStyle = db.Tablestyle;
                    tbl.Position = position;
                    tbl.SetSize(numRows, numCols);
                    tbl.Layer = layer;
                    DrawingCore.ApplyCommonProps(tbl, db, tr, p, layer);

                    for (var c = 0; c < numCols; c++)
                    {
                        var cw = c < colWidths.Count ? colWidths[c] : 30.0;
                        tbl.Columns[c].Width = Math.Max(5.0, cw);
                    }

                    var curRow = 0;
                    if (hasTitle)
                    {
                        tbl.Rows[curRow].Height = headerHeight * 1.15;
                        tbl.MergeCells(CellRange.Create(tbl, curRow, 0, curRow, numCols - 1));
                        var cell = tbl.Cells[curRow, 0];
                        cell.TextString = title;
                        cell.TextHeight = textHeight * 1.25;
                        cell.TextStyleId = styleId;
                        cell.Alignment = CellAlignment.MiddleCenter;
                        curRow++;
                    }
                    if (hasHeaders)
                    {
                        tbl.Rows[curRow].Height = headerHeight;
                        for (var c = 0; c < headers.Count; c++)
                        {
                            var cell = tbl.Cells[curRow, c];
                            cell.TextString = headers[c];
                            cell.TextHeight = textHeight;
                            cell.TextStyleId = styleId;
                            cell.Alignment = CellAlignment.MiddleCenter;
                        }
                        curRow++;
                    }
                    for (var r = 0; r < rows.Count; r++)
                    {
                        tbl.Rows[curRow].Height = rowHeight;
                        for (var c = 0; c < rows[r].Count; c++)
                        {
                            var cell = tbl.Cells[curRow, c];
                            cell.TextString = rows[r][c];
                            cell.TextHeight = textHeight;
                            cell.TextStyleId = styleId;
                            cell.Alignment = CellAlignment.MiddleCenter;
                        }
                        curRow++;
                    }

                    tbl.GenerateLayout();
                    DraftingWrite.AppendEntity(space, tr, tbl);
                    tr.Commit();

                    return new Dictionary<string, object>
                    {
                        { "handle", tbl.Handle.ToString() },
                        { "layer", tbl.Layer },
                        { "rows", numRows },
                        { "columns", numCols },
                    };
                }
            }
        }
    }
}
