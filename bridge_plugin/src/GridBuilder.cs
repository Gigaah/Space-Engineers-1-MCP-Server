using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Sandbox.Common.ObjectBuilders;
using Sandbox.Definitions;
using Sandbox.Game.Entities;
using Sandbox.ModAPI;
using VRage;
using VRage.Game;
using VRage.Game.ModAPI;
using VRage.ModAPI;
using VRage.ObjectBuilders;
using VRage.Utils;
using VRageMath;

namespace SpaceEngineersMcpBridge
{
    public class GridBuilder
    {
        private const int MaxUndoDepth = 20;
        private readonly Dictionary<long, List<MyObjectBuilder_CubeGrid>> _undoStacks =
            new Dictionary<long, List<MyObjectBuilder_CubeGrid>>();
        private readonly Dictionary<long, List<MyObjectBuilder_CubeGrid>> _redoStacks =
            new Dictionary<long, List<MyObjectBuilder_CubeGrid>>();
        private readonly Dictionary<long, bool> _stagedWasStatic =
            new Dictionary<long, bool>();

        private long LocalOwnerId()
        {
            if (MyAPIGateway.Session != null && MyAPIGateway.Session.LocalHumanPlayer != null)
                return MyAPIGateway.Session.LocalHumanPlayer.IdentityId;
            return 0L;
        }

        private void PushUndoSnapshot(IMyCubeGrid grid)
        {
            if (grid == null) return;
            MyObjectBuilder_CubeGrid ob;
            try
            {
                ob = SafeGetGridObjectBuilder(grid);
            }
            catch
            {
                return;
            }
            if (ob == null) return;

            List<MyObjectBuilder_CubeGrid> stack;
            if (!_undoStacks.TryGetValue(grid.EntityId, out stack))
            {
                stack = new List<MyObjectBuilder_CubeGrid>();
                _undoStacks[grid.EntityId] = stack;
            }
            stack.Add(ob);
            if (stack.Count > MaxUndoDepth)
                stack.RemoveAt(0);

            List<MyObjectBuilder_CubeGrid> redo;
            if (_redoStacks.TryGetValue(grid.EntityId, out redo))
                redo.Clear();
        }

        private MyObjectBuilder_CubeGrid SafeGetGridObjectBuilder(IMyCubeGrid grid)
        {
            try
            {
                return (MyObjectBuilder_CubeGrid)grid.GetObjectBuilder(true);
            }
            catch
            {
                // Fallback manual grid builder construction if a modded/uninitialized block throws inside GetObjectBuilder(true)
                var ob = new MyObjectBuilder_CubeGrid
                {
                    EntityId = grid.EntityId,
                    GridSizeEnum = grid.GridSizeEnum,
                    IsStatic = grid.IsStatic,
                    DisplayName = grid.DisplayName,
                    CreatePhysics = true,
                    DampenersEnabled = true,
                    PersistentFlags = MyPersistentEntityFlags2.InScene | MyPersistentEntityFlags2.CastShadows,
                    PositionAndOrientation = new MyPositionAndOrientation(grid.WorldMatrix)
                };
                var blocks = new List<IMySlimBlock>();
                grid.GetBlocks(blocks);
                foreach (IMySlimBlock b in blocks)
                {
                    try
                    {
                        ob.CubeBlocks.Add(b.GetObjectBuilder(true));
                    }
                    catch
                    {
                        try { ob.CubeBlocks.Add(b.GetObjectBuilder(false)); } catch { }
                    }
                }
                return ob;
            }
        }

        public static void SanitizeCubeBlockBuilder(MyObjectBuilder_CubeBlock blk)
        {
            if (blk == null) return;
            foreach (System.Reflection.FieldInfo f in blk.GetType().GetFields(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance))
            {
                if (f.FieldType == typeof(MyObjectBuilder_Toolbar) && f.GetValue(blk) == null)
                {
                    f.SetValue(blk, new MyObjectBuilder_Toolbar());
                }
            }
        }

        public static void SanitizeGridBuilders(IEnumerable<MyObjectBuilder_CubeGrid> grids)
        {
            if (grids == null) return;
            foreach (MyObjectBuilder_CubeGrid g in grids)
            {
                if (g == null || g.CubeBlocks == null) continue;
                foreach (MyObjectBuilder_CubeBlock blk in g.CubeBlocks)
                {
                    SanitizeCubeBlockBuilder(blk);
                }
            }
        }

        private MyObjectBuilder_CubeBlock BuildBlockObjectBuilder(Dictionary<string, object> spec, long ownerId)
        {
            string typeIdStr = ParamHelper.GetString(spec, "type_id", "CubeBlock");
            string xsiTypeStr = ParamHelper.GetString(spec, "xsi_type", "");
            if (string.IsNullOrEmpty(xsiTypeStr))
            {
                xsiTypeStr = typeIdStr.StartsWith("MyObjectBuilder_") ? typeIdStr : ("MyObjectBuilder_" + typeIdStr);
            }
            string subtypeName = ParamHelper.GetString(spec, "subtype_name", "");

            MyObjectBuilderType obType = MyObjectBuilderType.Parse(xsiTypeStr);
            var blockOb = (MyObjectBuilder_CubeBlock)MyObjectBuilderSerializer.CreateNewObject(obType, subtypeName);

            Vector3I minPos = spec.ContainsKey("min") ? ParamHelper.GetVec3I(spec["min"], Vector3I.Zero) : Vector3I.Zero;
            Base6Directions.Direction fwd = ParamHelper.ParseDirection(
                ParamHelper.GetString(spec, "forward", "Forward"), Base6Directions.Direction.Forward);
            Base6Directions.Direction up = ParamHelper.ParseDirection(
                ParamHelper.GetString(spec, "up", "Up"), Base6Directions.Direction.Up);

            blockOb.Min = minPos;
            blockOb.BlockOrientation = new SerializableBlockOrientation(fwd, up);
            blockOb.Owner = ownerId;
            blockOb.BuiltBy = ownerId;

            if (spec.ContainsKey("color_hsv") && spec["color_hsv"] != null)
            {
                Vector3D hsv = ParamHelper.GetVec3D(spec["color_hsv"], new Vector3D(0.0, -0.8, 0.0));
                blockOb.ColorMaskHSV = new SerializableVector3((float)hsv.X, (float)hsv.Y, (float)hsv.Z);
            }

            string skin = ParamHelper.GetString(spec, "skin_subtype", "");
            if (!string.IsNullOrEmpty(skin))
                blockOb.SkinSubtypeId = skin;

            var termOb = blockOb as MyObjectBuilder_TerminalBlock;
            string customName = ParamHelper.GetString(spec, "custom_name", "");
            if (termOb != null && !string.IsNullOrEmpty(customName))
                termOb.CustomName = customName;

            var batOb = blockOb as MyObjectBuilder_BatteryBlock;
            if (batOb != null && MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode)
            {
                batOb.CurrentStoredPower = 3.0f;
                batOb.MaxStoredPower = 3.0f;
            }

            var tankOb = blockOb as MyObjectBuilder_GasTank;
            if (tankOb != null && MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode)
            {
                tankOb.FilledRatio = 1.0f;
            }

            SanitizeCubeBlockBuilder(blockOb);
            return blockOb;
        }

        private MatrixD ComputeSafeSpawnMatrix(Dictionary<string, object> p, double forwardDistance, double clearanceAboveGround)
        {
            MatrixD cam = MyAPIGateway.Session.Camera.WorldMatrix;
            Vector3D targetPos = (p != null && p.ContainsKey("position") && p["position"] != null)
                ? ParamHelper.GetVec3D(p["position"], cam.Translation + cam.Forward * forwardDistance)
                : (cam.Translation + cam.Forward * forwardDistance);

            float mult;
            Vector3 grav = MyAPIGateway.GravityProviderSystem.CalculateNaturalGravityInPoint(targetPos, out mult);
            Vector3D upVec;
            Vector3D fwdVec;

            if (grav.LengthSquared() > 0.01f)
            {
                upVec = Vector3D.Normalize(new Vector3D(-grav));
                Vector3D rawFwd = cam.Forward - upVec * Vector3D.Dot(cam.Forward, upVec);
                if (rawFwd.LengthSquared() < 0.001)
                    rawFwd = cam.Right - upVec * Vector3D.Dot(cam.Right, upVec);
                fwdVec = Vector3D.Normalize(rawFwd);

                // Anti-Clang terrain check: lift above voxel ground if spawn point is too low or underground
                IHitInfo hit;
                if (MyAPIGateway.Physics.CastRay(targetPos + upVec * 50.0, targetPos - upVec * 50.0, out hit) && hit != null)
                {
                    if (hit.HitEntity is IMyVoxelBase)
                    {
                        double heightAboveGround = Vector3D.Dot(targetPos - hit.Position, upVec);
                        if (heightAboveGround < clearanceAboveGround)
                        {
                            targetPos = hit.Position + upVec * clearanceAboveGround;
                        }
                    }
                }
            }
            else
            {
                upVec = cam.Up;
                fwdVec = cam.Forward;
            }

            if (p != null && p.ContainsKey("forward_vec") && p["forward_vec"] != null)
                fwdVec = Vector3D.Normalize(ParamHelper.GetVec3D(p["forward_vec"], fwdVec));
            if (p != null && p.ContainsKey("up_vec") && p["up_vec"] != null)
                upVec = Vector3D.Normalize(ParamHelper.GetVec3D(p["up_vec"], upVec));

            return MatrixD.CreateWorld(targetPos, fwdVec, upVec);
        }

        public Dictionary<string, object> CreateGrid(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            if (!MyAPIGateway.Session.CreativeMode && !MyAPIGateway.Session.IsUserAdmin(MyAPIGateway.Session.LocalHumanPlayer.SteamUserId))
            {
                throw new InvalidOperationException(
                    "Direct grid creation requires Creative Mode or Admin/Space Master privileges. In Survival, use se_save_blueprint + se_load_into_projector!");
            }

            string displayName = ParamHelper.GetString(p, "display_name", "MCP_Construct");
            string gridSizeStr = ParamHelper.GetString(p, "grid_size", "Large");
            bool isStatic = ParamHelper.GetBool(p, "is_static", false);
            MyCubeSize cubeSize = string.Equals(gridSizeStr, "Small", StringComparison.OrdinalIgnoreCase)
                ? MyCubeSize.Small
                : MyCubeSize.Large;

            double dist = cubeSize == MyCubeSize.Large ? 15.0 : 8.0;
            double clearance = isStatic ? 0.2 : 2.5;
            MatrixD worldMat = ComputeSafeSpawnMatrix(p, dist, clearance);
            long ownerId = LocalOwnerId();

            var gridOb = new MyObjectBuilder_CubeGrid
            {
                GridSizeEnum = cubeSize,
                IsStatic = isStatic,
                DisplayName = displayName,
                CreatePhysics = true,
                DampenersEnabled = true,
                PersistentFlags = MyPersistentEntityFlags2.InScene | MyPersistentEntityFlags2.CastShadows,
                PositionAndOrientation = new MyPositionAndOrientation(worldMat)
            };

            // Seed initial block(s)
            var initialBlocks = p != null && p.ContainsKey("blocks") ? (p["blocks"] as IList) : null;
            if (initialBlocks != null && initialBlocks.Count > 0)
            {
                foreach (object item in initialBlocks)
                {
                    var bDict = item as Dictionary<string, object>;
                    if (bDict != null)
                        gridOb.CubeBlocks.Add(BuildBlockObjectBuilder(bDict, ownerId));
                }
            }
            else
            {
                string seedSubtype = ParamHelper.GetString(p, "seed_subtype",
                    cubeSize == MyCubeSize.Large ? "LargeBlockArmorBlock" : "SmallBlockArmorBlock");
                var seedSpec = new Dictionary<string, object>
                {
                    { "type_id", "CubeBlock" },
                    { "subtype_name", seedSubtype },
                    { "min", new int[] { 0, 0, 0 } }
                };
                gridOb.CubeBlocks.Add(BuildBlockObjectBuilder(seedSpec, ownerId));
            }

            MyAPIGateway.Entities.RemapObjectBuilder(gridOb);
            IMyEntity ent = MyAPIGateway.Entities.CreateFromObjectBuilderAndAdd(gridOb);
            var created = ent as IMyCubeGrid;

            return new Dictionary<string, object>
            {
                { "grid_id", created.EntityId },
                { "display_name", created.DisplayName },
                { "grid_size", created.GridSizeEnum.ToString() },
                { "is_static", created.IsStatic },
                { "block_count", gridOb.CubeBlocks.Count },
                { "world_position", ParamHelper.ToArray(created.GetPosition()) }
            };
        }

        public Dictionary<string, object> SpawnBlueprint(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            if (!MyAPIGateway.Session.CreativeMode && !MyAPIGateway.Session.EnableCopyPaste)
            {
                throw new InvalidOperationException(
                    "Direct blueprint spawning requires Creative Mode or Copy/Paste enabled. In Survival, use se_load_into_projector!");
            }

            string sbcPath = ParamHelper.GetString(p, "sbc_path", "");
            string bpName = ParamHelper.GetString(p, "blueprint_name", "");
            if (string.IsNullOrEmpty(sbcPath) && !string.IsNullOrEmpty(bpName))
            {
                string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                sbcPath = Path.Combine(appData, "SpaceEngineers", "Blueprints", "local", bpName, "bp.sbc");
            }
            if (!File.Exists(sbcPath))
                throw new FileNotFoundException("Blueprint .sbc file not found: " + sbcPath);

            MyObjectBuilder_Definitions defs;
            if (!MyObjectBuilderSerializer.DeserializeXML(sbcPath, out defs) || defs == null)
                throw new InvalidOperationException("Failed to deserialize Space Engineers XML blueprint: " + sbcPath);

            MyObjectBuilder_CubeGrid[] grids = null;
            if (defs.ShipBlueprints != null && defs.ShipBlueprints.Length > 0)
                grids = defs.ShipBlueprints[0].CubeGrids;
            else if (defs.Prefabs != null && defs.Prefabs.Length > 0)
                grids = defs.Prefabs[0].CubeGrids;

            if (grids == null || grids.Length == 0)
                throw new InvalidOperationException("Blueprint contains zero CubeGrids.");

            // Estimate vertical half-extent of primary grid for safe ground clearance
            var mainOb = grids[0];
            float cellM = mainOb.GridSizeEnum == MyCubeSize.Large ? 2.5f : 0.5f;
            int minY = 0, maxY = 0, minZ = 0, maxZ = 0;
            foreach (var b in mainOb.CubeBlocks)
            {
                if (b.Min.Y < minY) minY = b.Min.Y;
                if (b.Min.Y > maxY) maxY = b.Min.Y;
                if (b.Min.Z < minZ) minZ = b.Min.Z;
                if (b.Min.Z > maxZ) maxZ = b.Min.Z;
            }
            double halfHeight = Math.Max(2.5, ((maxY - minY + 2) * cellM) * 0.65);
            double fwdDist = Math.Max(12.0, (maxZ - minZ + 4) * cellM + 8.0);

            MatrixD targetRootMatrix = ComputeSafeSpawnMatrix(p, fwdDist, mainOb.IsStatic ? 0.25 : (halfHeight + 1.5));
            MatrixD origRootMatrix = mainOb.PositionAndOrientation.HasValue
                ? mainOb.PositionAndOrientation.Value.GetMatrix()
                : MatrixD.Identity;
            MatrixD origRootInv = MatrixD.Invert(origRootMatrix);

            long ownerId = LocalOwnerId();
            bool forceStatic = ParamHelper.GetBool(p, "force_static", false);

            foreach (var gOb in grids)
            {
                MatrixD origM = gOb.PositionAndOrientation.HasValue
                    ? gOb.PositionAndOrientation.Value.GetMatrix()
                    : origRootMatrix;
                MatrixD relM = origM * origRootInv;
                MatrixD finalM = relM * targetRootMatrix;
                gOb.PositionAndOrientation = new MyPositionAndOrientation(finalM);
                gOb.CreatePhysics = true;
                gOb.DampenersEnabled = true;
                if (forceStatic && gOb == mainOb)
                    gOb.IsStatic = true;

                foreach (var blk in gOb.CubeBlocks)
                {
                    blk.Owner = ownerId;
                    blk.BuiltBy = ownerId;
                    var bat = blk as MyObjectBuilder_BatteryBlock;
                    if (bat != null && MyAPIGateway.Session.CreativeMode)
                        bat.CurrentStoredPower = 3.0f;
                    var tank = blk as MyObjectBuilder_GasTank;
                    if (tank != null && MyAPIGateway.Session.CreativeMode)
                        tank.FilledRatio = 1.0f;
                }
            }

            // Sanitize any omitted <Toolbar /> fields (e.g. EventController, TimerBlock, SensorBlock, ButtonPanel) before Remap!
            SanitizeGridBuilders(grids);

            // RemapObjectBuilderCollection preserves internal TopBlockId links between main grid suspensions/rotors and subgrids!
            MyAPIGateway.Entities.RemapObjectBuilderCollection(grids);

            var spawned = new List<Dictionary<string, object>>();
            foreach (var gOb in grids)
            {
                IMyEntity ent = MyAPIGateway.Entities.CreateFromObjectBuilderAndAdd(gOb);
                var cg = ent as IMyCubeGrid;
                if (cg != null)
                {
                    spawned.Add(new Dictionary<string, object>
                    {
                        { "grid_id", cg.EntityId },
                        { "display_name", cg.DisplayName },
                        { "grid_size", cg.GridSizeEnum.ToString() },
                        { "is_static", cg.IsStatic },
                        { "block_count", gOb.CubeBlocks.Count },
                        { "position", ParamHelper.ToArray(cg.GetPosition()) }
                    });
                }
            }

            return new Dictionary<string, object>
            {
                { "spawned_grid_count", spawned.Count },
                { "primary_grid_id", spawned.Count > 0 ? spawned[0]["grid_id"] : 0L },
                { "grids", spawned }
            };
        }

        public Dictionary<string, object> PlaceBlocksBatch(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            var blocksList = p != null && p.ContainsKey("blocks") ? (p["blocks"] as IList) : null;
            if (blocksList == null || blocksList.Count == 0)
                throw new ArgumentException("place_blocks_batch requires a non-empty 'blocks' array.");

            bool overwrite = ParamHelper.GetBool(p, "overwrite", false);
            PushUndoSnapshot(grid);

            long ownerId = LocalOwnerId();
            int placedCount = 0;
            int skippedCount = 0;
            var errors = new List<string>();

            foreach (object item in blocksList)
            {
                var spec = item as Dictionary<string, object>;
                if (spec == null) continue;

                try
                {
                    MyObjectBuilder_CubeBlock ob = BuildBlockObjectBuilder(spec, ownerId);
                    IMySlimBlock existing = grid.GetCubeBlock(ob.Min);
                    if (existing != null)
                    {
                        if (overwrite)
                        {
                            grid.RemoveBlock(existing, true);
                        }
                        else
                        {
                            skippedCount++;
                            continue;
                        }
                    }

                    IMySlimBlock added = grid.AddBlock(ob, false);
                    if (added != null)
                    {
                        placedCount++;
                        string customData = ParamHelper.GetString(spec, "custom_data", "");
                        string customName = ParamHelper.GetString(spec, "custom_name", "");
                        var term = added.FatBlock as IMyTerminalBlock;
                        if (term != null)
                        {
                            if (!string.IsNullOrEmpty(customName)) term.CustomName = customName;
                            if (!string.IsNullOrEmpty(customData)) term.CustomData = customData;
                        }
                    }
                    else
                    {
                        skippedCount++;
                    }
                }
                catch (Exception ex)
                {
                    if (errors.Count < 10)
                        errors.Add(ex.Message);
                }
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "placed_count", placedCount },
                { "skipped_count", skippedCount },
                { "errors", errors }
            };
        }

        public Dictionary<string, object> RemoveBlocks(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            PushUndoSnapshot(grid);

            var toRemove = new List<IMySlimBlock>();
            var posList = p != null && p.ContainsKey("positions") ? (p["positions"] as IList) : null;
            if (posList != null)
            {
                foreach (object item in posList)
                {
                    Vector3I pos = ParamHelper.GetVec3I(item, new Vector3I(int.MinValue, 0, 0));
                    if (pos.X == int.MinValue) continue;
                    IMySlimBlock slim = grid.GetCubeBlock(pos);
                    if (slim != null && !toRemove.Contains(slim))
                        toRemove.Add(slim);
                }
            }
            else if (p != null && p.ContainsKey("min") && p.ContainsKey("max"))
            {
                Vector3I bMin = ParamHelper.GetVec3I(p["min"], Vector3I.Zero);
                Vector3I bMax = ParamHelper.GetVec3I(p["max"], Vector3I.Zero);
                string filter = ParamHelper.GetString(p, "subtype_filter", "");

                var allBlocks = new List<IMySlimBlock>();
                grid.GetBlocks(allBlocks);
                foreach (IMySlimBlock b in allBlocks)
                {
                    if (b.Min.X >= Math.Min(bMin.X, bMax.X) && b.Min.X <= Math.Max(bMin.X, bMax.X) &&
                        b.Min.Y >= Math.Min(bMin.Y, bMax.Y) && b.Min.Y <= Math.Max(bMin.Y, bMax.Y) &&
                        b.Min.Z >= Math.Min(bMin.Z, bMax.Z) && b.Min.Z <= Math.Max(bMin.Z, bMax.Z))
                    {
                        if (!string.IsNullOrEmpty(filter))
                        {
                            string sub = b.BlockDefinition.Id.SubtypeName ?? "";
                            if (sub.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0)
                                continue;
                        }
                        toRemove.Add(b);
                    }
                }
            }

            int removed = 0;
            foreach (IMySlimBlock b in toRemove)
            {
                grid.RemoveBlock(b, true);
                removed++;
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "removed_count", removed }
            };
        }

        public Dictionary<string, object> PaintBlocks(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            PushUndoSnapshot(grid);

            Vector3I min = p.ContainsKey("min") ? ParamHelper.GetVec3I(p["min"], grid.Min) : grid.Min;
            Vector3I max = p.ContainsKey("max") ? ParamHelper.GetVec3I(p["max"], grid.Max) : grid.Max;

            Vector3? hsv = null;
            if (p.ContainsKey("color_hsv") && p["color_hsv"] != null)
            {
                Vector3D d = ParamHelper.GetVec3D(p["color_hsv"], new Vector3D(0.0, -0.8, 0.0));
                hsv = new Vector3((float)d.X, (float)d.Y, (float)d.Z);
            }
            string skin = p.ContainsKey("skin_subtype") && p["skin_subtype"] != null
                ? p["skin_subtype"].ToString()
                : null;

            if (skin != null)
            {
                grid.SkinBlocks(min, max, hsv, skin);
            }
            else if (hsv.HasValue)
            {
                grid.ColorBlocks(min, max, hsv.Value);
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "min", ParamHelper.ToArray(min) },
                { "max", ParamHelper.ToArray(max) }
            };
        }

        public Dictionary<string, object> BeginStaging(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            if (!_stagedWasStatic.ContainsKey(grid.EntityId))
                _stagedWasStatic[grid.EntityId] = grid.IsStatic;

            if (!grid.IsStatic)
            {
                if (grid.Physics != null)
                {
                    grid.Physics.LinearVelocity = Vector3.Zero;
                    grid.Physics.AngularVelocity = Vector3.Zero;
                }
                grid.IsStatic = true;
            }
            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "staged_frozen", true },
                { "was_originally_static", _stagedWasStatic[grid.EntityId] }
            };
        }

        public Dictionary<string, object> CommitStaging(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            bool origStatic;
            if (!_stagedWasStatic.TryGetValue(grid.EntityId, out origStatic))
                origStatic = ParamHelper.GetBool(p, "keep_static", false);
            else
                _stagedWasStatic.Remove(grid.EntityId);

            if (ParamHelper.GetBool(p, "keep_static", origStatic))
            {
                grid.IsStatic = true;
            }
            else
            {
                grid.IsStatic = false;
                if (grid.Physics != null)
                {
                    grid.Physics.LinearVelocity = Vector3.Zero;
                    grid.Physics.AngularVelocity = Vector3.Zero;
                }
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "is_static", grid.IsStatic },
                { "staging_committed", true }
            };
        }

        public Dictionary<string, object> Undo(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            List<MyObjectBuilder_CubeGrid> stack;
            if (!_undoStacks.TryGetValue(grid.EntityId, out stack) || stack.Count == 0)
                throw new InvalidOperationException("No undo history available for grid " + grid.DisplayName);

            MyObjectBuilder_CubeGrid targetState = stack[stack.Count - 1];
            stack.RemoveAt(stack.Count - 1);

            List<MyObjectBuilder_CubeGrid> redo;
            if (!_redoStacks.TryGetValue(grid.EntityId, out redo))
            {
                redo = new List<MyObjectBuilder_CubeGrid>();
                _redoStacks[grid.EntityId] = redo;
            }
            redo.Add(SafeGetGridObjectBuilder(grid));

            long newId = ReplaceGridWithSnapshot(grid, targetState);
            return new Dictionary<string, object>
            {
                { "restored_grid_id", newId },
                { "remaining_undo_steps", stack.Count }
            };
        }

        public Dictionary<string, object> Redo(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            List<MyObjectBuilder_CubeGrid> redo;
            if (!_redoStacks.TryGetValue(grid.EntityId, out redo) || redo.Count == 0)
                throw new InvalidOperationException("No redo history available for grid " + grid.DisplayName);

            MyObjectBuilder_CubeGrid targetState = redo[redo.Count - 1];
            redo.RemoveAt(redo.Count - 1);

            List<MyObjectBuilder_CubeGrid> undo;
            if (!_undoStacks.TryGetValue(grid.EntityId, out undo))
            {
                undo = new List<MyObjectBuilder_CubeGrid>();
                _undoStacks[grid.EntityId] = undo;
            }
            undo.Add(SafeGetGridObjectBuilder(grid));

            long newId = ReplaceGridWithSnapshot(grid, targetState);
            return new Dictionary<string, object>
            {
                { "restored_grid_id", newId },
                { "remaining_redo_steps", redo.Count }
            };
        }

        private long ReplaceGridWithSnapshot(IMyCubeGrid currentGrid, MyObjectBuilder_CubeGrid snapshot)
        {
            long oldId = currentGrid.EntityId;
            MatrixD curMat = currentGrid.WorldMatrix;
            snapshot.PositionAndOrientation = new MyPositionAndOrientation(curMat);

            bool stagedOrigStatic;
            bool wasStaged = _stagedWasStatic.TryGetValue(oldId, out stagedOrigStatic);
            if (wasStaged)
            {
                snapshot.IsStatic = true;
            }

            List<MyObjectBuilder_CubeGrid> undoList;
            _undoStacks.TryGetValue(oldId, out undoList);
            List<MyObjectBuilder_CubeGrid> redoList;
            _redoStacks.TryGetValue(oldId, out redoList);

            currentGrid.Close();
            snapshot.EntityId = 0;
            MyAPIGateway.Entities.RemapObjectBuilder(snapshot);
            IMyEntity newEnt = MyAPIGateway.Entities.CreateFromObjectBuilderAndAdd(snapshot);

            if (wasStaged)
            {
                _stagedWasStatic.Remove(oldId);
                _stagedWasStatic[newEnt.EntityId] = stagedOrigStatic;
            }
            if (undoList != null)
            {
                _undoStacks.Remove(oldId);
                _undoStacks[newEnt.EntityId] = undoList;
            }
            if (redoList != null)
            {
                _redoStacks.Remove(oldId);
                _redoStacks[newEnt.EntityId] = redoList;
            }
            return newEnt.EntityId;
        }

        public Dictionary<string, object> ExportGridSbc(Dictionary<string, object> p)
        {
            IMyCubeGrid rootGrid = ParamHelper.ResolveGrid(p);
            var groupGrids = new List<IMyCubeGrid>();
            MyAPIGateway.GridGroups.GetGroup(rootGrid, GridLinkTypeEnum.Mechanical, groupGrids);
            if (!groupGrids.Contains(rootGrid))
                groupGrids.Insert(0, rootGrid);
            else
            {
                groupGrids.Remove(rootGrid);
                groupGrids.Insert(0, rootGrid);
            }

            var obs = new List<MyObjectBuilder_CubeGrid>();
            foreach (IMyCubeGrid g in groupGrids)
            {
                obs.Add(SafeGetGridObjectBuilder(g));
            }

            var defs = new MyObjectBuilder_Definitions();
            var bp = new MyObjectBuilder_ShipBlueprintDefinition
            {
                Id = new SerializableDefinitionId(typeof(MyObjectBuilder_ShipBlueprintDefinition), rootGrid.DisplayName),
                DisplayName = "SpaceEngineersMCP",
                CubeGrids = obs.ToArray()
            };
            defs.ShipBlueprints = new MyObjectBuilder_ShipBlueprintDefinition[] { bp };

            using (var ms = new MemoryStream())
            {
                var xmlSer = new System.Xml.Serialization.XmlSerializer(typeof(MyObjectBuilder_Definitions));
                using (var sw = new StreamWriter(ms, new UTF8Encoding(false)))
                {
                    xmlSer.Serialize(sw, defs);
                    sw.Flush();
                    string xml = Encoding.UTF8.GetString(ms.ToArray());
                    return new Dictionary<string, object>
                    {
                        { "grid_id", rootGrid.EntityId },
                        { "display_name", rootGrid.DisplayName },
                        { "subgrid_count", obs.Count },
                        { "sbc_xml", xml }
                    };
                }
            }
        }
    }
}
