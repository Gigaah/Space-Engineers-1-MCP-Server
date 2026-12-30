using System;
using System.CodeDom.Compiler;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using Microsoft.CSharp;
using Sandbox.Engine.Utils;
using Sandbox.ModAPI;
using VRage;
using VRage.Game.ModAPI;
using VRageMath;
using VRageRender;

namespace SpaceEngineersMcpBridge
{
    public class ViewportCapture
    {
        public Dictionary<string, object> CaptureViewport(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            string outPath = ParamHelper.GetString(p, "output_path", "");
            if (string.IsNullOrEmpty(outPath))
            {
                outPath = Path.Combine(Path.GetTempPath(), "se_mcp_view_" + DateTime.UtcNow.ToString("yyyyMMdd_HHmmss_fff") + ".png");
            }
            string dir = Path.GetDirectoryName(outPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                Directory.CreateDirectory(dir);

            bool allowSpectatorMove = ParamHelper.GetBool(p, "allow_spectator_move", false);
            bool alreadyInSpectator = MyAPIGateway.Session.IsCameraUserControlledSpectator;
            bool movedSpectator = false;

            // Non-intrusive guardrail: NEVER move camera unless player is already in Spectator or explicitly requested it!
            if (allowSpectatorMove && alreadyInSpectator && (p.ContainsKey("grid_id") || p.ContainsKey("grid_name")))
            {
                IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
                BoundingBoxD aabb = grid.WorldAABB;
                Vector3D center = aabb.Center;
                double radius = Math.Max(6.0, aabb.HalfExtents.Length() * 1.85);
                Vector3D offsetDir = Vector3D.Normalize(grid.WorldMatrix.Forward * -1.0 + grid.WorldMatrix.Right * 0.8 + grid.WorldMatrix.Up * 0.6);
                Vector3D camPos = center + offsetDir * radius;

                if (MySpectator.Static != null)
                {
                    MySpectator.Static.Position = camPos;
                    MySpectator.Static.SetTarget(center, grid.WorldMatrix.Up);
                    movedSpectator = true;
                }
            }

            MyRenderProxy.TakeScreenshot(new Vector2(1.0f, 1.0f), outPath, false, false, false);

            return new Dictionary<string, object>
            {
                { "screenshot_requested", true },
                { "output_path", outPath },
                { "was_in_spectator", alreadyInSpectator },
                { "moved_spectator_camera", movedSpectator }
            };
        }
    }

    public static class CSharpEvaluator
    {
        public static Dictionary<string, object> Evaluate(Dictionary<string, object> p)
        {
            string expressionOrBody = ParamHelper.GetString(p, "code", "return MyAPIGateway.Session != null ? MyAPIGateway.Session.Name : null;");
            string source = @"
using System;
using System.Linq;
using System.Collections.Generic;
using Sandbox.ModAPI;
using Sandbox.Game.Entities;
using VRage.Game.ModAPI;
using VRage.ModAPI;
using VRageMath;

public static class SeMcpDynamicEval
{
    public static object Execute()
    {
        " + expressionOrBody + @"
    }
}";

            using (var provider = new CSharpCodeProvider())
            {
                var cp = new CompilerParameters
                {
                    GenerateInMemory = true,
                    GenerateExecutable = false
                };
                foreach (Assembly asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try
                    {
                        if (!asm.IsDynamic && !string.IsNullOrEmpty(asm.Location))
                            cp.ReferencedAssemblies.Add(asm.Location);
                    }
                    catch { }
                }

                CompilerResults cr = provider.CompileAssemblyFromSource(cp, source);
                if (cr.Errors.HasErrors)
                {
                    var errs = new List<string>();
                    foreach (CompilerError err in cr.Errors)
                        errs.Add(string.Format("Line {0}: {1}", err.Line, err.ErrorText));
                    throw new InvalidOperationException("C# compile failed: " + string.Join("; ", errs.ToArray()));
                }

                Type t = cr.CompiledAssembly.GetType("SeMcpDynamicEval");
                MethodInfo m = t.GetMethod("Execute", BindingFlags.Public | BindingFlags.Static);
                object val = m.Invoke(null, null);
                return new Dictionary<string, object>
                {
                    { "result", val != null ? val.ToString() : null }
                };
            }
        }
    }
}
