using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Autodesk.AutoCAD.Runtime;
using Application = Autodesk.AutoCAD.ApplicationServices.Core.Application;

[assembly: ExtensionApplication(typeof(CadAgentHub.AutoCAD.EntryPoint))]
[assembly: CommandClass(typeof(CadAgentHub.AutoCAD.EntryPoint))]

namespace CadAgentHub.AutoCAD
{
    public sealed class EntryPoint : IExtensionApplication
    {
        internal const string BridgeVersion = "1.0.0";
        internal const int ProtocolVersion = 2;

        private static readonly ConcurrentQueue<Action> MainThreadQueue = new ConcurrentQueue<Action>();
        private static PipeBridge activeBridge;
        private static Control uiMarshaler;
        private static int idleRegistered;

        public void Initialize()
        {
            try
            {
                if (uiMarshaler == null && !Application.IsInPlaceServer)
                {
                    try
                    {
                        var ctx = System.Threading.SynchronizationContext.Current;
                        if (ctx != null)
                        {
                            uiMarshaler = new Control();
                            var handle = uiMarshaler.Handle;
                        }
                    }
                    catch
                    {
                        uiMarshaler = null;
                    }
                }
            }
            catch
            {
                uiMarshaler = null;
            }

            if (Interlocked.Exchange(ref idleRegistered, 1) == 0)
            {
                Application.Idle += OnApplicationIdle;
            }

            if (activeBridge == null)
            {
                var pid = Process.GetCurrentProcess().Id;
                activeBridge = new PipeBridge("CadAgentHub.AutoCAD.v1." + pid);
                activeBridge.Start();
            }

            WriteStatusToEditor();
        }

        public void Terminate()
        {
            if (activeBridge != null)
            {
                activeBridge.Dispose();
                activeBridge = null;
            }
            if (Interlocked.Exchange(ref idleRegistered, 0) == 1)
            {
                Application.Idle -= OnApplicationIdle;
            }
            if (uiMarshaler != null)
            {
                try { uiMarshaler.Dispose(); } catch { }
                uiMarshaler = null;
            }
        }

        [CommandMethod("CADAGENTSTATUS", CommandFlags.Session)]
        public static void StatusCommand()
        {
            WriteStatusToEditor();
        }

        [CommandMethod("ENGIAXISAUTOCADSTATUS", CommandFlags.Session)]
        public static void EngiAxisStatusCommand()
        {
            WriteStatusToEditor();
        }

        [CommandMethod("CADAGENTBATCH", CommandFlags.Session)]
        public static void BatchCommand()
        {
            var reqPath = Environment.GetEnvironmentVariable("AUTOCAD_MCP_BATCH_REQUEST");
            var resPath = Environment.GetEnvironmentVariable("AUTOCAD_MCP_BATCH_RESPONSE");
            var json = new WireJson();
            object payload;
            try
            {
                if (string.IsNullOrWhiteSpace(reqPath) || !File.Exists(reqPath))
                    throw new FileNotFoundException("AUTOCAD_MCP_BATCH_REQUEST file not found.", reqPath ?? string.Empty);
                var raw = File.ReadAllText(reqPath, Encoding.UTF8);
                var parsed = json.Parse(raw) as Dictionary<string, object>;
                if (parsed == null)
                    throw new ArgumentException("Batch request must be a JSON object.");

                if (parsed.ContainsKey("operations") && parsed["operations"] != null)
                {
                    var ops = JsonArgs.List(parsed, "operations");
                    var results = new List<object>();
                    foreach (var item in ops)
                    {
                        var op = JsonArgs.AsDict(item, "operations[]");
                        var method = JsonArgs.Str(op, "method");
                        var args = JsonArgs.OptDict(op, "params") ?? new Dictionary<string, object>(StringComparer.Ordinal);
                        var opRes = Router.Execute(method, args);
                        results.Add(new Dictionary<string, object>
                        {
                            { "method", method },
                            { "response", opRes },
                        });
                    }
                    payload = new Dictionary<string, object>
                    {
                        { "ok", true },
                        { "bridge_version", BridgeVersion },
                        { "results", results },
                    };
                }
                else
                {
                    var method = JsonArgs.Str(parsed, "method");
                    var args = JsonArgs.OptDict(parsed, "params") ?? new Dictionary<string, object>(StringComparer.Ordinal);
                    payload = Router.Execute(method, args);
                }
            }
            catch (System.Exception ex)
            {
                payload = new Dictionary<string, object>
                {
                    { "ok", false },
                    { "error", new Dictionary<string, object> { { "code", "batch_error" }, { "message", ex.Message } } },
                };
            }

            if (!string.IsNullOrWhiteSpace(resPath))
            {
                var dir = Path.GetDirectoryName(resPath);
                if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                    Directory.CreateDirectory(dir);
                File.WriteAllText(resPath, json.Serialize(payload), new UTF8Encoding(false));
            }
        }

        internal static string ActivePipeName
        {
            get { return activeBridge != null ? activeBridge.PipeName : "CadAgentHub.AutoCAD.v1." + Process.GetCurrentProcess().Id; }
        }

        public static void DispatchPending()
        {
            var limit = 64;
            while (limit-- > 0 && MainThreadQueue.TryDequeue(out var action))
            {
                try
                {
                    action();
                }
                catch
                {
                    // Exceptions are captured inside the enqueued task wrapper.
                }
            }
        }

        internal static Task<T> InvokeOnMainThread<T>(Func<T> func, int timeoutMs)
        {
            var tcs = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
            Action runner = () =>
            {
                if (tcs.Task.IsCompleted) return;
                try
                {
                    tcs.TrySetResult(func());
                }
                catch (System.Exception ex)
                {
                    tcs.TrySetException(ex);
                }
            };
            MainThreadQueue.Enqueue(runner);
            try
            {
                if (uiMarshaler != null && uiMarshaler.IsHandleCreated && !uiMarshaler.IsDisposed)
                {
                    // Wake AutoCAD's message loop so native Application.Idle runs DispatchPending()
                    // in true AutoCAD Application Context (prevents re-entrancy deadlocks during New/Open).
                    uiMarshaler.BeginInvoke((Action)(() => { }));
                }
            }
            catch
            {
                // Application.Idle or TestHost.DispatchPending() will drain the queue.
            }
            var cts = new CancellationTokenSource();
            Task.Delay(timeoutMs, cts.Token).ContinueWith(t =>
            {
                if (!t.IsCanceled)
                    tcs.TrySetException(new TimeoutException("AutoCAD main thread did not respond within " + timeoutMs + " ms."));
            });
            tcs.Task.ContinueWith(_ => cts.Dispose());
            return tcs.Task;
        }

        private static void OnApplicationIdle(object sender, EventArgs e)
        {
            DispatchPending();
        }

        private static void WriteStatusToEditor()
        {
            try
            {
                var doc = Application.DocumentManager.MdiActiveDocument;
                if (doc != null && doc.Editor != null)
                {
                    doc.Editor.WriteMessage(
                        "\n[EngiAxis AutoCAD MCP] v" + BridgeVersion
                        + " (protocol " + ProtocolVersion + ") ready on pipe: \\\\.\\pipe\\"
                        + ActivePipeName + "\n");
                }
            }
            catch
            {
                // Safe to ignore during early initialization.
            }
        }
    }

    internal sealed class PipeBridge : IDisposable
    {
        private const int MaxMessageBytes = WireJson.MaxJsonLength;
        private const int DefaultOpTimeoutMs = 90000;
        private const int LongOpTimeoutMs = 150000;

        private readonly CancellationTokenSource shutdown = new CancellationTokenSource();
        private readonly WireJson json = new WireJson();
        private readonly string pipeName;
        private readonly string currentUserSid;

        internal PipeBridge(string pipeName)
        {
            this.pipeName = pipeName;
            var identity = WindowsIdentity.GetCurrent();
            currentUserSid = identity != null && identity.User != null ? identity.User.Value : null;
        }

        internal string PipeName { get { return pipeName; } }

        internal void Start()
        {
            Task.Run(() => AcceptLoopAsync(shutdown.Token));
        }

        public void Dispose()
        {
            try { shutdown.Cancel(); } catch { }
            try { shutdown.Dispose(); } catch { }
        }

        private async Task AcceptLoopAsync(CancellationToken token)
        {
            while (!token.IsCancellationRequested)
            {
                NamedPipeServerStream server = null;
                try
                {
                    server = new NamedPipeServerStream(
                        pipeName,
                        PipeDirection.InOut,
                        NamedPipeServerStream.MaxAllowedServerInstances,
                        PipeTransmissionMode.Byte,
                        PipeOptions.Asynchronous);

                    await server.WaitForConnectionAsync(token).ConfigureAwait(false);
                    var connected = server;
                    server = null;
                    var unused = Task.Run(() => HandleClientAsync(connected, token));
                }
                catch (OperationCanceledException)
                {
                    if (server != null) server.Dispose();
                    break;
                }
                catch
                {
                    if (server != null) server.Dispose();
                    await Task.Delay(150, CancellationToken.None).ConfigureAwait(false);
                }
            }
        }

        private async Task HandleClientAsync(NamedPipeServerStream stream, CancellationToken token)
        {
            using (stream)
            {
                try
                {
                    var reqBytes = await ReadFrameAsync(stream, token).ConfigureAwait(false);
                    if (reqBytes == null) return;
                    var reqText = Encoding.UTF8.GetString(reqBytes);
                    var response = await ProcessRequestAsync(reqText).ConfigureAwait(false);
                    var respBytes = Encoding.UTF8.GetBytes(response);
                    if (respBytes.Length > MaxMessageBytes)
                    {
                        var errJson = json.Serialize(MakeError("response_too_large", "Response exceeded 16 MiB pipe limit. Narrow query filters or reduce limit."));
                        respBytes = Encoding.UTF8.GetBytes(errJson);
                    }
                    await WriteFrameAsync(stream, respBytes, token).ConfigureAwait(false);
                }
                catch (System.Exception ex)
                {
                    try
                    {
                        var errBytes = Encoding.UTF8.GetBytes(json.Serialize(MakeError("bridge_error", ex.Message)));
                        await WriteFrameAsync(stream, errBytes, CancellationToken.None).ConfigureAwait(false);
                    }
                    catch
                    {
                        // Client already disconnected.
                    }
                }
            }
        }

        private async Task<string> ProcessRequestAsync(string reqText)
        {
            Dictionary<string, object> req;
            try
            {
                req = json.Parse(reqText) as Dictionary<string, object>;
            }
            catch (System.Exception ex)
            {
                return json.Serialize(MakeError("invalid_json", ex.Message));
            }
            if (req == null)
                return json.Serialize(MakeError("invalid_request", "Request payload must be a JSON object."));

            var method = JsonArgs.OptStr(req, "method", string.Empty);
            if (string.IsNullOrEmpty(method))
                return json.Serialize(MakeError("missing_method", "Request must specify 'method'."));

            var args = JsonArgs.OptDict(req, "params") ?? new Dictionary<string, object>(StringComparer.Ordinal);
            var timeout = IsLongOperation(method) ? LongOpTimeoutMs : DefaultOpTimeoutMs;

            var envelope = await EntryPoint.InvokeOnMainThread(() => Router.Execute(method, args), timeout).ConfigureAwait(false);
            return json.Serialize(envelope);
        }

        private static bool IsLongOperation(string method)
        {
            return method == "plot_pdf"
                || method == "audit_drawing"
                || method == "cleanup_drawing"
                || method == "quantity_takeoff"
                || method == "save_copy"
                || method == "document_manage";
        }

        private static async Task<byte[]> ReadFrameAsync(Stream stream, CancellationToken token)
        {
            var header = new byte[4];
            var got = await ReadExactAsync(stream, header, 0, 4, token).ConfigureAwait(false);
            if (!got) return null;
            var length = BitConverter.ToInt32(header, 0);
            if (length <= 0 || length > MaxMessageBytes)
                throw new InvalidDataException("Invalid frame length: " + length);
            var buffer = new byte[length];
            got = await ReadExactAsync(stream, buffer, 0, length, token).ConfigureAwait(false);
            if (!got) throw new EndOfStreamException("Unexpected EOF reading pipe frame.");
            return buffer;
        }

        private static async Task<bool> ReadExactAsync(Stream stream, byte[] buffer, int offset, int count, CancellationToken token)
        {
            var readTotal = 0;
            while (readTotal < count)
            {
                var read = await stream.ReadAsync(buffer, offset + readTotal, count - readTotal, token).ConfigureAwait(false);
                if (read == 0)
                {
                    if (readTotal == 0) return false;
                    return false;
                }
                readTotal += read;
            }
            return true;
        }

        private static async Task WriteFrameAsync(Stream stream, byte[] payload, CancellationToken token)
        {
            var header = BitConverter.GetBytes(payload.Length);
            await stream.WriteAsync(header, 0, 4, token).ConfigureAwait(false);
            await stream.WriteAsync(payload, 0, payload.Length, token).ConfigureAwait(false);
            await stream.FlushAsync(token).ConfigureAwait(false);
        }

        internal static Dictionary<string, object> MakeError(string code, string message)
        {
            return new Dictionary<string, object>
            {
                { "ok", false },
                { "error", new Dictionary<string, object> { { "code", code }, { "message", message } } },
            };
        }
    }

    internal static class Router
    {
        internal static readonly string[] Capabilities = new[]
        {
            "status", "document_manage", "save_copy", "inspect", "query_entities", "measure",
            "draw", "draw_hatch", "draw_centerlines", "draw_walls_and_openings", "draw_mechanical_features",
            "draw_text", "draw_dimensions", "draw_leaders", "draw_table",
            "modify_entities", "transform_entities", "array_entities", "geometry_ops", "erase_entities",
            "manage_layers", "manage_styles", "standardize_layers",
            "list_blocks", "create_block", "insert_block", "manage_attributes",
            "create_title_block", "manage_layouts", "manage_viewports", "plot_pdf",
            "audit_drawing", "cleanup_drawing", "quantity_takeoff", "headless_batch",
        };

        internal static Dictionary<string, object> Execute(string method, Dictionary<string, object> p)
        {
            try
            {
                object result;
                switch (method)
                {
                    case "status": result = DrawingCore.GetStatus(); break;
                    case "document_manage": result = DrawingCore.DocumentManage(p); break;
                    case "save_copy": result = DrawingCore.SaveCopy(p); break;

                    case "inspect": result = InspectAndMeasure.Inspect(p); break;
                    case "query_entities": result = InspectAndMeasure.QueryEntities(p); break;
                    case "measure": result = InspectAndMeasure.Measure(p); break;

                    case "draw": result = DraftingWrite.Draw(p); break;
                    case "draw_hatch": result = DraftingWrite.DrawHatch(p); break;
                    case "draw_centerlines": result = DraftingWrite.DrawCenterlines(p); break;
                    case "draw_walls_and_openings": result = DraftingWrite.DrawWallsAndOpenings(p); break;
                    case "draw_mechanical_features": result = DraftingWrite.DrawMechanicalFeatures(p); break;

                    case "draw_text": result = AnnotationsWrite.DrawText(p); break;
                    case "draw_dimensions": result = AnnotationsWrite.DrawDimensions(p); break;
                    case "draw_leaders": result = AnnotationsWrite.DrawLeaders(p); break;
                    case "draw_table": result = AnnotationsWrite.DrawTable(p); break;

                    case "modify_entities": result = EntitiesEdit.ModifyEntities(p); break;
                    case "transform_entities": result = EntitiesEdit.TransformEntities(p); break;
                    case "array_entities": result = EntitiesEdit.ArrayEntities(p); break;
                    case "geometry_ops": result = EntitiesEdit.GeometryOps(p); break;
                    case "erase_entities": result = EntitiesEdit.EraseEntities(p); break;

                    case "manage_layers": result = StandardsAndBlocks.ManageLayers(p); break;
                    case "manage_styles": result = StandardsAndBlocks.ManageStyles(p); break;
                    case "standardize_layers": result = StandardsAndBlocks.StandardizeLayers(p); break;
                    case "list_blocks": result = StandardsAndBlocks.ListBlocks(p); break;
                    case "create_block": result = StandardsAndBlocks.CreateBlock(p); break;
                    case "insert_block": result = StandardsAndBlocks.InsertBlock(p); break;
                    case "manage_attributes": result = StandardsAndBlocks.ManageAttributes(p); break;

                    case "create_title_block": result = LayoutsAndPlot.CreateTitleBlock(p); break;
                    case "manage_layouts": result = LayoutsAndPlot.ManageLayouts(p); break;
                    case "manage_viewports": result = LayoutsAndPlot.ManageViewports(p); break;
                    case "plot_pdf": result = LayoutsAndPlot.PlotPdf(p); break;

                    case "audit_drawing": result = AuditAndTakeoff.AuditDrawing(p); break;
                    case "cleanup_drawing": result = AuditAndTakeoff.CleanupDrawing(p); break;
                    case "quantity_takeoff": result = AuditAndTakeoff.QuantityTakeoff(p); break;

                    default:
                        return PipeBridge.MakeError("unknown_method", "Unknown AutoCAD bridge method: " + method);
                }

                return new Dictionary<string, object>
                {
                    { "ok", true },
                    { "result", result },
                };
            }
            catch (ArgumentException ex)
            {
                return PipeBridge.MakeError("invalid_params", ex.Message);
            }
            catch (Autodesk.AutoCAD.Runtime.Exception ex)
            {
                return PipeBridge.MakeError("autocad_error", ex.ErrorStatus + ": " + ex.Message);
            }
            catch (System.Exception ex)
            {
                return PipeBridge.MakeError("operation_failed", ex.Message);
            }
        }
    }
}
