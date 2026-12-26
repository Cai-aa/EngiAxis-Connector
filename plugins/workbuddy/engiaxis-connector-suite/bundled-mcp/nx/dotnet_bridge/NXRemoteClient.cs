using System;
using System.IO;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.Remoting;
using System.Text;

public class NXRemoteClient
{
    // Force the NXOpen.Utilities exception assembly into the client AppDomain so
    // SOAP remoting can deserialize NX exceptions raised by Session.Execute.
    private static readonly Type NXExceptionType = typeof(NXOpen.NXException);

    private static string GetArgument(string[] args, string name, string fallback)
    {
        for (int i = 0; i + 1 < args.Length; ++i)
        {
            if (String.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
            {
                return args[i + 1];
            }
        }
        return fallback;
    }

    private static bool HasFlag(string[] args, string name)
    {
        for (int i = 0; i < args.Length; ++i)
        {
            if (String.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }
        return false;
    }

    private static string DefaultNXOpenPath()
    {
        string root = Environment.GetEnvironmentVariable("UGII_BASE_DIR");
        if (String.IsNullOrEmpty(root))
        {
            throw new InvalidOperationException("UGII_BASE_DIR is not set; pass --nxopen explicitly");
        }
        return Path.Combine(root, "NXBIN", "managed", "NXOpen.dll");
    }

    private static string JsonEscape(string value)
    {
        if (value == null) return "";
        StringBuilder sb = new StringBuilder(value.Length + 16);
        for (int i = 0; i < value.Length; ++i)
        {
            char c = value[i];
            switch (c)
            {
                case '\\': sb.Append("\\\\"); break;
                case '"': sb.Append("\\\""); break;
                case '\b': sb.Append("\\b"); break;
                case '\f': sb.Append("\\f"); break;
                case '\n': sb.Append("\\n"); break;
                case '\r': sb.Append("\\r"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < 0x20)
                    {
                        sb.AppendFormat("\\u{0:x4}", (int)c);
                    }
                    else
                    {
                        sb.Append(c);
                    }
                    break;
            }
        }
        return sb.ToString();
    }

    private static string ExtractRequestId(string json)
    {
        if (String.IsNullOrEmpty(json)) return null;
        int idx = json.IndexOf("\"id\"", StringComparison.Ordinal);
        if (idx < 0) return null;
        int colon = json.IndexOf(':', idx + 4);
        if (colon < 0) return null;
        int p = colon + 1;
        while (p < json.Length && Char.IsWhiteSpace(json[p])) ++p;
        if (p >= json.Length || json[p] != '"') return null;
        ++p;
        StringBuilder sb = new StringBuilder();
        bool escaped = false;
        while (p < json.Length)
        {
            char c = json[p++];
            if (escaped)
            {
                sb.Append(c);
                escaped = false;
                continue;
            }
            if (c == '\\')
            {
                escaped = true;
                continue;
            }
            if (c == '"')
            {
                return sb.ToString();
            }
            sb.Append(c);
        }
        return null;
    }

    private static bool IsTransportException(Exception ex)
    {
        for (Exception cur = ex; cur != null; cur = cur.InnerException)
        {
            if (cur is SocketException || cur is RemotingException || cur is IOException)
            {
                return true;
            }
        }
        return false;
    }

    private static string FormatErrorEnvelope(string requestId, Exception actual, bool transportError)
    {
        string idJson = requestId != null ? ("\"" + JsonEscape(requestId) + "\"") : "null";
        string typeName = actual != null ? actual.GetType().FullName : "System.Exception";
        string message = actual != null ? actual.Message : "Unknown NX remoting error";
        return "{\"id\":" + idJson
            + ",\"ok\":false"
            + ",\"transport_error\":" + (transportError ? "true" : "false")
            + ",\"error\":{\"type\":\"" + JsonEscape(typeName)
            + "\",\"message\":\"" + JsonEscape(message) + "\"}}";
    }

    private static string InvokeSingle(
        object session,
        MethodInfo execute,
        string fullOperationsPath,
        string className,
        string methodName,
        string requestJson
    )
    {
        object response = execute.Invoke(
            session,
            new object[] {
                fullOperationsPath,
                className,
                methodName,
                new object[] { requestJson }
            }
        );
        if (!(response is string))
        {
            throw new InvalidOperationException(
                "NX operation returned " + (response == null ? "null" : response.GetType().FullName)
            );
        }
        return (string)response;
    }

    public static int Main(string[] args)
    {
        Console.InputEncoding = Encoding.UTF8;
        Console.OutputEncoding = new UTF8Encoding(false);
        try
        {
            string url = GetArgument(
                args,
                "--url",
                "http://127.0.0.1:48161/NXOpenSession"
            );
            string nxOpenPath = GetArgument(args, "--nxopen", null);
            if (String.IsNullOrEmpty(nxOpenPath))
            {
                nxOpenPath = DefaultNXOpenPath();
            }
            string operationsPath = GetArgument(args, "--ops", null);
            if (String.IsNullOrEmpty(operationsPath))
            {
                throw new ArgumentException("--ops must point to nx_remote_ops.py");
            }
            string fullOperationsPath = Path.GetFullPath(operationsPath);
            string className = GetArgument(args, "--class", null);
            string methodName = GetArgument(args, "--method", "handle");
            bool serveStdio = HasFlag(args, "--serve-stdio");

            Assembly nxOpen = Assembly.LoadFrom(nxOpenPath);
            string nxUtilitiesPath = Path.Combine(
                Path.GetDirectoryName(nxOpenPath), "NXOpen.Utilities.dll"
            );
            if (File.Exists(nxUtilitiesPath))
            {
                Assembly.LoadFrom(nxUtilitiesPath);
            }
            Type sessionType = nxOpen.GetType("NXOpen.Session", true);
            object session = Activator.GetObject(sessionType, url);
            MethodInfo execute = sessionType.GetMethod(
                "Execute",
                new Type[] { typeof(string), typeof(string), typeof(string), typeof(object[]) }
            );
            if (execute == null)
            {
                throw new MissingMethodException("NXOpen.Session.Execute was not found");
            }

            if (serveStdio)
            {
                string line;
                while ((line = Console.In.ReadLine()) != null)
                {
                    string trimmed = line.Trim();
                    if (trimmed.Length == 0)
                    {
                        continue;
                    }
                    string reqId = ExtractRequestId(trimmed);
                    try
                    {
                        string resp = InvokeSingle(session, execute, fullOperationsPath, className, methodName, trimmed);
                        string singleLine = resp.Replace("\r", "").Replace("\n", "");
                        Console.Out.WriteLine(singleLine);
                        Console.Out.Flush();
                    }
                    catch (TargetInvocationException ex)
                    {
                        Exception actual = ex.InnerException ?? ex;
                        bool transportErr = IsTransportException(actual);
                        if (transportErr)
                        {
                            try { session = Activator.GetObject(sessionType, url); } catch { }
                        }
                        Console.Out.WriteLine(FormatErrorEnvelope(reqId, actual, transportErr));
                        Console.Out.Flush();
                    }
                    catch (Exception ex)
                    {
                        bool transportErr = IsTransportException(ex);
                        if (transportErr)
                        {
                            try { session = Activator.GetObject(sessionType, url); } catch { }
                        }
                        Console.Out.WriteLine(FormatErrorEnvelope(reqId, ex, transportErr));
                        Console.Out.Flush();
                    }
                }
                return 0;
            }

            string requestJson = Console.In.ReadToEnd().Trim();
            if (requestJson.Length == 0)
            {
                throw new InvalidOperationException("stdin did not contain a JSON request");
            }

            string oneShotResponse = InvokeSingle(session, execute, fullOperationsPath, className, methodName, requestJson);
            Console.Write(oneShotResponse);
            return 0;
        }
        catch (TargetInvocationException ex)
        {
            Exception actual = ex.InnerException ?? ex;
            Console.Error.WriteLine(actual.ToString());
            return 2;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.ToString());
            return 2;
        }
    }
}
