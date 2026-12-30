using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Web.Script.Serialization;
using VRage.Plugins;
using VRage.Utils;

namespace SpaceEngineersMcpBridge
{
    public class BridgeConfig
    {
        public string BridgeHost = "127.0.0.1";
        public int BridgePort = 18765;
        public string AuthToken = "";
        public bool AllowUnsafeEval = false;
        public string ConfigFilePath = "";
    }

    public class PluginMain : IPlugin, IDisposable
    {
        public static PluginMain Instance { get; private set; }
        public BridgeConfig Config { get; private set; }
        private RpcServer _rpcServer;
        private CommandDispatcher _dispatcher;

        public void Init(object gameInstance)
        {
            Instance = this;
            Config = LoadConfig();
            _dispatcher = new CommandDispatcher(Config);
            _rpcServer = new RpcServer(Config, _dispatcher);
            _rpcServer.Start();
            MyLog.Default.WriteLineAndConsole(string.Format(
                "[SpaceEngineersMCP] Initialized bridge on http://{0}:{1}/ (Config: {2})",
                Config.BridgeHost, Config.BridgePort, Config.ConfigFilePath));
        }

        public void Update()
        {
            if (_dispatcher != null)
            {
                _dispatcher.DrainOnGameThread(16);
            }
        }

        public void Dispose()
        {
            if (_rpcServer != null)
            {
                _rpcServer.Stop();
                _rpcServer = null;
            }
        }

        private BridgeConfig LoadConfig()
        {
            var cfg = new BridgeConfig();
            var candidates = new List<string>();

            string envCfg = Environment.GetEnvironmentVariable("SE_MCP_CONFIG");
            if (!string.IsNullOrEmpty(envCfg))
            {
                candidates.Add(envCfg);
            }

            try
            {
                string dllDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                if (!string.IsNullOrEmpty(dllDir))
                {
                    candidates.Add(Path.Combine(dllDir, "config.json"));
                    candidates.Add(Path.GetFullPath(Path.Combine(dllDir, "..", "..", "config.json")));
                    candidates.Add(Path.GetFullPath(Path.Combine(dllDir, "..", "..", "..", "config.json")));
                }
            }
            catch { }

            string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            candidates.Add(Path.Combine(appData, "SpaceEngineers", "mcp_bridge_config.json"));

            string userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            candidates.Add(Path.Combine(userProfile, ".gemini", "antigravity", "scratch", "space-engineers-mcp", "config.json"));

            foreach (string path in candidates)
            {
                if (File.Exists(path))
                {
                    try
                    {
                        string text = File.ReadAllText(path);
                        var ser = new JavaScriptSerializer();
                        var dict = ser.Deserialize<Dictionary<string, object>>(text);
                        if (dict != null)
                        {
                            cfg.ConfigFilePath = path;
                            if (dict.ContainsKey("bridge_host") && dict["bridge_host"] != null)
                                cfg.BridgeHost = dict["bridge_host"].ToString();
                            if (dict.ContainsKey("bridge_port") && dict["bridge_port"] != null)
                                cfg.BridgePort = Convert.ToInt32(dict["bridge_port"]);
                            if (dict.ContainsKey("auth_token") && dict["auth_token"] != null)
                                cfg.AuthToken = dict["auth_token"].ToString();
                            if (dict.ContainsKey("allow_unsafe_eval") && dict["allow_unsafe_eval"] != null)
                                cfg.AllowUnsafeEval = Convert.ToBoolean(dict["allow_unsafe_eval"]);
                            break;
                        }
                    }
                    catch (Exception ex)
                    {
                        MyLog.Default.WriteLineAndConsole("[SpaceEngineersMCP] Failed reading config " + path + ": " + ex.Message);
                    }
                }
            }

            // Always strictly bind localhost
            if (cfg.BridgeHost != "127.0.0.1" && cfg.BridgeHost != "localhost")
            {
                cfg.BridgeHost = "127.0.0.1";
            }
            return cfg;
        }
    }
}
