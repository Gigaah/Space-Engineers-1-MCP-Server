using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using VRage.Utils;

namespace SpaceEngineersMcpBridge
{
    public class PendingRpcCall
    {
        public string Method;
        public Dictionary<string, object> Params;
        public ManualResetEventSlim DoneEvent = new ManualResetEventSlim(false);
        public object Result;
        public string Error;
    }

    public class RpcServer
    {
        private readonly BridgeConfig _config;
        private readonly CommandDispatcher _dispatcher;
        private HttpListener _listener;
        private Thread _listenThread;
        private volatile bool _running;

        public RpcServer(BridgeConfig config, CommandDispatcher dispatcher)
        {
            _config = config;
            _dispatcher = dispatcher;
        }

        public void Start()
        {
            try
            {
                _listener = new HttpListener();
                string prefix = string.Format("http://127.0.0.1:{0}/", _config.BridgePort);
                _listener.Prefixes.Add(prefix);
                _listener.Start();
                _running = true;
                _listenThread = new Thread(ListenLoop);
                _listenThread.IsBackground = true;
                _listenThread.Name = "SE_MCP_HttpListener";
                _listenThread.Start();
            }
            catch (Exception ex)
            {
                MyLog.Default.WriteLineAndConsole("[SpaceEngineersMCP] Failed to start HttpListener: " + ex);
            }
        }

        public void Stop()
        {
            _running = false;
            try
            {
                if (_listener != null)
                {
                    _listener.Stop();
                    _listener.Close();
                }
            }
            catch { }
        }

        private void ListenLoop()
        {
            while (_running && _listener != null && _listener.IsListening)
            {
                try
                {
                    HttpListenerContext ctx = _listener.GetContext();
                    ThreadPool.QueueUserWorkItem(HandleRequest, ctx);
                }
                catch (HttpListenerException)
                {
                    if (!_running) break;
                }
                catch (ObjectDisposedException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    MyLog.Default.WriteLineAndConsole("[SpaceEngineersMCP] Listener error: " + ex.Message);
                }
            }
        }

        private void HandleRequest(object state)
        {
            var ctx = (HttpListenerContext)state;
            var req = ctx.Request;
            var resp = ctx.Response;
            var ser = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };

            try
            {
                if (!CheckAuth(req))
                {
                    WriteJson(resp, 401, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", false },
                        { "error", "Unauthorized: missing or invalid Bearer token." }
                    }));
                    return;
                }

                string path = req.Url != null ? req.Url.AbsolutePath.ToLowerInvariant() : "/";
                if (path == "/health")
                {
                    WriteJson(resp, 200, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", true },
                        { "service", "SpaceEngineersMcpBridge" },
                        { "version", "1.2.0" }
                    }));
                    return;
                }

                if (path != "/rpc" || req.HttpMethod != "POST")
                {
                    WriteJson(resp, 404, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", false },
                        { "error", "Not found. Use POST /rpc or GET /health." }
                    }));
                    return;
                }

                string body;
                using (var reader = new StreamReader(req.InputStream, Encoding.UTF8))
                {
                    body = reader.ReadToEnd();
                }

                var payload = ser.Deserialize<Dictionary<string, object>>(body);
                string method = payload != null && payload.ContainsKey("method") && payload["method"] != null
                    ? payload["method"].ToString()
                    : "";
                var rpcParams = payload != null && payload.ContainsKey("params") && payload["params"] is Dictionary<string, object>
                    ? (Dictionary<string, object>)payload["params"]
                    : new Dictionary<string, object>();

                var call = new PendingRpcCall
                {
                    Method = method,
                    Params = rpcParams
                };

                int timeoutSec = 120;
                if (rpcParams.ContainsKey("rpc_timeout_sec") && rpcParams["rpc_timeout_sec"] != null)
                {
                    try { timeoutSec = Math.Max(15, Math.Min(600, Convert.ToInt32(rpcParams["rpc_timeout_sec"]))); } catch { }
                }

                _dispatcher.Enqueue(call);
                if (!call.DoneEvent.Wait(TimeSpan.FromSeconds(timeoutSec)))
                {
                    WriteJson(resp, 504, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", false },
                        { "error", "Timed out waiting for Space Engineers simulation thread (game may be paused on loading screen)." }
                    }));
                    return;
                }

                if (call.Error != null)
                {
                    WriteJson(resp, 200, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", false },
                        { "error", call.Error }
                    }));
                }
                else
                {
                    WriteJson(resp, 200, ser.Serialize(new Dictionary<string, object>
                    {
                        { "ok", true },
                        { "result", call.Result }
                    }));
                }
            }
            catch (Exception ex)
            {
                WriteJson(resp, 500, ser.Serialize(new Dictionary<string, object>
                {
                    { "ok", false },
                    { "error", ex.Message }
                }));
            }
        }

        private bool CheckAuth(HttpListenerRequest req)
        {
            if (string.IsNullOrEmpty(_config.AuthToken))
                return true;
            string header = req.Headers["Authorization"];
            if (string.IsNullOrEmpty(header))
                return false;
            string expected = "Bearer " + _config.AuthToken;
            return string.Equals(header.Trim(), expected, StringComparison.Ordinal);
        }

        private static void WriteJson(HttpListenerResponse resp, int statusCode, string json)
        {
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(json);
                resp.StatusCode = statusCode;
                resp.ContentType = "application/json; charset=utf-8";
                resp.ContentLength64 = bytes.Length;
                resp.OutputStream.Write(bytes, 0, bytes.Length);
                resp.OutputStream.Close();
            }
            catch { }
        }
    }

    internal class ActiveMultiTickCall
    {
        public PendingRpcCall Call;
        public IMultiTickJob Job;
    }

    public class CommandDispatcher
    {
        private readonly BridgeConfig _config;
        private readonly ConcurrentQueue<PendingRpcCall> _queue = new ConcurrentQueue<PendingRpcCall>();
        private readonly List<ActiveMultiTickCall> _activeJobs = new List<ActiveMultiTickCall>();
        private readonly WorldInspector _world;
        private readonly GridBuilder _builder;
        private readonly SubgridAndTurnkey _turnkey;
        private readonly ViewportCapture _viewport;
        private readonly CharacterController _character;

        public CommandDispatcher(BridgeConfig config)
        {
            _config = config;
            _world = new WorldInspector();
            _builder = new GridBuilder();
            _turnkey = new SubgridAndTurnkey(_builder);
            _viewport = new ViewportCapture();
            _character = new CharacterController();
            _character.SetTurnkey(_turnkey);
        }

        public void Enqueue(PendingRpcCall call)
        {
            _queue.Enqueue(call);
        }

        public void DrainOnGameThread(int maxItems)
        {
            // Step any active 60 Hz multi-tick character flight / manual build / weld jobs first
            for (int i = _activeJobs.Count - 1; i >= 0; i--)
            {
                ActiveMultiTickCall active = _activeJobs[i];
                try
                {
                    object jobRes;
                    string jobErr;
                    if (active.Job.TickOnGameThread(out jobRes, out jobErr))
                    {
                        _activeJobs.RemoveAt(i);
                        active.Call.Result = jobRes;
                        active.Call.Error = jobErr;
                        active.Call.DoneEvent.Set();
                    }
                }
                catch (Exception ex)
                {
                    _activeJobs.RemoveAt(i);
                    active.Call.Error = ex.Message;
                    active.Call.DoneEvent.Set();
                }
            }

            int processed = 0;
            PendingRpcCall call;
            while (processed < maxItems && _queue.TryDequeue(out call))
            {
                processed++;
                bool deferredToMultiTick = false;
                try
                {
                    object dispatched = Dispatch(call.Method, call.Params);
                    var multiJob = dispatched as IMultiTickJob;
                    if (multiJob != null)
                    {
                        deferredToMultiTick = true;
                        _activeJobs.Add(new ActiveMultiTickCall { Call = call, Job = multiJob });
                    }
                    else
                    {
                        call.Result = dispatched;
                    }
                }
                catch (Exception ex)
                {
                    call.Error = ex.Message;
                }
                finally
                {
                    if (!deferredToMultiTick)
                    {
                        call.DoneEvent.Set();
                    }
                }
            }
        }

        private object Dispatch(string method, Dictionary<string, object> p)
        {
            switch (method)
            {
                // World, DLCs, Mods, Crosshair & Terrain
                case "get_status": return _world.GetStatus();
                case "get_dlc_and_mod_status": return _world.GetDlcAndModStatus();
                case "sync_world_definitions": return _world.SyncWorldDefinitions();
                case "get_player_target": return _world.GetPlayerTarget(p);
                case "find_markers": return _world.FindMarkers(p);
                case "list_grids": return _world.ListGrids(p);
                case "get_grid_details": return _world.GetGridDetails(p);
                case "export_grid_sbc": return _builder.ExportGridSbc(p);
                case "scan_terrain": return _world.ScanTerrain(p);

                // Grid Building, Anti-Clang Staging & Undo/Redo
                case "create_grid": return _builder.CreateGrid(p);
                case "spawn_blueprint": return _builder.SpawnBlueprint(p);
                case "place_blocks_batch": return _builder.PlaceBlocksBatch(p);
                case "remove_blocks": return _builder.RemoveBlocks(p);
                case "paint_blocks": return _builder.PaintBlocks(p);
                case "begin_staging": return _builder.BeginStaging(p);
                case "commit_staging": return _builder.CommitStaging(p);
                case "undo": return _builder.Undo(p);
                case "redo": return _builder.Redo(p);

                // Subgrids, Terminal, Groups, Toolbars, LCDs, Projectors & PB Scripts
                case "attach_subgrid": return _turnkey.AttachSubgrid(p);
                case "configure_terminal": return _turnkey.ConfigureTerminal(p);
                case "configure_cockpit_toolbar": return _turnkey.ConfigureCockpitToolbar(p);
                case "configure_lcd": return _turnkey.ConfigureLcd(p);
                case "upload_pb_script": return _turnkey.UploadPbScript(p);
                case "load_into_projector": return _turnkey.LoadIntoProjector(p);

                // Non-intrusive Viewport & Spectator Orbit Capture
                case "capture_viewport": return _viewport.CaptureViewport(p);

                // Manual Character Control, Flight, Hand Tools, Inventory, Block-by-Block Welding & Verification
                case "get_character_state": return _character.GetCharacterState(p);
                case "character_control": return _character.ControlCharacter(p);
                case "character_equip": return _character.EquipToolOrBlock(p);
                case "manage_character_inventory": return _character.ManageCharacterInventory(p);
                case "character_build_sequence": return _character.ManualBuildSequence(p);
                case "character_weld_blocks": return _character.ManualWeldBlocks(p);
                case "character_grind_blocks": return _character.ManualGrindBlocks(p);
                case "inspect_grid_build_state": return _character.InspectGridBuildState(p);
                case "save_world": return _character.SaveWorld(p);
                case "character_enter_cockpit": return _character.EnterOrExitCockpit(p);
                case "character_configure_cockpit": return _character.SeatedConfigureCockpit(p);
                case "character_pilot_action": return _character.SeatedPilotAction(p);

                // Optional config-gated C# eval escape hatch
                case "eval_csharp":
                    if (!_config.AllowUnsafeEval)
                        throw new InvalidOperationException("se_eval_csharp is disabled in config.json (allow_unsafe_eval=false).");
                    return CSharpEvaluator.Evaluate(p);

                default:
                    throw new ArgumentException("Unknown bridge RPC method: " + method);
            }
        }
    }
}
