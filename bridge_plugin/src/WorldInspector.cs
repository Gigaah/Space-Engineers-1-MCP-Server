using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Sandbox.Definitions;
using Sandbox.Game.Entities;
using Sandbox.ModAPI;
using VRage.Game;
using VRage.Game.ModAPI;
using VRage.ModAPI;
using VRageMath;

namespace SpaceEngineersMcpBridge
{
    public static class ParamHelper
    {
        public static string GetString(Dictionary<string, object> p, string key, string defVal = "")
        {
            object val;
            if (p != null && p.TryGetValue(key, out val) && val != null)
                return val.ToString();
            return defVal;
        }

        public static int GetInt(Dictionary<string, object> p, string key, int defVal = 0)
        {
            object val;
            if (p != null && p.TryGetValue(key, out val) && val != null)
                return Convert.ToInt32(val);
            return defVal;
        }

        public static long GetLong(Dictionary<string, object> p, string key, long defVal = 0L)
        {
            object val;
            if (p != null && p.TryGetValue(key, out val) && val != null)
                return Convert.ToInt64(val);
            return defVal;
        }

        public static double GetDouble(Dictionary<string, object> p, string key, double defVal = 0.0)
        {
            object val;
            if (p != null && p.TryGetValue(key, out val) && val != null)
                return Convert.ToDouble(val);
            return defVal;
        }

        public static bool GetBool(Dictionary<string, object> p, string key, bool defVal = false)
        {
            object val;
            if (p != null && p.TryGetValue(key, out val) && val != null)
                return Convert.ToBoolean(val);
            return defVal;
        }

        public static Vector3I GetVec3I(object obj, Vector3I defVal)
        {
            var list = obj as IList;
            if (list != null && list.Count >= 3)
            {
                return new Vector3I(
                    Convert.ToInt32(list[0]),
                    Convert.ToInt32(list[1]),
                    Convert.ToInt32(list[2]));
            }
            var dict = obj as Dictionary<string, object>;
            if (dict != null)
            {
                return new Vector3I(
                    GetInt(dict, "x", GetInt(dict, "X", defVal.X)),
                    GetInt(dict, "y", GetInt(dict, "Y", defVal.Y)),
                    GetInt(dict, "z", GetInt(dict, "Z", defVal.Z)));
            }
            return defVal;
        }

        public static Vector3D GetVec3D(object obj, Vector3D defVal)
        {
            var list = obj as IList;
            if (list != null && list.Count >= 3)
            {
                return new Vector3D(
                    Convert.ToDouble(list[0]),
                    Convert.ToDouble(list[1]),
                    Convert.ToDouble(list[2]));
            }
            var dict = obj as Dictionary<string, object>;
            if (dict != null)
            {
                return new Vector3D(
                    GetDouble(dict, "x", GetDouble(dict, "X", defVal.X)),
                    GetDouble(dict, "y", GetDouble(dict, "Y", defVal.Y)),
                    GetDouble(dict, "z", GetDouble(dict, "Z", defVal.Z)));
            }
            return defVal;
        }

        public static double[] ToArray(Vector3D v)
        {
            return new double[] { Math.Round(v.X, 3), Math.Round(v.Y, 3), Math.Round(v.Z, 3) };
        }

        public static int[] ToArray(Vector3I v)
        {
            return new int[] { v.X, v.Y, v.Z };
        }

        public static Base6Directions.Direction ParseDirection(string name, Base6Directions.Direction defDir)
        {
            if (string.IsNullOrEmpty(name)) return defDir;
            Base6Directions.Direction dir;
            if (Enum.TryParse(name, true, out dir))
                return dir;
            return defDir;
        }

        public static IMyCubeGrid ResolveGrid(Dictionary<string, object> p)
        {
            EnsureWorldLoaded();
            long entityId = GetLong(p, "grid_id", 0L);
            string gridName = GetString(p, "grid_name", "");

            if (entityId != 0L)
            {
                IMyEntity ent;
                if (MyAPIGateway.Entities.TryGetEntityById(entityId, out ent) && ent is IMyCubeGrid)
                    return (IMyCubeGrid)ent;
            }

            var entities = new HashSet<IMyEntity>();
            MyAPIGateway.Entities.GetEntities(entities, e => e is IMyCubeGrid);
            IMyCubeGrid partialMatch = null;
            foreach (IMyEntity e in entities)
            {
                var g = (IMyCubeGrid)e;
                if (!string.IsNullOrEmpty(gridName))
                {
                    if (string.Equals(g.DisplayName, gridName, StringComparison.OrdinalIgnoreCase))
                        return g;
                    if (g.DisplayName != null && g.DisplayName.IndexOf(gridName, StringComparison.OrdinalIgnoreCase) >= 0)
                        partialMatch = g;
                }
            }
            if (partialMatch != null)
                return partialMatch;

            throw new ArgumentException(string.Format(
                "Could not find live CubeGrid matching grid_id={0} or grid_name='{1}'. Call se_list_grids first.",
                entityId, gridName));
        }

        public static void EnsureWorldLoaded()
        {
            if (MyAPIGateway.Session == null || MyAPIGateway.Entities == null)
                throw new InvalidOperationException("Space Engineers is running, but no world/session is currently loaded.");
        }
    }

    public class WorldInspector
    {
        public Dictionary<string, object> GetStatus()
        {
            bool inWorld = MyAPIGateway.Session != null;
            var res = new Dictionary<string, object>
            {
                { "bridge_connected", true },
                { "world_loaded", inWorld }
            };

            if (!inWorld)
                return res;

            var session = MyAPIGateway.Session;
            res["world_name"] = session.Name;
            res["creative_mode"] = session.CreativeMode;
            res["enable_copy_paste"] = session.EnableCopyPaste;
            res["blocks_inventory_size_multiplier"] = session.BlocksInventorySizeMultiplier;

            var dlcInfo = CollectOwnedDlcs();
            res["owned_dlc_app_ids"] = dlcInfo.Item1;
            res["owned_dlc_subtypes"] = dlcInfo.Item2;

            IMyPlayer player = session.LocalHumanPlayer;
            if (player != null)
            {
                Vector3D pos = player.GetPosition();
                res["player_name"] = player.DisplayName;
                res["steam_user_id"] = player.SteamUserId.ToString();
                res["player_position"] = ParamHelper.ToArray(pos);

                if (MyAPIGateway.GravityProviderSystem != null)
                {
                    float mult;
                    Vector3 grav = MyAPIGateway.GravityProviderSystem.CalculateNaturalGravityInPoint(pos, out mult);
                    res["natural_gravity_vector"] = new double[] { Math.Round(grav.X, 3), Math.Round(grav.Y, 3), Math.Round(grav.Z, 3) };
                    res["natural_gravity_g"] = Math.Round(grav.Length() / 9.81, 3);
                }

                if (session.CameraController != null)
                {
                    res["is_in_spectator"] = MyAPIGateway.Session.IsCameraUserControlledSpectator;
                    MatrixD cam = session.Camera.WorldMatrix;
                    res["camera_position"] = ParamHelper.ToArray(cam.Translation);
                    res["camera_forward"] = ParamHelper.ToArray(cam.Forward);
                    res["camera_up"] = ParamHelper.ToArray(cam.Up);
                }
            }
            return res;
        }

        private Tuple<List<uint>, List<string>> CollectOwnedDlcs()
        {
            var appIds = new List<uint>();
            var subtypes = new List<string>();
            if (MyAPIGateway.DLC != null && MyAPIGateway.Session != null)
            {
                ulong steamId = MyAPIGateway.Session.LocalHumanPlayer != null
                    ? MyAPIGateway.Session.LocalHumanPlayer.SteamUserId
                    : 0UL;
                foreach (IMyDLC dlc in MyAPIGateway.DLC.GetDLCs())
                {
                    if (steamId == 0UL || MyAPIGateway.DLC.HasDLC(dlc.AppId, steamId))
                    {
                        appIds.Add(dlc.AppId);
                        subtypes.Add(dlc.Name);
                    }
                }
            }
            return Tuple.Create(appIds, subtypes);
        }

        public Dictionary<string, object> GetDlcAndModStatus()
        {
            bool inWorld = MyAPIGateway.Session != null;
            var owned = CollectOwnedDlcs();
            var mods = new List<Dictionary<string, object>>();
            if (inWorld && MyAPIGateway.Session.Mods != null)
            {
                foreach (var mod in MyAPIGateway.Session.Mods)
                {
                    mods.Add(new Dictionary<string, object>
                    {
                        { "name", mod.Name },
                        { "friendly_name", mod.FriendlyName },
                        { "published_file_id", mod.PublishedFileId.ToString() }
                    });
                }
            }
            return new Dictionary<string, object>
            {
                { "world_loaded", inWorld },
                { "owned_dlc_app_ids", owned.Item1 },
                { "owned_dlc_subtypes", owned.Item2 },
                { "active_mods_count", mods.Count },
                { "active_mods", mods }
            };
        }

        public Dictionary<string, object> SyncWorldDefinitions()
        {
            ParamHelper.EnsureWorldLoaded();
            var moddedBlocks = new List<Dictionary<string, object>>();
            foreach (MyDefinitionBase def in MyDefinitionManager.Static.GetAllDefinitions())
            {
                var cb = def as MyCubeBlockDefinition;
                if (cb == null || cb.Context == null || cb.Context.IsBaseGame)
                    continue;

                moddedBlocks.Add(new Dictionary<string, object>
                {
                    { "type_id", cb.Id.TypeId.ToString().Replace("MyObjectBuilder_", "") },
                    { "subtype_name", cb.Id.SubtypeName ?? "" },
                    { "xsi_type", cb.Id.TypeId.ToString() },
                    { "display_name", cb.DisplayNameText ?? cb.Id.SubtypeName },
                    { "description", cb.DescriptionText ?? "" },
                    { "cube_size", cb.CubeSize.ToString() },
                    { "size", new int[] { cb.Size.X, cb.Size.Y, cb.Size.Z } },
                    { "center", new int[] { cb.Center.X, cb.Center.Y, cb.Center.Z } },
                    { "dlc", (cb.DLCs != null && cb.DLCs.Length > 0) ? cb.DLCs[0] : null },
                    { "mod_name", cb.Context.ModName ?? cb.Context.ModId },
                    { "pcu", cb.PCU },
                    { "mass", cb.Mass },
                    { "max_integrity", cb.MaxIntegrity },
                    { "is_airtight", cb.IsAirTight }
                });
            }
            return new Dictionary<string, object>
            {
                { "synced_mod_blocks_count", moddedBlocks.Count },
                { "definitions", moddedBlocks }
            };
        }

        public Dictionary<string, object> GetPlayerTarget(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            double maxDist = ParamHelper.GetDouble(p, "max_distance", 200.0);
            MatrixD cam = MyAPIGateway.Session.Camera.WorldMatrix;
            Vector3D start = cam.Translation + cam.Forward * 0.5;
            Vector3D end = cam.Translation + cam.Forward * maxDist;

            IHitInfo hit;
            bool didHit = MyAPIGateway.Physics.CastRay(start, end, out hit);
            var res = new Dictionary<string, object>
            {
                { "ray_origin", ParamHelper.ToArray(cam.Translation) },
                { "ray_forward", ParamHelper.ToArray(cam.Forward) },
                { "hit", didHit }
            };

            if (!didHit || hit == null)
                return res;

            res["hit_position"] = ParamHelper.ToArray(hit.Position);
            res["hit_normal"] = ParamHelper.ToArray(hit.Normal);
            res["distance_meters"] = Math.Round(Vector3D.Distance(cam.Translation, hit.Position), 2);

            IMyEntity hitEnt = hit.HitEntity;
            if (hitEnt is IMyCubeGrid)
            {
                var grid = (IMyCubeGrid)hitEnt;
                // Step 1/4 grid cell inside the surface to hit the exact occupied cell, and 1/4 grid cell outside for the adjacent placement cell!
                Vector3D normalD = new Vector3D(hit.Normal);
                double stepM = Math.Max(0.15, grid.GridSize * 0.25);
                Vector3I insideCell = grid.WorldToGridInteger(hit.Position - normalD * stepM);
                Vector3I adjacentPlaceCell = grid.WorldToGridInteger(hit.Position + normalD * stepM);
                if (adjacentPlaceCell == insideCell)
                {
                    MatrixD invW = MatrixD.Invert(grid.WorldMatrix);
                    Vector3D lnD = Vector3D.TransformNormal(normalD, invW);
                    Base6Directions.Direction fd = Base6Directions.GetClosestDirection(new Vector3((float)lnD.X, (float)lnD.Y, (float)lnD.Z));
                    adjacentPlaceCell = insideCell + Base6Directions.GetIntVector(fd);
                }
                IMySlimBlock slim = grid.GetCubeBlock(insideCell);

                // Resolve grid-local face direction
                MatrixD invWorld = MatrixD.Invert(grid.WorldMatrix);
                Vector3D localNormalD = Vector3D.TransformNormal(normalD, invWorld);
                Vector3 localNormal = new Vector3((float)localNormalD.X, (float)localNormalD.Y, (float)localNormalD.Z);
                Base6Directions.Direction faceDir = Base6Directions.GetClosestDirection(localNormal);

                res["hit_type"] = "grid";
                res["grid_id"] = grid.EntityId;
                res["grid_name"] = grid.DisplayName;
                res["grid_size"] = grid.GridSizeEnum.ToString();
                res["hit_cell"] = ParamHelper.ToArray(insideCell);
                res["adjacent_empty_cell"] = ParamHelper.ToArray(adjacentPlaceCell);
                res["hit_face_direction"] = faceDir.ToString();

                if (slim != null)
                {
                    res["block_type_id"] = slim.BlockDefinition.Id.TypeId.ToString().Replace("MyObjectBuilder_", "");
                    res["block_subtype"] = slim.BlockDefinition.Id.SubtypeName;
                    res["block_min"] = ParamHelper.ToArray(slim.Min);
                    res["block_max"] = ParamHelper.ToArray(slim.Max);
                    res["block_color_hsv"] = new double[]
                    {
                        Math.Round(slim.ColorMaskHSV.X, 3),
                        Math.Round(slim.ColorMaskHSV.Y, 3),
                        Math.Round(slim.ColorMaskHSV.Z, 3)
                    };
                    var term = slim.FatBlock as IMyTerminalBlock;
                    if (term != null)
                    {
                        res["block_custom_name"] = term.CustomName;
                    }
                }
            }
            else if (hitEnt is IMyVoxelBase)
            {
                res["hit_type"] = "voxel_terrain";
                res["voxel_name"] = ((IMyVoxelBase)hitEnt).StorageName;
            }
            else
            {
                res["hit_type"] = hitEnt != null ? hitEnt.GetType().Name : "unknown";
            }

            return res;
        }

        public Dictionary<string, object> FindMarkers(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            string namePrefix = ParamHelper.GetString(p, "name_prefix", "");
            string subtypeFilter = ParamHelper.GetString(p, "subtype_filter", "");
            bool hasColorFilter = p != null && p.ContainsKey("color_hsv") && p["color_hsv"] != null;
            Vector3D targetHsv = hasColorFilter ? ParamHelper.GetVec3D(p["color_hsv"], Vector3D.Zero) : Vector3D.Zero;
            double hsvTolerance = ParamHelper.GetDouble(p, "color_tolerance", 0.08);

            var blocks = new List<IMySlimBlock>();
            grid.GetBlocks(blocks);

            var matches = new List<Dictionary<string, object>>();
            foreach (IMySlimBlock b in blocks)
            {
                var term = b.FatBlock as IMyTerminalBlock;
                if (!string.IsNullOrEmpty(namePrefix))
                {
                    if (term == null || term.CustomName == null ||
                        !term.CustomName.StartsWith(namePrefix, StringComparison.OrdinalIgnoreCase))
                        continue;
                }
                if (!string.IsNullOrEmpty(subtypeFilter))
                {
                    string sub = b.BlockDefinition.Id.SubtypeName ?? "";
                    if (sub.IndexOf(subtypeFilter, StringComparison.OrdinalIgnoreCase) < 0)
                        continue;
                }
                if (hasColorFilter)
                {
                    double dh = Math.Abs(b.ColorMaskHSV.X - targetHsv.X);
                    double ds = Math.Abs(b.ColorMaskHSV.Y - targetHsv.Y);
                    double dv = Math.Abs(b.ColorMaskHSV.Z - targetHsv.Z);
                    if (dh > hsvTolerance || ds > hsvTolerance || dv > hsvTolerance)
                        continue;
                }

                matches.Add(new Dictionary<string, object>
                {
                    { "type_id", b.BlockDefinition.Id.TypeId.ToString().Replace("MyObjectBuilder_", "") },
                    { "subtype_name", b.BlockDefinition.Id.SubtypeName },
                    { "custom_name", term != null ? term.CustomName : null },
                    { "min", ParamHelper.ToArray(b.Min) },
                    { "max", ParamHelper.ToArray(b.Max) },
                    { "color_hsv", new double[] { Math.Round(b.ColorMaskHSV.X, 3), Math.Round(b.ColorMaskHSV.Y, 3), Math.Round(b.ColorMaskHSV.Z, 3) } }
                });
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "grid_name", grid.DisplayName },
                { "marker_count", matches.Count },
                { "markers", matches }
            };
        }

        public Dictionary<string, object> ListGrids(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            double maxRadius = ParamHelper.GetDouble(p, "max_distance", 50000.0);
            Vector3D refPos = MyAPIGateway.Session.LocalHumanPlayer != null
                ? MyAPIGateway.Session.LocalHumanPlayer.GetPosition()
                : MyAPIGateway.Session.Camera.WorldMatrix.Translation;

            var entities = new HashSet<IMyEntity>();
            MyAPIGateway.Entities.GetEntities(entities, e => e is IMyCubeGrid);

            var list = new List<Dictionary<string, object>>();
            foreach (IMyEntity e in entities)
            {
                var g = (IMyCubeGrid)e;
                double dist = Vector3D.Distance(refPos, g.GetPosition());
                if (dist > maxRadius) continue;

                var blocks = new List<IMySlimBlock>();
                g.GetBlocks(blocks);
                list.Add(new Dictionary<string, object>
                {
                    { "grid_id", g.EntityId },
                    { "display_name", g.DisplayName },
                    { "grid_size", g.GridSizeEnum.ToString() },
                    { "is_static", g.IsStatic },
                    { "block_count", blocks.Count },
                    { "position", ParamHelper.ToArray(g.GetPosition()) },
                    { "distance_meters", Math.Round(dist, 1) }
                });
            }

            list.Sort((a, b) => Convert.ToDouble(a["distance_meters"]).CompareTo(Convert.ToDouble(b["distance_meters"])));
            return new Dictionary<string, object>
            {
                { "grid_count", list.Count },
                { "grids", list }
            };
        }

        public Dictionary<string, object> GetGridDetails(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            bool includeBlocks = ParamHelper.GetBool(p, "include_blocks", false);
            var blocks = new List<IMySlimBlock>();
            grid.GetBlocks(blocks);

            var counts = new Dictionary<string, int>();
            var blockItems = new List<Dictionary<string, object>>();
            foreach (IMySlimBlock b in blocks)
            {
                string key = b.BlockDefinition.Id.TypeId.ToString().Replace("MyObjectBuilder_", "") + "/" + (b.BlockDefinition.Id.SubtypeName ?? "");
                int prev;
                counts[key] = counts.TryGetValue(key, out prev) ? prev + 1 : 1;

                if (includeBlocks && blockItems.Count < 2500)
                {
                    var term = b.FatBlock as IMyTerminalBlock;
                    blockItems.Add(new Dictionary<string, object>
                    {
                        { "key", key },
                        { "min", ParamHelper.ToArray(b.Min) },
                        { "forward", b.Orientation.Forward.ToString() },
                        { "up", b.Orientation.Up.ToString() },
                        { "custom_name", term != null ? term.CustomName : null }
                    });
                }
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "display_name", grid.DisplayName },
                { "grid_size", grid.GridSizeEnum.ToString() },
                { "is_static", grid.IsStatic },
                { "block_count", blocks.Count },
                { "min", ParamHelper.ToArray(grid.Min) },
                { "max", ParamHelper.ToArray(grid.Max) },
                { "world_position", ParamHelper.ToArray(grid.GetPosition()) },
                { "world_forward", ParamHelper.ToArray(grid.WorldMatrix.Forward) },
                { "world_up", ParamHelper.ToArray(grid.WorldMatrix.Up) },
                { "block_counts", counts },
                { "blocks", includeBlocks ? blockItems : null }
            };
        }

        public Dictionary<string, object> ScanTerrain(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            MatrixD cam = MyAPIGateway.Session.Camera.WorldMatrix;
            Vector3D center = p != null && p.ContainsKey("center")
                ? ParamHelper.GetVec3D(p["center"], cam.Translation + cam.Forward * 15.0)
                : cam.Translation + cam.Forward * 15.0;
            double radius = Math.Min(100.0, Math.Max(2.5, ParamHelper.GetDouble(p, "radius", 15.0)));
            int samplesPerAxis = Math.Min(15, Math.Max(3, ParamHelper.GetInt(p, "samples_per_axis", 5)));

            float mult;
            Vector3 grav = MyAPIGateway.GravityProviderSystem.CalculateNaturalGravityInPoint(center, out mult);
            Vector3D downDir = grav.LengthSquared() > 0.001f
                ? Vector3D.Normalize(new Vector3D(grav))
                : -cam.Up;
            Vector3D upDir = -downDir;

            // Construct tangent basis perpendicular to upDir
            Vector3D refFwd = Math.Abs(Vector3D.Dot(cam.Forward, upDir)) < 0.95 ? cam.Forward : cam.Right;
            Vector3D tangentRight = Vector3D.Normalize(Vector3D.Cross(refFwd, upDir));
            Vector3D tangentFwd = Vector3D.Normalize(Vector3D.Cross(upDir, tangentRight));

            var points = new List<Dictionary<string, object>>();
            double minElev = double.MaxValue;
            double maxElev = double.MinValue;
            int hitCount = 0;

            for (int ix = 0; ix < samplesPerAxis; ix++)
            {
                double tx = samplesPerAxis == 1 ? 0.0 : (-radius + 2.0 * radius * ix / (samplesPerAxis - 1));
                for (int iz = 0; iz < samplesPerAxis; iz++)
                {
                    double tz = samplesPerAxis == 1 ? 0.0 : (-radius + 2.0 * radius * iz / (samplesPerAxis - 1));
                    Vector3D sampleBase = center + tangentRight * tx + tangentFwd * tz;
                    Vector3D rayStart = sampleBase + upDir * 60.0;
                    Vector3D rayEnd = sampleBase + downDir * 120.0;

                    IHitInfo hit;
                    if (MyAPIGateway.Physics.CastRay(rayStart, rayEnd, out hit) && hit != null)
                    {
                        hitCount++;
                        double elevRel = Vector3D.Dot(hit.Position - center, upDir);
                        if (elevRel < minElev) minElev = elevRel;
                        if (elevRel > maxElev) maxElev = elevRel;
                        double slopeDeg = Math.Acos(Math.Max(-1.0, Math.Min(1.0, Vector3D.Dot(hit.Normal, upDir)))) * (180.0 / Math.PI);

                        points.Add(new Dictionary<string, object>
                        {
                            { "offset_right_fwd", new double[] { Math.Round(tx, 2), Math.Round(tz, 2) } },
                            { "surface_position", ParamHelper.ToArray(hit.Position) },
                            { "relative_elevation_m", Math.Round(elevRel, 2) },
                            { "slope_degrees", Math.Round(slopeDeg, 1) },
                            { "hit_entity_type", hit.HitEntity != null ? hit.HitEntity.GetType().Name : "unknown" }
                        });
                    }
                }
            }

            return new Dictionary<string, object>
            {
                { "scan_center", ParamHelper.ToArray(center) },
                { "gravity_up_vector", ParamHelper.ToArray(upDir) },
                { "tangent_forward_vector", ParamHelper.ToArray(tangentFwd) },
                { "samples_hit", hitCount },
                { "elevation_relief_meters", hitCount > 0 ? Math.Round(maxElev - minElev, 2) : 0.0 },
                { "samples", points }
            };
        }
    }
}
