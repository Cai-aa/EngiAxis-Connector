using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using Autodesk.AutoCAD.Geometry;
#if NETFRAMEWORK
using System.Web.Script.Serialization;
#else
using System.Text.Json;
#endif

namespace CadAgentHub.AutoCAD
{
    internal sealed class WireJson
    {
        internal const int MaxJsonLength = 16 * 1024 * 1024;
        private const int DepthLimit = 32;

#if NETFRAMEWORK
        private readonly JavaScriptSerializer serializer =
            new JavaScriptSerializer { MaxJsonLength = MaxJsonLength, RecursionLimit = DepthLimit };

        internal object Parse(string message)
        {
            return serializer.DeserializeObject(message);
        }

        internal string Serialize(object response)
        {
            return serializer.Serialize(response);
        }
#else
        internal object Parse(string message)
        {
            try
            {
                using (var document = JsonDocument.Parse(message, new JsonDocumentOptions { MaxDepth = DepthLimit }))
                {
                    return ConvertValue(document.RootElement);
                }
            }
            catch (JsonException error)
            {
                throw new InvalidOperationException("Invalid JSON request.", error);
            }
        }

        internal string Serialize(object response)
        {
            return JsonSerializer.Serialize(response);
        }

        private static object ConvertValue(JsonElement element)
        {
            switch (element.ValueKind)
            {
                case JsonValueKind.Object:
                    var values = new Dictionary<string, object>(StringComparer.Ordinal);
                    foreach (var property in element.EnumerateObject())
                        values[property.Name] = ConvertValue(property.Value);
                    return values;
                case JsonValueKind.Array:
                    var list = new List<object>();
                    foreach (var item in element.EnumerateArray())
                        list.Add(ConvertValue(item));
                    return list.ToArray();
                case JsonValueKind.String:
                    return element.GetString();
                case JsonValueKind.Number:
                    if (element.TryGetInt32(out var integer)) return integer;
                    if (element.TryGetInt64(out var largeInteger)) return largeInteger;
                    if (element.TryGetDecimal(out var precise)) return precise;
                    return element.GetDouble();
                case JsonValueKind.True:
                    return true;
                case JsonValueKind.False:
                    return false;
                default:
                    return null;
            }
        }
#endif
    }

    internal static class JsonArgs
    {
        internal static bool Has(IDictionary<string, object> p, string key)
        {
            return p != null && p.ContainsKey(key) && p[key] != null;
        }

        internal static Dictionary<string, object> Dict(IDictionary<string, object> p, string key)
        {
            var result = OptDict(p, key);
            if (result == null)
                throw new ArgumentException("Missing required object parameter: " + key);
            return result;
        }

        internal static Dictionary<string, object> OptDict(IDictionary<string, object> p, string key)
        {
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return null;
            if (raw is Dictionary<string, object> dict)
                return dict;
            if (raw is IDictionary<string, object> genericDict)
                return new Dictionary<string, object>(genericDict, StringComparer.Ordinal);
            if (raw is IDictionary nonGeneric)
            {
                var copy = new Dictionary<string, object>(StringComparer.Ordinal);
                foreach (DictionaryEntry entry in nonGeneric)
                    copy[Convert.ToString(entry.Key, CultureInfo.InvariantCulture)] = entry.Value;
                return copy;
            }
            throw new ArgumentException("Parameter '" + key + "' must be a JSON object.");
        }

        internal static string Str(IDictionary<string, object> p, string key)
        {
            var value = OptStr(p, key, null);
            if (string.IsNullOrEmpty(value))
                throw new ArgumentException("Missing required string parameter: " + key);
            return value;
        }

        internal static string OptStr(IDictionary<string, object> p, string key, string defaultValue = null)
        {
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return defaultValue;
            return Convert.ToString(raw, CultureInfo.InvariantCulture);
        }

        internal static double Num(IDictionary<string, object> p, string key)
        {
            var value = OptNum(p, key);
            if (!value.HasValue)
                throw new ArgumentException("Missing required numeric parameter: " + key);
            return value.Value;
        }

        internal static double? OptNum(IDictionary<string, object> p, string key)
        {
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return null;
            double value;
            if (raw is double d) value = d;
            else if (raw is int i) value = i;
            else if (raw is long l) value = l;
            else if (raw is decimal m) value = (double)m;
            else if (raw is float f) value = f;
            else if (raw is string s && double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed))
                value = parsed;
            else
                throw new ArgumentException("Parameter '" + key + "' must be a finite number.");
            if (double.IsNaN(value) || double.IsInfinity(value))
                throw new ArgumentException("Parameter '" + key + "' must be finite.");
            return value;
        }

        internal static double NumOr(IDictionary<string, object> p, string key, double fallback)
        {
            var v = OptNum(p, key);
            return v.HasValue ? v.Value : fallback;
        }

        internal static int Int(IDictionary<string, object> p, string key)
        {
            var v = OptInt(p, key);
            if (!v.HasValue)
                throw new ArgumentException("Missing required integer parameter: " + key);
            return v.Value;
        }

        internal static int? OptInt(IDictionary<string, object> p, string key)
        {
            var n = OptNum(p, key);
            if (!n.HasValue) return null;
            return (int)Math.Round(n.Value, MidpointRounding.AwayFromZero);
        }

        internal static int IntOr(IDictionary<string, object> p, string key, int fallback)
        {
            var v = OptInt(p, key);
            return v.HasValue ? v.Value : fallback;
        }

        internal static bool Bool(IDictionary<string, object> p, string key, bool fallback = false)
        {
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return fallback;
            if (raw is bool b) return b;
            if (raw is string s)
            {
                if (bool.TryParse(s, out var parsed)) return parsed;
            }
            throw new ArgumentException("Parameter '" + key + "' must be a boolean.");
        }

        internal static List<object> List(IDictionary<string, object> p, string key)
        {
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return new List<object>();
            return AsList(raw, key);
        }

        internal static List<object> AsList(object raw, string key)
        {
            var result = new List<object>();
            if (raw == null) return result;
            if (raw is string)
                throw new ArgumentException("Parameter '" + key + "' must be an array.");
            if (raw is IEnumerable enumerable)
            {
                foreach (var item in enumerable)
                    result.Add(item);
                return result;
            }
            throw new ArgumentException("Parameter '" + key + "' must be an array.");
        }

        internal static Dictionary<string, object> AsDict(object raw, string context)
        {
            if (raw is Dictionary<string, object> dict) return dict;
            if (raw is IDictionary<string, object> gdict)
                return new Dictionary<string, object>(gdict, StringComparer.Ordinal);
            if (raw is IDictionary ng)
            {
                var copy = new Dictionary<string, object>(StringComparer.Ordinal);
                foreach (DictionaryEntry e in ng)
                    copy[Convert.ToString(e.Key, CultureInfo.InvariantCulture)] = e.Value;
                return copy;
            }
            throw new ArgumentException("Expected JSON object for " + context);
        }

        internal static List<string> StrList(IDictionary<string, object> p, string key)
        {
            var result = new List<string>();
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return result;
            foreach (var item in AsList(raw, key))
            {
                if (item != null)
                {
                    var s = Convert.ToString(item, CultureInfo.InvariantCulture);
                    if (!string.IsNullOrEmpty(s)) result.Add(s);
                }
            }
            return result;
        }

        internal static List<double> DoubleList(IDictionary<string, object> p, string key)
        {
            var result = new List<double>();
            if (p == null || !p.TryGetValue(key, out var raw) || raw == null)
                return result;
            foreach (var item in AsList(raw, key))
                result.Add(ToDouble(item, key));
            return result;
        }

        internal static double ToDouble(object raw, string context)
        {
            if (raw == null) throw new ArgumentException("Expected number for " + context);
            double value;
            if (raw is double d) value = d;
            else if (raw is int i) value = i;
            else if (raw is long l) value = l;
            else if (raw is decimal m) value = (double)m;
            else if (raw is float f) value = f;
            else if (raw is string s && double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed))
                value = parsed;
            else
                throw new ArgumentException("Expected finite number for " + context);
            if (double.IsNaN(value) || double.IsInfinity(value))
                throw new ArgumentException("Expected finite number for " + context);
            return value;
        }

        internal static Point2d Pt2(IDictionary<string, object> p, string key)
        {
            if (!Has(p, key))
                throw new ArgumentException("Missing required 2D point parameter: " + key);
            return ToPt2(p[key], key);
        }

        internal static Point2d? OptPt2(IDictionary<string, object> p, string key)
        {
            if (!Has(p, key)) return null;
            return ToPt2(p[key], key);
        }

        internal static Point2d ToPt2(object raw, string context)
        {
            var items = AsList(raw, context);
            if (items.Count < 2)
                throw new ArgumentException("Point '" + context + "' must have at least 2 coordinates [x, y].");
            return new Point2d(ToDouble(items[0], context + "[0]"), ToDouble(items[1], context + "[1]"));
        }

        internal static Point3d Pt3(IDictionary<string, object> p, string key)
        {
            if (!Has(p, key))
                throw new ArgumentException("Missing required point parameter: " + key);
            return ToPt3(p[key], key);
        }

        internal static Point3d? OptPt3(IDictionary<string, object> p, string key)
        {
            if (!Has(p, key)) return null;
            return ToPt3(p[key], key);
        }

        internal static Point3d ToPt3(object raw, string context)
        {
            var items = AsList(raw, context);
            if (items.Count < 2)
                throw new ArgumentException("Point '" + context + "' must have 2 or 3 coordinates [x, y, z?].");
            var x = ToDouble(items[0], context + "[0]");
            var y = ToDouble(items[1], context + "[1]");
            var z = items.Count >= 3 ? ToDouble(items[2], context + "[2]") : 0.0;
            return new Point3d(x, y, z);
        }

        internal static List<Point2d> Pt2List(IDictionary<string, object> p, string key)
        {
            var outList = new List<Point2d>();
            if (!Has(p, key)) return outList;
            var items = AsList(p[key], key);
            for (var i = 0; i < items.Count; i++)
                outList.Add(ToPt2(items[i], key + "[" + i + "]"));
            return outList;
        }

        internal static List<Point3d> Pt3List(IDictionary<string, object> p, string key)
        {
            var outList = new List<Point3d>();
            if (!Has(p, key)) return outList;
            var items = AsList(p[key], key);
            for (var i = 0; i < items.Count; i++)
                outList.Add(ToPt3(items[i], key + "[" + i + "]"));
            return outList;
        }

        internal static double DegToRad(double degrees)
        {
            return degrees * Math.PI / 180.0;
        }

        internal static double RadToDeg(double radians)
        {
            return radians * 180.0 / Math.PI;
        }
    }
}
