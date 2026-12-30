using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;

namespace SpaceEngineersMcpLauncher
{
    public class GameDomainBootstrap : MarshalByRefObject
    {
        public void RunGame(string seBin64, string[] pluginPaths, string[] gameArgs, string autoLoadSessionPath)
        {
            Directory.SetCurrentDirectory(seBin64);

            Assembly vrageAsm = Assembly.LoadFrom(Path.Combine(seBin64, "VRage.dll"));
            Type myPluginsType = vrageAsm.GetType("VRage.Plugins.MyPlugins", true);
            MethodInfo regUserFiles = myPluginsType.GetMethod(
                "RegisterUserAssemblyFiles",
                BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static);
            if (regUserFiles != null && pluginPaths != null && pluginPaths.Length > 0)
            {
                regUserFiles.Invoke(null, new object[] { new List<string>(pluginPaths) });
            }

            if (!string.IsNullOrEmpty(autoLoadSessionPath) && Directory.Exists(autoLoadSessionPath))
            {
                var loaderThread = new Thread(() =>
                {
                    try
                    {
                        Assembly sgAsm = Assembly.LoadFrom(Path.Combine(seBin64, "Sandbox.Game.dll"));
                        Type sbGameType = sgAsm.GetType("Sandbox.MySandboxGame", true);
                        FieldInfo staticField = sbGameType.GetField("Static", BindingFlags.Public | BindingFlags.Static);
                        PropertyInfo isFirstDoneProp = sbGameType.GetProperty("IsFirstUpdateDone", BindingFlags.Public | BindingFlags.Instance);
                        MethodInfo invokeMethod = null;
                        foreach (MethodInfo mi in sbGameType.GetMethods(BindingFlags.Public | BindingFlags.Instance))
                        {
                            ParameterInfo[] ps = mi.GetParameters();
                            if (mi.Name == "Invoke" && ps.Length == 4 && ps[0].ParameterType == typeof(Action) && ps[1].ParameterType == typeof(string))
                            {
                                invokeMethod = mi;
                                break;
                            }
                        }

                        object sbInstance = null;
                        for (int attempt = 0; attempt < 180; attempt++)
                        {
                            Thread.Sleep(500);
                            sbInstance = staticField != null ? staticField.GetValue(null) : null;
                            if (sbInstance != null && isFirstDoneProp != null)
                            {
                                bool done = Convert.ToBoolean(isFirstDoneProp.GetValue(sbInstance, null));
                                if (done) break;
                            }
                        }

                        if (sbInstance != null && invokeMethod != null)
                        {
                            Thread.Sleep(1500);
                            Type loaderType = sgAsm.GetType("Sandbox.Game.World.MySessionLoader", true);
                            MethodInfo loadSingle = null;
                            foreach (MethodInfo mi in loaderType.GetMethods(BindingFlags.Public | BindingFlags.Static))
                            {
                                ParameterInfo[] ps = mi.GetParameters();
                                if (mi.Name == "LoadSingleplayerSession" && ps.Length == 7 && ps[0].ParameterType == typeof(string))
                                {
                                    loadSingle = mi;
                                    break;
                                }
                            }
                            if (loadSingle != null)
                            {
                                Action act = () =>
                                {
                                    loadSingle.Invoke(null, new object[] { autoLoadSessionPath, null, null, null, 0, null, null });
                                };
                                invokeMethod.Invoke(sbInstance, new object[] { act, "SpaceEngineersMcpLauncher", -1, -1 });
                            }
                        }
                    }
                    catch { }
                });
                loaderThread.IsBackground = true;
                loaderThread.Start();
            }

            AppDomain.CurrentDomain.ExecuteAssembly(Path.Combine(seBin64, "SpaceEngineers.exe"), gameArgs);
        }
    }

    public static class Program
    {
        [DllImport("nvapi64.dll", EntryPoint = "nvapi_QueryInterface", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr NvApiQueryInterface(uint id);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetEnvironmentVariable(string lpName, string lpValue);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetDllDirectory(string lpPathName);

        [STAThread]
        public static void Main(string[] args)
        {
            try { NvApiQueryInterface(0x0150E828); } catch { }

            string seBin64 = "";
            string loadWorldPath = "";
            var gameArgs = new List<string>();
            var pluginPaths = new List<string>();

            string selfDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? "";
            string defaultPlugin = Path.Combine(selfDir, "SpaceEngineersMcpBridge.dll");

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (string.Equals(a, "-sebin64", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    seBin64 = args[++i];
                }
                else if (string.Equals(a, "-plugin", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    pluginPaths.Add(Path.GetFullPath(args[++i]));
                }
                else if (string.Equals(a, "-loadworld", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    loadWorldPath = Path.GetFullPath(args[++i]);
                }
                else
                {
                    gameArgs.Add(a);
                }
            }

            if (string.IsNullOrEmpty(seBin64))
            {
                seBin64 = Environment.GetEnvironmentVariable("SE_BIN64") ?? @"C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64";
            }
            seBin64 = Path.GetFullPath(seBin64);

            if (pluginPaths.Count == 0 && File.Exists(defaultPlugin))
            {
                pluginPaths.Add(Path.GetFullPath(defaultPlugin));
            }

            string seExePath = Path.Combine(seBin64, "SpaceEngineers.exe");
            if (!Directory.Exists(seBin64) || !File.Exists(seExePath))
            {
                Console.Error.WriteLine("[SpaceEngineersMcpLauncher] SpaceEngineers.exe not found in: " + seBin64);
                Environment.Exit(1);
            }

            SetEnvironmentVariable("SteamAppId", "244850");
            SetEnvironmentVariable("SteamGameId", "244850");
            SetEnvironmentVariable("SHIM_MCCOMPAT", "0x800000001");
            Environment.SetEnvironmentVariable("SteamAppId", "244850");
            Environment.SetEnvironmentVariable("SteamGameId", "244850");

            SetDllDirectory(seBin64);
            Directory.SetCurrentDirectory(seBin64);

            string curPath = Environment.GetEnvironmentVariable("PATH") ?? "";
            if (curPath.IndexOf(seBin64, StringComparison.OrdinalIgnoreCase) < 0)
            {
                Environment.SetEnvironmentVariable("PATH", seBin64 + ";" + curPath);
            }

            var setup = new AppDomainSetup
            {
                ApplicationBase = seBin64,
                ConfigurationFile = seExePath + ".config"
            };

            AppDomain gameDomain = AppDomain.CreateDomain("SpaceEngineersGameDomain", null, setup);
            var bootstrap = (GameDomainBootstrap)gameDomain.CreateInstanceFromAndUnwrap(
                Assembly.GetExecutingAssembly().Location,
                typeof(GameDomainBootstrap).FullName);

            bootstrap.RunGame(seBin64, pluginPaths.ToArray(), gameArgs.ToArray(), loadWorldPath);
        }
    }
}