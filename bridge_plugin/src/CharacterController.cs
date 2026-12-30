using System;
using System.Collections;
using System.Collections.Generic;
using Sandbox.Common.ObjectBuilders;
using Sandbox.Definitions;
using Sandbox.Engine.Physics;
using Sandbox.Game;
using Sandbox.Game.Entities;
using Sandbox.Game.Entities.Character;
using Sandbox.Game.Entities.Character.Components;
using Sandbox.Game.Entities.Cube;
using Sandbox.Game.Weapons;
using Sandbox.ModAPI;
using VRage;
using VRage.Game;
using VRage.Game.Entity;
using VRage.Game.ModAPI;
using VRage.Game.ModAPI.Interfaces;
using VRage.ModAPI;
using VRage.ObjectBuilders;
using VRage.Utils;
using VRageMath;

namespace SpaceEngineersMcpBridge
{
    public interface IMultiTickJob
    {
        bool TickOnGameThread(out object result, out string error);
    }

    public partial class CharacterController
    {
        private SubgridAndTurnkey _turnkey;

        public void SetTurnkey(SubgridAndTurnkey tk)
        {
            _turnkey = tk;
        }
        private static readonly string[] WelderSubtypes = new string[]
        {
            "Welder4Item", "Welder3Item", "Welder2Item", "WelderItem"
        };

        private static readonly string[] GrinderSubtypes = new string[]
        {
            "AngleGrinder4Item", "AngleGrinder3Item", "AngleGrinder2Item", "AngleGrinderItem"
        };

        private static readonly string[] DrillSubtypes = new string[]
        {
            "HandDrill4Item", "HandDrill3Item", "HandDrill2Item", "HandDrillItem"
        };

        private readonly Dictionary<long, bool> _buildStabilizedOrigStatic = new Dictionary<long, bool>();

        public static MyCharacter ResolveCharacter(bool exitCockpitIfSeated, bool exitSpectator)
        {
            ParamHelper.EnsureWorldLoaded();
            IMyPlayer player = MyAPIGateway.Session.LocalHumanPlayer;
            if (player == null)
                throw new InvalidOperationException("No local human player found in the active Space Engineers session.");

            if (exitCockpitIfSeated && player.Controller != null && player.Controller.ControlledEntity != null)
            {
                var controlled = player.Controller.ControlledEntity;
                if (!(controlled is IMyCharacter))
                {
                    try
                    {
                        controlled.Use();
                    }
                    catch { }
                }
            }

            var ch = player.Character as MyCharacter;
            if (ch == null || ch.Closed || ch.IsDead)
                throw new InvalidOperationException("Local player character is unavailable or dead. Respawn in-game first.");

            if (exitSpectator && MyAPIGateway.Session.IsCameraUserControlledSpectator)
            {
                try
                {
                    MyAPIGateway.Session.SetCameraController(MyCameraControllerEnum.Entity, ch, null);
                }
                catch { }
            }

            return ch;
        }

        public static Vector3D GetLocalUpVector(Vector3D worldPos, IMyCubeGrid referenceGrid, MyCharacter ch)
        {
            if (MyAPIGateway.GravityProviderSystem != null)
            {
                float mult;
                Vector3 grav = MyAPIGateway.GravityProviderSystem.CalculateNaturalGravityInPoint(worldPos, out mult);
                if (grav.LengthSquared() > 0.01f)
                {
                    return Vector3D.Normalize(new Vector3D(-grav));
                }
            }
            if (referenceGrid != null)
            {
                return referenceGrid.WorldMatrix.Up;
            }
            if (ch != null)
            {
                return ch.WorldMatrix.Up;
            }
            return Vector3D.Up;
        }

        public static void EnsureJetpackAndDampeners(MyCharacter ch, bool enableJetpack, bool enableDampeners)
        {
            if (ch == null) return;
            MyCharacterJetpackComponent jp = ch.JetpackComp;
            if (jp != null)
            {
                if (jp.TurnedOn != enableJetpack)
                {
                    jp.TurnOnJetpack(enableJetpack, false, false);
                }
                if (jp.DampenersTurnedOn != enableDampeners)
                {
                    jp.EnableDampeners(enableDampeners);
                }
            }
        }

        public static void SetCharacterPoseAndAim(MyCharacter ch, Vector3D worldPos, Vector3D upVec, Vector3D? aimTarget)
        {
            if (ch == null) return;
            if (upVec.LengthSquared() < 0.0001)
                upVec = Vector3D.Up;
            upVec = Vector3D.Normalize(upVec);

            Vector3D bodyFwd = ch.WorldMatrix.Forward;
            if (aimTarget.HasValue)
            {
                // Approximate head height (~1.65m along upVec from character feet origin)
                Vector3D approxHead = worldPos + upVec * 1.65;
                Vector3D toTarget = aimTarget.Value - approxHead;
                if (toTarget.LengthSquared() > 0.0001)
                {
                    Vector3D planar = toTarget - upVec * Vector3D.Dot(toTarget, upVec);
                    if (planar.LengthSquared() > 0.0001)
                    {
                        bodyFwd = Vector3D.Normalize(planar);
                    }
                }
            }

            bodyFwd = bodyFwd - upVec * Vector3D.Dot(bodyFwd, upVec);
            if (bodyFwd.LengthSquared() < 0.0001)
            {
                Vector3D fallback = Math.Abs(Vector3D.Dot(Vector3D.Forward, upVec)) < 0.9 ? Vector3D.Forward : Vector3D.Right;
                bodyFwd = fallback - upVec * Vector3D.Dot(fallback, upVec);
            }
            bodyFwd = Vector3D.Normalize(bodyFwd);

            MatrixD newWorld = MatrixD.CreateWorld(worldPos, bodyFwd, upVec);
            ch.PositionComp.SetWorldMatrix(ref newWorld, null, false, true, true, false, false, false);
            if (ch.Physics != null && ch.Physics.CharacterProxy != null)
            {
                ch.Physics.CharacterProxy.SetForwardAndUp(
                    new Vector3((float)bodyFwd.X, (float)bodyFwd.Y, (float)bodyFwd.Z),
                    new Vector3((float)upVec.X, (float)upVec.Y, (float)upVec.Z));
                ch.Physics.CharacterProxy.LinearVelocity = Vector3.Zero;
            }

            if (aimTarget.HasValue)
            {
                AimCharacterHeadAt(ch, aimTarget.Value, upVec, bodyFwd);
            }
        }

        private static readonly System.Reflection.MethodInfo SetHeadXMethod =
            typeof(MyCharacter).GetMethod("SetHeadLocalXAngle", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic);
        private static readonly System.Reflection.MethodInfo SetHeadYMethod =
            typeof(MyCharacter).GetMethod("SetHeadLocalYAngle", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic);

        private static void SetHeadAngles(MyCharacter ch, float pitchX, float yawY)
        {
            if (ch == null) return;
            try
            {
                if (SetHeadYMethod != null) SetHeadYMethod.Invoke(ch, new object[] { yawY });
                if (SetHeadXMethod != null) SetHeadXMethod.Invoke(ch, new object[] { pitchX });
            }
            catch { }
        }

        public static void AimCharacterHeadAt(MyCharacter ch, Vector3D targetWorld, Vector3D upVec, Vector3D bodyFwd)
        {
            if (ch == null) return;
            MatrixD headBase = ch.GetHeadMatrix(false, true, false, false, true);
            Vector3D toTarget = targetWorld - headBase.Translation;
            if (toTarget.LengthSquared() < 0.0001) return;

            Vector3D dir = Vector3D.Normalize(toTarget);
            double sinPitch = Math.Max(-0.98, Math.Min(0.98, Vector3D.Dot(dir, upVec)));
            double pitchRad = Math.Asin(sinPitch);
            float pitchDeg = (float)(pitchRad * (180.0 / Math.PI));

            // Test both conventions directly against GetHeadMatrix(true, true) so aiming is always mathematically exact!
            float bestAngle = 0f;
            double bestDot = -2.0;
            float[] candidates = new float[]
            {
                pitchDeg,
                -pitchDeg,
                (float)pitchRad,
                -(float)pitchRad,
                0f
            };

            for (int i = 0; i < candidates.Length; i++)
            {
                float c = Math.Max(-89f, Math.Min(89f, candidates[i]));
                SetHeadAngles(ch, c, 0f);
                MatrixD hm = ch.GetHeadMatrix(true, true, false, false, true);
                double d = Vector3D.Dot(Vector3D.Normalize(hm.Forward), dir);
                if (d > bestDot)
                {
                    bestDot = d;
                    bestAngle = c;
                }
            }

            SetHeadAngles(ch, bestAngle, 0f);
        }

        public static Vector3I ComputeRotatedBlockSize(Vector3I localSize, Base6Directions.Direction fwd, Base6Directions.Direction up)
        {
            Vector3I f = Base6Directions.GetIntVector(fwd);
            Vector3I u = Base6Directions.GetIntVector(up);
            Vector3I r = new Vector3I(
                f.Y * u.Z - f.Z * u.Y,
                f.Z * u.X - f.X * u.Z,
                f.X * u.Y - f.Y * u.X);
            Vector3I b = new Vector3I(-f.X, -f.Y, -f.Z);

            int dx = Math.Abs(localSize.X * r.X) + Math.Abs(localSize.Y * u.X) + Math.Abs(localSize.Z * b.X);
            int dy = Math.Abs(localSize.X * r.Y) + Math.Abs(localSize.Y * u.Y) + Math.Abs(localSize.Z * b.Y);
            int dz = Math.Abs(localSize.X * r.Z) + Math.Abs(localSize.Y * u.Z) + Math.Abs(localSize.Z * b.Z);
            return new Vector3I(Math.Max(1, dx), Math.Max(1, dy), Math.Max(1, dz));
        }

        public static BoundingBoxD ComputeBlockWorldAABB(IMyCubeGrid grid, Vector3I cellMin, Vector3I cellMax, double extraPaddingM)
        {
            double halfCell = grid.GridSize * 0.5;
            Vector3D[] corners = new Vector3D[]
            {
                grid.GridIntegerToWorld(new Vector3I(cellMin.X, cellMin.Y, cellMin.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMax.X, cellMin.Y, cellMin.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMin.X, cellMax.Y, cellMin.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMax.X, cellMax.Y, cellMin.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMin.X, cellMin.Y, cellMax.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMax.X, cellMin.Y, cellMax.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMin.X, cellMax.Y, cellMax.Z)),
                grid.GridIntegerToWorld(new Vector3I(cellMax.X, cellMax.Y, cellMax.Z))
            };

            BoundingBoxD box = BoundingBoxD.CreateInvalid();
            for (int i = 0; i < corners.Length; i++)
            {
                box = box.Include(corners[i]);
            }
            double inflate = halfCell + extraPaddingM;
            box.Min -= new Vector3D(inflate, inflate, inflate);
            box.Max += new Vector3D(inflate, inflate, inflate);
            return box;
        }

        public static Vector3D ComputeBlockWorldCenter(IMyCubeGrid grid, Vector3I cellMin, Vector3I cellMax)
        {
            Vector3D pMin = grid.GridIntegerToWorld(cellMin);
            Vector3D pMax = grid.GridIntegerToWorld(cellMax);
            return (pMin + pMax) * 0.5;
        }

        public static bool HasAdjacentNeighborOnGrid(IMyCubeGrid grid, Vector3I cellMin, Vector3I cellMax)
        {
            Vector3I[] dirs = new Vector3I[]
            {
                new Vector3I(1, 0, 0), new Vector3I(-1, 0, 0),
                new Vector3I(0, 1, 0), new Vector3I(0, -1, 0),
                new Vector3I(0, 0, 1), new Vector3I(0, 0, -1)
            };

            for (int x = cellMin.X; x <= cellMax.X; x++)
            {
                for (int y = cellMin.Y; y <= cellMax.Y; y++)
                {
                    for (int z = cellMin.Z; z <= cellMax.Z; z++)
                    {
                        Vector3I c = new Vector3I(x, y, z);
                        for (int d = 0; d < dirs.Length; d++)
                        {
                            Vector3I nb = c + dirs[d];
                            if (nb.X >= cellMin.X && nb.X <= cellMax.X &&
                                nb.Y >= cellMin.Y && nb.Y <= cellMax.Y &&
                                nb.Z >= cellMin.Z && nb.Z <= cellMax.Z)
                            {
                                continue;
                            }
                            if (grid.GetCubeBlock(nb) != null)
                                return true;
                        }
                    }
                }
            }
            return false;
        }

        public static Vector3D ComputeStandoffFeetPosition(
            MyCharacter ch,
            IMyCubeGrid grid,
            Vector3I cellMin,
            Vector3I cellMax,
            double desiredClearanceM)
        {
            Vector3D blockCenter = ComputeBlockWorldCenter(grid, cellMin, cellMax);
            Vector3D upVec = GetLocalUpVector(blockCenter, grid, ch);
            double cellM = grid.GridSize;
            Vector3D spanWorld = new Vector3D(
                (cellMax.X - cellMin.X + 1) * cellM * 0.5,
                (cellMax.Y - cellMin.Y + 1) * cellM * 0.5,
                (cellMax.Z - cellMin.Z + 1) * cellM * 0.5);
            double blockRadius = Math.Max(cellM * 0.5, spanWorld.Length());

            // Engineer head is ~1.65m above feet along upVec; pick standoff for head, then subtract 1.65*upVec for feet!
            double headStandDist = blockRadius + Math.Max(1.6, desiredClearanceM);
            BoundingBoxD forbiddenBlockBox = ComputeBlockWorldAABB(grid, cellMin, cellMax, 0.85);

            MatrixD gm = grid.WorldMatrix;
            Vector3D[] rawDirs = new Vector3D[]
            {
                gm.Up,
                Vector3D.Normalize(gm.Up + gm.Right),
                Vector3D.Normalize(gm.Up - gm.Right),
                Vector3D.Normalize(gm.Up + gm.Forward),
                Vector3D.Normalize(gm.Up - gm.Forward),
                gm.Right,
                -gm.Right,
                gm.Forward,
                -gm.Forward,
                Vector3D.Normalize(gm.Right + gm.Forward),
                Vector3D.Normalize(-gm.Right + gm.Forward),
                Vector3D.Normalize(gm.Right - gm.Forward),
                Vector3D.Normalize(-gm.Right - gm.Forward),
                -gm.Up
            };

            Vector3D curFeet = ch.PositionComp.GetPosition();
            Vector3D bestFeet = curFeet;
            double bestScore = double.MaxValue;
            bool foundValid = false;

            for (int i = 0; i < rawDirs.Length; i++)
            {
                Vector3D dir = rawDirs[i];
                for (int distStep = 0; distStep < 3; distStep++)
                {
                    double dist = headStandDist + distStep * 1.1;
                    Vector3D candHead = blockCenter + dir * dist;
                    Vector3D candFeet = candHead - upVec * 1.65;

                    // Lift above planetary terrain if in natural gravity
                    IHitInfo terrainHit;
                    if (MyAPIGateway.Physics != null &&
                        MyAPIGateway.Physics.CastRay(candFeet + upVec * 12.0, candFeet - upVec * 4.0, out terrainHit) &&
                        terrainHit != null && terrainHit.HitEntity is IMyVoxelBase)
                    {
                        double aboveTerrain = Vector3D.Dot(candFeet - terrainHit.Position, upVec);
                        if (aboveTerrain < 0.35)
                        {
                            candFeet = terrainHit.Position + upVec * 0.45;
                            candHead = candFeet + upVec * 1.65;
                        }
                    }

                    // Ensure neither feet nor head nor mid-body intersects target new block volume
                    Vector3D candMid = candFeet + upVec * 0.9;
                    if (forbiddenBlockBox.Contains(candFeet) != ContainmentType.Disjoint ||
                        forbiddenBlockBox.Contains(candMid) != ContainmentType.Disjoint ||
                        forbiddenBlockBox.Contains(candHead) != ContainmentType.Disjoint)
                    {
                        continue;
                    }

                    // Ensure candidate cells on existing grid are empty around astronaut capsule
                    Vector3I cFeet = grid.WorldToGridInteger(candFeet);
                    Vector3I cMid = grid.WorldToGridInteger(candMid);
                    Vector3I cHead = grid.WorldToGridInteger(candHead);
                    if (grid.GetCubeBlock(cFeet) != null ||
                        grid.GetCubeBlock(cMid) != null ||
                        grid.GetCubeBlock(cHead) != null)
                    {
                        continue;
                    }

                    // Check line-of-sight penalty
                    double losPenalty = 0.0;
                    IHitInfo losHit;
                    if (MyAPIGateway.Physics != null &&
                        MyAPIGateway.Physics.CastRay(candHead, blockCenter, out losHit) &&
                        losHit != null)
                    {
                        double hitToCenter = Vector3D.Distance(losHit.Position, blockCenter);
                        if (hitToCenter > blockRadius + 0.6)
                        {
                            losPenalty = 25.0;
                        }
                    }

                    double moveDist = Vector3D.Distance(curFeet, candFeet);
                    // Slight preference for staying above/level rather than underneath unless needed
                    double underPenalty = Vector3D.Dot(dir, upVec) < -0.4 ? 3.0 : 0.0;
                    double score = moveDist + losPenalty + underPenalty + distStep * 1.5;
                    if (score < bestScore)
                    {
                        bestScore = score;
                        bestFeet = candFeet;
                        foundValid = true;
                    }
                }
            }

            if (!foundValid)
            {
                bestFeet = blockCenter + upVec * (blockRadius + 2.5);
            }
            return bestFeet;
        }

        public static bool EnsureToolInInventoryAndEquip(MyCharacter ch, string toolCategoryOrSubtype, bool allowSpawnItem, out string equippedSubtype)
        {
            equippedSubtype = "";
            if (ch == null) return false;

            string req = (toolCategoryOrSubtype ?? "").Trim();
            if (string.IsNullOrEmpty(req) ||
                string.Equals(req, "none", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(req, "hands", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(req, "empty", StringComparison.OrdinalIgnoreCase))
            {
                try
                {
                    if (MyCubeBuilder.Static != null && MyCubeBuilder.Static.IsActivated)
                        MyCubeBuilder.Static.Deactivate();
                }
                catch { }
                ch.SwitchToWeapon((MyDefinitionId?)null, true);
                equippedSubtype = "none";
                return true;
            }

            string[] candidates;
            string lower = req.ToLowerInvariant();
            if (lower == "welder")
                candidates = WelderSubtypes;
            else if (lower == "grinder" || lower == "anglegrinder")
                candidates = GrinderSubtypes;
            else if (lower == "drill" || lower == "handdrill")
                candidates = DrillSubtypes;
            else
                candidates = new string[] { req };

            IMyInventory inv = ((VRage.ModAPI.IMyEntity)ch).GetInventory(0);
            MyDefinitionId chosenDef = default(MyDefinitionId);
            bool foundInInv = false;

            if (inv != null)
            {
                var items = inv.GetItems();
                for (int c = 0; c < candidates.Length && !foundInInv; c++)
                {
                    for (int i = 0; i < items.Count; i++)
                    {
                        var content = items[i].Content;
                        if (content != null && string.Equals(content.SubtypeName, candidates[c], StringComparison.OrdinalIgnoreCase))
                        {
                            chosenDef = new MyDefinitionId(content.TypeId, content.SubtypeName);
                            equippedSubtype = content.SubtypeName;
                            foundInInv = true;
                            break;
                        }
                    }
                }
            }

            if (!foundInInv)
            {
                bool canSpawn = allowSpawnItem || (MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode);
                if (!canSpawn)
                    return false;

                string targetSub = candidates[0];
                var gunOb = (MyObjectBuilder_PhysicalGunObject)MyObjectBuilderSerializer.CreateNewObject(
                    typeof(MyObjectBuilder_PhysicalGunObject), targetSub);
                if (inv != null && gunOb != null)
                {
                    inv.AddItems((MyFixedPoint)1, gunOb, -1);
                    chosenDef = new MyDefinitionId(typeof(MyObjectBuilder_PhysicalGunObject), targetSub);
                    equippedSubtype = targetSub;
                    foundInInv = true;
                }
            }

            if (foundInInv)
            {
                try
                {
                    if (MyCubeBuilder.Static != null && MyCubeBuilder.Static.IsActivated)
                        MyCubeBuilder.Static.Deactivate();
                }
                catch { }

                // Resolve matching weapon definition from physical item definition if needed
                MyDefinitionId weaponDefToEquip = chosenDef;
                MyDefinitionBase physDef;
                if (MyDefinitionManager.Static.TryGetDefinition(chosenDef, out physDef))
                {
                    var handItem = MyDefinitionManager.Static.TryGetHandItemForPhysicalItem(chosenDef);
                    if (handItem != null)
                    {
                        weaponDefToEquip = handItem.PhysicalItemId;
                    }
                }

                ch.SwitchToWeapon(weaponDefToEquip);
                return true;
            }
            return false;
        }

        public static int PullComponentsFromNearbyCargo(MyCharacter ch, IMyCubeGrid sourceGrid, Dictionary<string, int> needed)
        {
            if (ch == null || needed == null || needed.Count == 0) return 0;
            IMyInventory charInv = ((VRage.ModAPI.IMyEntity)ch).GetInventory(0);
            if (charInv == null) return 0;

            var candidateGrids = new List<IMyCubeGrid>();
            if (sourceGrid != null)
            {
                candidateGrids.Add(sourceGrid);
            }
            Vector3D pos = ch.PositionComp.GetPosition();
            var ents = new HashSet<IMyEntity>();
            MyAPIGateway.Entities.GetEntities(ents, e => e is IMyCubeGrid && Vector3D.Distance(e.GetPosition(), pos) < 250.0);
            foreach (IMyEntity e in ents)
            {
                var cg = (IMyCubeGrid)e;
                if (!candidateGrids.Contains(cg))
                    candidateGrids.Add(cg);
            }

            int totalPulled = 0;
            var keys = new List<string>(needed.Keys);
            for (int k = 0; k < keys.Count; k++)
            {
                string compSub = keys[k];
                int stillNeeded = needed[compSub];
                if (stillNeeded <= 0) continue;

                MyDefinitionId compId = new MyDefinitionId(typeof(MyObjectBuilder_Component), compSub);
                MyComponentDefinition compDef = MyDefinitionManager.Static.GetComponentDefinition(compId);
                double unitVol = compDef != null ? compDef.Volume : 0.005;

                for (int gIdx = 0; gIdx < candidateGrids.Count && stillNeeded > 0; gIdx++)
                {
                    var blocks = new List<IMySlimBlock>();
                    candidateGrids[gIdx].GetBlocks(blocks);
                    for (int bIdx = 0; bIdx < blocks.Count && stillNeeded > 0; bIdx++)
                    {
                        IMyCubeBlock fat = blocks[bIdx].FatBlock;
                        if (fat == null || !fat.HasInventory) continue;

                        for (int invIdx = 0; invIdx < fat.InventoryCount && stillNeeded > 0; invIdx++)
                        {
                            IMyInventory srcInv = ((VRage.ModAPI.IMyEntity)fat).GetInventory(invIdx);
                            if (srcInv == null) continue;

                            var items = srcInv.GetItems();
                            for (int itemIdx = items.Count - 1; itemIdx >= 0 && stillNeeded > 0; itemIdx--)
                            {
                                var item = items[itemIdx];
                                if (item.Content == null) continue;
                                if (!string.Equals(item.Content.SubtypeName, compSub, StringComparison.OrdinalIgnoreCase))
                                    continue;

                                double freeVol = Math.Max(0.0, (double)charInv.MaxVolume - (double)charInv.CurrentVolume);
                                int maxFit = unitVol > 0.00001 ? (int)Math.Floor(freeVol / unitVol) : stillNeeded;
                                if (maxFit <= 0 && !MyAPIGateway.Session.CreativeMode)
                                    break;

                                int avail = (int)item.Amount;
                                int take = Math.Min(stillNeeded, Math.Min(avail, MyAPIGateway.Session.CreativeMode ? stillNeeded : maxFit));
                                if (take <= 0) continue;

                                var compOb = (MyObjectBuilder_Component)MyObjectBuilderSerializer.CreateNewObject(
                                    typeof(MyObjectBuilder_Component), compSub);
                                srcInv.RemoveItemsAt(itemIdx, (MyFixedPoint)take, true, false);
                                charInv.AddItems((MyFixedPoint)take, compOb, -1);

                                stillNeeded -= take;
                                needed[compSub] = stillNeeded;
                                totalPulled += take;
                            }
                        }
                    }
                }
            }

            return totalPulled;
        }

        public static int SpawnMissingComponentsIntoInventory(MyCharacter ch, Dictionary<string, int> needed, bool respectVolumeLimit)
        {
            if (ch == null || needed == null || needed.Count == 0) return 0;
            IMyInventory charInv = ((VRage.ModAPI.IMyEntity)ch).GetInventory(0);
            if (charInv == null) return 0;

            int spawned = 0;
            var keys = new List<string>(needed.Keys);
            for (int i = 0; i < keys.Count; i++)
            {
                string sub = keys[i];
                int req = needed[sub];
                if (req <= 0) continue;

                int toAdd = req;
                if (respectVolumeLimit && !MyAPIGateway.Session.CreativeMode)
                {
                    MyDefinitionId cid = new MyDefinitionId(typeof(MyObjectBuilder_Component), sub);
                    MyComponentDefinition cdef = MyDefinitionManager.Static.GetComponentDefinition(cid);
                    double uVol = cdef != null ? cdef.Volume : 0.005;
                    double freeVol = Math.Max(0.0, (double)charInv.MaxVolume - (double)charInv.CurrentVolume);
                    int fit = uVol > 0.00001 ? (int)Math.Floor(freeVol / uVol) : req;
                    toAdd = Math.Max(0, Math.Min(req, fit));
                }

                if (toAdd <= 0) continue;
                var compOb = (MyObjectBuilder_Component)MyObjectBuilderSerializer.CreateNewObject(
                    typeof(MyObjectBuilder_Component), sub);
                if (compOb != null)
                {
                    charInv.AddItems((MyFixedPoint)toAdd, compOb, -1);
                    needed[sub] -= toAdd;
                    spawned += toAdd;
                }
            }
            return spawned;
        }

        public Dictionary<string, object> GetCharacterState(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            IMyPlayer player = MyAPIGateway.Session.LocalHumanPlayer;
            if (player == null)
                throw new InvalidOperationException("No local human player in session.");

            var controlled = player.Controller != null ? player.Controller.ControlledEntity : null;
            bool inCockpit = controlled != null && !(controlled is IMyCharacter);
            var ch = player.Character as MyCharacter;
            if (ch == null)
            {
                return new Dictionary<string, object>
                {
                    { "character_available", false },
                    { "in_cockpit", inCockpit },
                    { "controlled_entity", controlled != null ? controlled.Entity.GetType().Name : null }
                };
            }

            Vector3D pos = ch.PositionComp.GetPosition();
            MatrixD wm = ch.WorldMatrix;
            MatrixD hm = ch.GetHeadMatrix(true, true, false, false, true);
            Vector3 vel = (ch.Physics != null) ? ch.Physics.LinearVelocity : Vector3.Zero;

            string toolType = "none";
            string toolSub = "";
            if (ch.EquippedTool != null)
            {
                toolType = ch.EquippedTool.GetType().Name;
                var gun = ch.CurrentWeapon;
                if (gun != null)
                {
                    toolSub = gun.DefinitionId.SubtypeName ?? "";
                }
            }

            bool cbActive = MyCubeBuilder.Static != null && MyCubeBuilder.Static.IsActivated;
            string cbBlock = (cbActive && MyCubeBuilder.Static.CurrentBlockDefinition != null)
                ? (MyCubeBuilder.Static.CurrentBlockDefinition.Id.TypeId.ToString().Replace("MyObjectBuilder_", "") + "/" +
                   MyCubeBuilder.Static.CurrentBlockDefinition.Id.SubtypeName)
                : null;

            float h2Level = 0f;
            try
            {
                h2Level = ((IMyCharacter)ch).GetSuitGasFillLevel(MyDefinitionId.Parse("MyObjectBuilder_GasProperties/Hydrogen"));
            }
            catch { }

            var invSummary = BuildInventoryDict(((VRage.ModAPI.IMyEntity)ch).GetInventory(0));

            return new Dictionary<string, object>
            {
                { "character_available", true },
                { "is_dead", ch.IsDead },
                { "in_cockpit", inCockpit },
                { "is_in_spectator", MyAPIGateway.Session.IsCameraUserControlledSpectator },
                { "position", ParamHelper.ToArray(pos) },
                { "forward", ParamHelper.ToArray(wm.Forward) },
                { "up", ParamHelper.ToArray(wm.Up) },
                { "head_position", ParamHelper.ToArray(hm.Translation) },
                { "head_forward", ParamHelper.ToArray(hm.Forward) },
                { "head_pitch_deg", Math.Round(ch.HeadLocalXAngle, 2) },
                { "linear_velocity", new double[] { Math.Round(vel.X, 3), Math.Round(vel.Y, 3), Math.Round(vel.Z, 3) } },
                { "speed_mps", Math.Round(vel.Length(), 3) },
                { "jetpack_running", ch.JetpackRunning },
                { "dampeners_enabled", ch.DampenersEnabled },
                { "lights_enabled", ch.LightEnabled },
                { "helmet_enabled", ((VRage.Game.ModAPI.Interfaces.IMyControllableEntity)ch).EnabledHelmet },
                { "is_crouching", ch.IsCrouching },
                { "suit_energy_level", Math.Round(ch.SuitEnergyLevel, 4) },
                { "oxygen_level", Math.Round(ch.OxygenLevel, 4) },
                { "environment_oxygen_level", Math.Round(ch.EnvironmentOxygenLevel, 4) },
                { "hydrogen_level", Math.Round(h2Level, 4) },
                { "health", (ch.StatComp != null && ch.StatComp.Health != null) ? Math.Round(ch.StatComp.Health.Value, 2) : 100.0 },
                { "equipped_tool_class", toolType },
                { "equipped_tool_subtype", toolSub },
                { "cube_builder_active", cbActive },
                { "cube_builder_block", cbBlock },
                { "inventory", invSummary }
            };
        }

        public static Dictionary<string, object> BuildInventoryDict(IMyInventory inv)
        {
            if (inv == null)
                return new Dictionary<string, object> { { "available", false } };

            var itemsOut = new List<Dictionary<string, object>>();
            var items = inv.GetItems();
            for (int i = 0; i < items.Count; i++)
            {
                var content = items[i].Content;
                if (content == null) continue;
                string tStr = content.TypeId.ToString().Replace("MyObjectBuilder_", "");
                string sStr = content.SubtypeName ?? "";
                itemsOut.Add(new Dictionary<string, object>
                {
                    { "type_id", tStr },
                    { "subtype_name", sStr },
                    { "key", tStr + "/" + sStr },
                    { "amount", Math.Round((double)items[i].Amount, 3) }
                });
            }

            double curVolL = Math.Round((double)inv.CurrentVolume * 1000.0, 2);
            double maxVolL = Math.Round((double)inv.MaxVolume * 1000.0, 2);
            return new Dictionary<string, object>
            {
                { "available", true },
                { "current_volume_liters", curVolL },
                { "max_volume_liters", maxVolL },
                { "fill_ratio", maxVolL > 0 ? Math.Round(curVolL / maxVolL, 4) : 0.0 },
                { "current_mass_kg", Math.Round((double)inv.CurrentMass, 2) },
                { "item_stacks_count", itemsOut.Count },
                { "items", itemsOut }
            };
        }

        public Dictionary<string, object> EquipToolOrBlock(Dictionary<string, object> p)
        {
            MyCharacter ch = ResolveCharacter(
                ParamHelper.GetBool(p, "exit_cockpit", true),
                ParamHelper.GetBool(p, "exit_spectator", true));

            string blockSub = ParamHelper.GetString(p, "block_subtype", "");
            string blockType = ParamHelper.GetString(p, "block_type_id", "");
            string toolReq = ParamHelper.GetString(p, "tool", "");
            bool allowSpawn = ParamHelper.GetBool(p, "ensure_in_inventory", true);

            string equippedSub = "";
            bool toolOk = true;
            if (!string.IsNullOrEmpty(toolReq))
            {
                toolOk = EnsureToolInInventoryAndEquip(ch, toolReq, allowSpawn, out equippedSub);
                if (!toolOk)
                    throw new InvalidOperationException("Requested tool '" + toolReq + "' is not in character inventory and spawning was disabled.");
            }

            string activatedBlock = null;
            if (!string.IsNullOrEmpty(blockSub) || !string.IsNullOrEmpty(blockType))
            {
                MyCubeBlockDefinition foundDef = FindCubeBlockDefinition(blockType, blockSub);
                if (foundDef == null)
                    throw new ArgumentException("Could not find block definition for '" + blockType + "/" + blockSub + "'.");

                if (MyCubeBuilder.Static != null)
                {
                    MyCubeBuilder.Static.Activate(foundDef.Id);
                    activatedBlock = foundDef.Id.TypeId.ToString().Replace("MyObjectBuilder_", "") + "/" + foundDef.Id.SubtypeName;
                }
            }

            return new Dictionary<string, object>
            {
                { "ok", true },
                { "equipped_tool", equippedSub },
                { "activated_cube_builder_block", activatedBlock },
                { "cube_builder_active", MyCubeBuilder.Static != null && MyCubeBuilder.Static.IsActivated }
            };
        }

        public static MyCubeBlockDefinition FindCubeBlockDefinition(string typeIdStr, string subtypeName)
        {
            if (!string.IsNullOrEmpty(typeIdStr))
            {
                string fullType = typeIdStr.StartsWith("MyObjectBuilder_") ? typeIdStr : ("MyObjectBuilder_" + typeIdStr);
                MyObjectBuilderType obType;
                if (MyObjectBuilderType.TryParse(fullType, out obType))
                {
                    var id = new MyDefinitionId(obType, subtypeName ?? "");
                    MyCubeBlockDefinition def;
                    if (MyDefinitionManager.Static.TryGetCubeBlockDefinition(id, out def))
                        return def;
                }
            }

            if (!string.IsNullOrEmpty(subtypeName))
            {
                int slash = subtypeName.IndexOf('/');
                if (slash > 0)
                {
                    return FindCubeBlockDefinition(subtypeName.Substring(0, slash), subtypeName.Substring(slash + 1));
                }

                foreach (MyDefinitionBase d in MyDefinitionManager.Static.GetAllDefinitions())
                {
                    var cb = d as MyCubeBlockDefinition;
                    if (cb != null && string.Equals(cb.Id.SubtypeName, subtypeName, StringComparison.OrdinalIgnoreCase))
                        return cb;
                }
            }
            return null;
        }

        public Dictionary<string, object> ManageCharacterInventory(Dictionary<string, object> p)
        {
            MyCharacter ch = ResolveCharacter(true, false);
            IMyInventory inv = ((VRage.ModAPI.IMyEntity)ch).GetInventory(0);
            string action = ParamHelper.GetString(p, "action", "inspect").ToLowerInvariant();

            var itemsMap = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            var rawItems = (p != null && p.ContainsKey("items")) ? (p["items"] as Dictionary<string, object>) : null;
            if (rawItems != null)
            {
                foreach (var kv in rawItems)
                {
                    itemsMap[kv.Key] = Math.Max(0, Convert.ToInt32(kv.Value));
                }
            }

            int affected = 0;
            if (action == "stock_items" || action == "spawn_items")
            {
                bool canSpawn = ParamHelper.GetBool(p, "allow_spawn", true);
                if (!canSpawn && !MyAPIGateway.Session.CreativeMode &&
                    !MyAPIGateway.Session.IsUserAdmin(MyAPIGateway.Session.LocalHumanPlayer.SteamUserId))
                {
                    throw new InvalidOperationException("Spawning inventory items requires allow_spawn=true or Creative/Admin privileges. Use action='withdraw_from_cargo' in pure Survival.");
                }

                foreach (var kv in itemsMap)
                {
                    string key = kv.Key;
                    int qty = kv.Value;
                    if (qty <= 0) continue;

                    MyObjectBuilder_PhysicalObject physOb = CreatePhysicalItemObjectBuilder(key);
                    if (physOb != null && inv != null)
                    {
                        inv.AddItems((MyFixedPoint)qty, physOb, -1);
                        affected += qty;
                    }
                }
            }
            else if (action == "withdraw_from_cargo")
            {
                IMyCubeGrid srcGrid = null;
                if (p != null && (p.ContainsKey("grid_id") || p.ContainsKey("grid_name")))
                    srcGrid = ParamHelper.ResolveGrid(p);
                affected = PullComponentsFromNearbyCargo(ch, srcGrid, itemsMap);
            }
            else if (action == "clear_components")
            {
                if (inv != null)
                {
                    var cur = inv.GetItems();
                    for (int i = cur.Count - 1; i >= 0; i--)
                    {
                        if (cur[i].Content is MyObjectBuilder_Component)
                        {
                            affected += (int)cur[i].Amount;
                            inv.RemoveItemsAt(i, null, true, false);
                        }
                    }
                }
            }

            return new Dictionary<string, object>
            {
                { "action", action },
                { "items_transferred_or_added", affected },
                { "unfulfilled_items", itemsMap },
                { "inventory", BuildInventoryDict(inv) }
            };
        }

        private static MyObjectBuilder_PhysicalObject CreatePhysicalItemObjectBuilder(string keyOrSubtype)
        {
            string typePart = "";
            string subPart = keyOrSubtype;
            int slash = keyOrSubtype.IndexOf('/');
            if (slash > 0)
            {
                typePart = keyOrSubtype.Substring(0, slash);
                subPart = keyOrSubtype.Substring(slash + 1);
            }

            if (string.Equals(typePart, "PhysicalGunObject", StringComparison.OrdinalIgnoreCase) ||
                subPart.EndsWith("Item", StringComparison.OrdinalIgnoreCase))
            {
                return (MyObjectBuilder_PhysicalObject)MyObjectBuilderSerializer.CreateNewObject(
                    typeof(MyObjectBuilder_PhysicalGunObject), subPart);
            }

            if (string.Equals(subPart, "HydrogenBottle", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(subPart, "OxygenBottle", StringComparison.OrdinalIgnoreCase))
            {
                MyObjectBuilderType gasType = MyObjectBuilderType.Parse("MyObjectBuilder_GasContainerObject");
                var bottle = (MyObjectBuilder_PhysicalObject)MyObjectBuilderSerializer.CreateNewObject(gasType, subPart);
                if (bottle != null)
                {
                    System.Reflection.FieldInfo gf = bottle.GetType().GetField("GasLevel");
                    if (gf != null) gf.SetValue(bottle, 1.0f);
                }
                return bottle;
            }

            return (MyObjectBuilder_PhysicalObject)MyObjectBuilderSerializer.CreateNewObject(
                typeof(MyObjectBuilder_Component), subPart);
        }

        public object ControlCharacter(Dictionary<string, object> p)
        {
            MyCharacter ch = ResolveCharacter(
                ParamHelper.GetBool(p, "exit_cockpit", true),
                ParamHelper.GetBool(p, "exit_spectator", true));

            if (p != null)
            {
                if (p.ContainsKey("jetpack") && p["jetpack"] != null)
                {
                    bool jp = ParamHelper.GetBool(p, "jetpack", true);
                    EnsureJetpackAndDampeners(ch, jp, ch.DampenersEnabled);
                }
                if (p.ContainsKey("dampeners") && p["dampeners"] != null)
                {
                    bool dmp = ParamHelper.GetBool(p, "dampeners", true);
                    EnsureJetpackAndDampeners(ch, ch.JetpackRunning, dmp);
                }
                if (p.ContainsKey("lights") && p["lights"] != null)
                {
                    bool wantLights = ParamHelper.GetBool(p, "lights", false);
                    if (ch.LightEnabled != wantLights)
                        ch.EnableLights(wantLights);
                }
                if (p.ContainsKey("helmet") && p["helmet"] != null)
                {
                    bool wantHelmet = ParamHelper.GetBool(p, "helmet", true);
                    var ctrl = (VRage.Game.ModAPI.Interfaces.IMyControllableEntity)ch;
                    if (ctrl.EnabledHelmet != wantHelmet)
                        ctrl.SwitchHelmet();
                }
                if (p.ContainsKey("crouch") && p["crouch"] != null)
                {
                    bool wantCrouch = ParamHelper.GetBool(p, "crouch", false);
                    if (ch.IsCrouching != wantCrouch)
                        ch.Crouch();
                }
            }

            Vector3D? targetPos = null;
            if (p != null && p.ContainsKey("position") && p["position"] != null)
            {
                targetPos = ParamHelper.GetVec3D(p["position"], ch.PositionComp.GetPosition());
            }
            else if (p != null && p.ContainsKey("relative_offset") && p["relative_offset"] != null)
            {
                // [right, up, forward] relative to character orientation
                Vector3D rel = ParamHelper.GetVec3D(p["relative_offset"], Vector3D.Zero);
                MatrixD wm = ch.WorldMatrix;
                targetPos = ch.PositionComp.GetPosition() + wm.Right * rel.X + wm.Up * rel.Y + wm.Forward * rel.Z;
            }

            Vector3D? lookAt = null;
            IMyCubeGrid refGrid = null;
            if (p != null && (p.ContainsKey("grid_id") || p.ContainsKey("grid_name")))
            {
                refGrid = ParamHelper.ResolveGrid(p);
                if (p.ContainsKey("target_cell") && p["target_cell"] != null)
                {
                    Vector3I cell = ParamHelper.GetVec3I(p["target_cell"], Vector3I.Zero);
                    lookAt = refGrid.GridIntegerToWorld(cell);
                    if (!targetPos.HasValue && ParamHelper.GetBool(p, "move_to_cell_standoff", false))
                    {
                        double clr = ParamHelper.GetDouble(p, "standoff_distance", 2.0);
                        targetPos = ComputeStandoffFeetPosition(ch, refGrid, cell, cell, clr);
                    }
                }
            }
            if (p != null && p.ContainsKey("look_at") && p["look_at"] != null)
            {
                lookAt = ParamHelper.GetVec3D(p["look_at"], Vector3D.Zero);
            }

            string moveMode = ParamHelper.GetString(p, "move_mode", "fly").ToLowerInvariant();
            double speedMps = Math.Max(1.0, Math.Min(35.0, ParamHelper.GetDouble(p, "speed_mps", 9.0)));

            if (!targetPos.HasValue)
            {
                if (lookAt.HasValue)
                {
                    Vector3D cur = ch.PositionComp.GetPosition();
                    Vector3D upVec = GetLocalUpVector(cur, refGrid, ch);
                    SetCharacterPoseAndAim(ch, cur, upVec, lookAt);
                }
                return GetCharacterState(p);
            }

            if (moveMode == "teleport" || moveMode == "instant")
            {
                EnsureJetpackAndDampeners(ch, true, true);
                Vector3D upVec = GetLocalUpVector(targetPos.Value, refGrid, ch);
                SetCharacterPoseAndAim(ch, targetPos.Value, upVec, lookAt);
                return GetCharacterState(p);
            }

            bool? requestedJetpack = null;
            if (p != null && p.ContainsKey("jetpack") && p["jetpack"] != null)
            {
                requestedJetpack = ParamHelper.GetBool(p, "jetpack", true);
            }
            return new CharacterFlightJob(this, ch, targetPos.Value, lookAt, refGrid, speedMps, moveMode == "walk", requestedJetpack);
        }

        public Dictionary<string, object> InspectGridBuildState(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            var blocks = new List<IMySlimBlock>();
            grid.GetBlocks(blocks);

            int fullIntegrityCount = 0;
            int incompleteCount = 0;
            double sumIntegrity = 0.0;
            double sumMaxIntegrity = 0.0;
            var totalMissingComps = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            var blockList = new List<Dictionary<string, object>>();

            for (int i = 0; i < blocks.Count; i++)
            {
                IMySlimBlock b = blocks[i];
                string tStr = b.BlockDefinition.Id.TypeId.ToString().Replace("MyObjectBuilder_", "");
                string sStr = b.BlockDefinition.Id.SubtypeName ?? "";
                bool isFull = b.IsFullIntegrity;
                if (isFull) fullIntegrityCount++;
                else incompleteCount++;

                sumIntegrity += b.Integrity;
                sumMaxIntegrity += Math.Max(1.0, b.MaxIntegrity);

                var missing = new Dictionary<string, int>();
                if (!isFull)
                {
                    b.GetMissingComponents(missing);
                    foreach (var kv in missing)
                    {
                        int prev;
                        totalMissingComps[kv.Key] = (totalMissingComps.TryGetValue(kv.Key, out prev) ? prev : 0) + kv.Value;
                    }
                }

                var term = b.FatBlock as IMyTerminalBlock;
                var func = b.FatBlock as Sandbox.ModAPI.Ingame.IMyFunctionalBlock;
                bool isFunc = b.FatBlock != null ? b.FatBlock.IsFunctional : isFull;

                blockList.Add(new Dictionary<string, object>
                {
                    { "type_id", tStr },
                    { "subtype_name", sStr },
                    { "key", tStr + "/" + sStr },
                    { "min", ParamHelper.ToArray(b.Min) },
                    { "max", ParamHelper.ToArray(b.Max) },
                    { "forward", b.Orientation.Forward.ToString() },
                    { "up", b.Orientation.Up.ToString() },
                    { "build_ratio", Math.Round(b.BuildLevelRatio, 4) },
                    { "integrity_ratio", b.MaxIntegrity > 0 ? Math.Round(b.Integrity / b.MaxIntegrity, 4) : 1.0 },
                    { "integrity", Math.Round(b.Integrity, 2) },
                    { "max_integrity", Math.Round(b.MaxIntegrity, 2) },
                    { "is_full_integrity", isFull },
                    { "is_functional", isFunc },
                    { "enabled", func != null ? (object)func.Enabled : null },
                    { "custom_name", term != null ? term.CustomName : null },
                    { "missing_components", missing }
                });
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "display_name", grid.DisplayName },
                { "grid_size", grid.GridSizeEnum.ToString() },
                { "is_static", grid.IsStatic },
                { "total_blocks", blocks.Count },
                { "full_integrity_blocks", fullIntegrityCount },
                { "incomplete_blocks", incompleteCount },
                { "overall_integrity_ratio", sumMaxIntegrity > 0 ? Math.Round(sumIntegrity / sumMaxIntegrity, 4) : 1.0 },
                { "all_blocks_welded", blocks.Count > 0 && incompleteCount == 0 },
                { "total_missing_components", totalMissingComps },
                { "blocks", blockList }
            };
        }

        public void SetBuildStabilization(IMyCubeGrid grid, bool freeze)
        {
            if (grid == null) return;
            if (freeze)
            {
                if (!_buildStabilizedOrigStatic.ContainsKey(grid.EntityId))
                    _buildStabilizedOrigStatic[grid.EntityId] = grid.IsStatic;

                if (!grid.IsStatic)
                {
                    if (grid.Physics != null)
                    {
                        grid.Physics.LinearVelocity = Vector3.Zero;
                        grid.Physics.AngularVelocity = Vector3.Zero;
                    }
                    grid.IsStatic = true;
                }
            }
            else
            {
                bool origStatic;
                if (_buildStabilizedOrigStatic.TryGetValue(grid.EntityId, out origStatic))
                {
                    _buildStabilizedOrigStatic.Remove(grid.EntityId);
                    if (!origStatic)
                    {
                        grid.IsStatic = false;
                        if (grid.Physics != null)
                        {
                            grid.Physics.LinearVelocity = Vector3.Zero;
                            grid.Physics.AngularVelocity = Vector3.Zero;
                        }
                    }
                }
            }
        }

        public object ManualBuildSequence(Dictionary<string, object> p)
        {
            return new ManualBuildSequenceJob(this, p);
        }

        public object ManualWeldBlocks(Dictionary<string, object> p)
        {
            return new ManualWeldOrGrindJob(this, p, false);
        }

        public object ManualGrindBlocks(Dictionary<string, object> p)
        {
            return new ManualWeldOrGrindJob(this, p, true);
        }
    }

    internal class CharacterFlightJob : IMultiTickJob
    {
        private readonly CharacterController _ctrl;
        private readonly MyCharacter _ch;
        private readonly Vector3D _targetFeet;
        private readonly Vector3D? _lookAt;
        private readonly IMyCubeGrid _refGrid;
        private readonly double _speedMps;
        private readonly bool _walkMode;
        private readonly bool? _finalJetpack;
        private int _ticks;
        private const int MaxFlightTicks = 600; // 10 seconds safety cap

        public CharacterFlightJob(
            CharacterController ctrl,
            MyCharacter ch,
            Vector3D targetFeet,
            Vector3D? lookAt,
            IMyCubeGrid refGrid,
            double speedMps,
            bool walkMode,
            bool? finalJetpack = null)
        {
            _ctrl = ctrl;
            _ch = ch;
            _targetFeet = targetFeet;
            _lookAt = lookAt;
            _refGrid = refGrid;
            _speedMps = speedMps;
            _walkMode = walkMode;
            _finalJetpack = finalJetpack;

            if (!walkMode)
                CharacterController.EnsureJetpackAndDampeners(_ch, true, true);
        }

        public bool TickOnGameThread(out object result, out string error)
        {
            result = null;
            error = null;

            if (_ch == null || _ch.Closed || _ch.IsDead)
            {
                error = "Character died or became unavailable during movement.";
                return true;
            }

            _ticks++;
            Vector3D cur = _ch.PositionComp.GetPosition();
            Vector3D delta = _targetFeet - cur;
            double dist = delta.Length();
            double stepDist = _speedMps / 60.0;

            Vector3D upVec = CharacterController.GetLocalUpVector(cur, _refGrid, _ch);
            Vector3D aimPt = _lookAt.HasValue ? _lookAt.Value : (_targetFeet + upVec * 1.65);

            if (dist <= Math.Max(0.12, stepDist * 1.2) || _ticks >= MaxFlightTicks)
            {
                CharacterController.SetCharacterPoseAndAim(_ch, _targetFeet, upVec, _lookAt);
                if (_finalJetpack.HasValue)
                {
                    CharacterController.EnsureJetpackAndDampeners(_ch, _finalJetpack.Value, _ch.DampenersEnabled);
                }
                var st = _ctrl.GetCharacterState(null);
                st["flight_ticks"] = _ticks;
                st["arrived"] = true;
                result = st;
                return true;
            }

            Vector3D nextPos = cur + (delta / dist) * stepDist;
            CharacterController.SetCharacterPoseAndAim(_ch, nextPos, upVec, aimPt);
            if (_ch.Physics != null && _ch.Physics.CharacterProxy != null)
            {
                Vector3 vel = new Vector3(
                    (float)((delta.X / dist) * _speedMps),
                    (float)((delta.Y / dist) * _speedMps),
                    (float)((delta.Z / dist) * _speedMps));
                _ch.Physics.CharacterProxy.LinearVelocity = vel;
            }
            return false;
        }
    }

    internal class ManualBuildSequenceJob : IMultiTickJob
    {
        private enum StepPhase
        {
            SelectNextBlock,
            FlyingToStandoff,
            PlaceFrame,
            WeldingBlock,
            Finished
        }

        private readonly CharacterController _ctrl;
        private readonly Dictionary<string, object> _params;
        private readonly MyCharacter _ch;
        private IMyCubeGrid _grid;
        private readonly List<Dictionary<string, object>> _blocks;
        private readonly string _moveMode;
        private readonly double _flySpeedMps;
        private readonly bool _asUnweldedFrame;
        private readonly bool _weldToFull;
        private readonly int _weldTicksPerBlock;
        private readonly bool _requireAdjacent;
        private readonly bool _overwrite;
        private readonly bool _autoStockComponents;
        private readonly bool _pullFromCargo;
        private readonly bool _stabilizeGrid;
        private readonly bool _releaseStabilizationAtEnd;

        private int _index = -1;
        private StepPhase _phase = StepPhase.SelectNextBlock;
        private Dictionary<string, object> _curSpec;
        private MyCubeBlockDefinition _curDef;
        private Vector3I _curMin;
        private Vector3I _curMax;
        private Base6Directions.Direction _curFwd;
        private Base6Directions.Direction _curUp;
        private Vector3D _targetStandoffFeet;
        private Vector3D _targetBlockCenter;
        private IMySlimBlock _activeSlim;
        private int _phaseTicks;
        private int _weldTickCounter;
        private int _retryCount;

        private int _placedCount;
        private int _weldedCount;
        private int _alreadyCompleteCount;
        private readonly List<Dictionary<string, object>> _blockLogs = new List<Dictionary<string, object>>();
        private readonly List<Dictionary<string, object>> _failures = new List<Dictionary<string, object>>();

        public ManualBuildSequenceJob(CharacterController ctrl, Dictionary<string, object> p)
        {
            _ctrl = ctrl;
            _params = p ?? new Dictionary<string, object>();
            _ch = CharacterController.ResolveCharacter(true, true);

            var rawList = _params.ContainsKey("blocks") ? (_params["blocks"] as IList) : null;
            _blocks = new List<Dictionary<string, object>>();
            if (rawList != null)
            {
                for (int i = 0; i < rawList.Count; i++)
                {
                    var d = rawList[i] as Dictionary<string, object>;
                    if (d != null) _blocks.Add(d);
                }
            }
            if (_blocks.Count == 0)
                throw new ArgumentException("character_build_sequence requires a non-empty 'blocks' array.");

            _moveMode = ParamHelper.GetString(_params, "move_mode", "fly").ToLowerInvariant();
            _flySpeedMps = Math.Max(1.5, Math.Min(40.0, ParamHelper.GetDouble(_params, "fly_speed_mps", 10.0)));
            _asUnweldedFrame = ParamHelper.GetBool(_params, "as_unwelded_frame", true);
            _weldToFull = ParamHelper.GetBool(_params, "weld_to_full", true);
            _weldTicksPerBlock = Math.Max(1, Math.Min(300, ParamHelper.GetInt(_params, "weld_ticks_per_block", 12)));
            _requireAdjacent = ParamHelper.GetBool(_params, "require_adjacent", true);
            _overwrite = ParamHelper.GetBool(_params, "overwrite", false);
            _autoStockComponents = ParamHelper.GetBool(_params, "auto_stock_components", true);
            _pullFromCargo = ParamHelper.GetBool(_params, "pull_from_cargo", true);
            _stabilizeGrid = ParamHelper.GetBool(_params, "stabilize_during_build", true);
            _releaseStabilizationAtEnd = ParamHelper.GetBool(_params, "release_stabilization_when_done", false);

            CharacterController.EnsureJetpackAndDampeners(_ch, true, true);
            if (!_ch.LightEnabled)
            {
                try { _ch.EnableLights(true); } catch { }
            }

            bool createNew = ParamHelper.GetBool(_params, "create_new_grid", false);
            if (!createNew && (_params.ContainsKey("grid_id") || _params.ContainsKey("grid_name")))
            {
                _grid = ParamHelper.ResolveGrid(_params);
                if (_stabilizeGrid)
                    _ctrl.SetBuildStabilization(_grid, true);
            }
        }

        public bool TickOnGameThread(out object result, out string error)
        {
            result = null;
            error = null;

            if (_ch == null || _ch.Closed || _ch.IsDead)
            {
                error = "Character died or closed during manual build sequence.";
                return true;
            }

            try
            {
                // Allow fast-mode sub-stepping if move_mode == teleport & weldTicksPerBlock == 1, otherwise 1 tick per simulation frame!
                int maxTransitionsThisFrame = (_moveMode == "teleport" && _weldTicksPerBlock <= 2) ? 8 : 3;
                for (int step = 0; step < maxTransitionsThisFrame; step++)
                {
                    if (_phase == StepPhase.SelectNextBlock)
                    {
                        _index++;
                        _retryCount = 0;
                        if (_index >= _blocks.Count)
                        {
                            _phase = StepPhase.Finished;
                            break;
                        }

                        _curSpec = _blocks[_index];
                        string tId = ParamHelper.GetString(_curSpec, "type_id", "");
                        string sId = ParamHelper.GetString(_curSpec, "subtype_name", ParamHelper.GetString(_curSpec, "subtype", ""));
                        _curDef = CharacterController.FindCubeBlockDefinition(tId, sId);
                        if (_curDef == null)
                        {
                            RecordFailure("Unknown block definition '" + tId + "/" + sId + "'");
                            continue;
                        }

                        _curMin = _curSpec.ContainsKey("min") ? ParamHelper.GetVec3I(_curSpec["min"], Vector3I.Zero) : Vector3I.Zero;
                        _curFwd = ParamHelper.ParseDirection(ParamHelper.GetString(_curSpec, "forward", "Forward"), Base6Directions.Direction.Forward);
                        _curUp = ParamHelper.ParseDirection(ParamHelper.GetString(_curSpec, "up", "Up"), Base6Directions.Direction.Up);
                        Vector3I rotSize = CharacterController.ComputeRotatedBlockSize(_curDef.Size, _curFwd, _curUp);
                        _curMax = _curMin + rotSize - Vector3I.One;

                        if (_grid == null)
                        {
                            // Character starts a brand new ship/station grid manually in front of them!
                            Vector3D charPos = _ch.PositionComp.GetPosition();
                            Vector3D upVec = CharacterController.GetLocalUpVector(charPos, null, _ch);
                            Vector3D fwdVec = _ch.WorldMatrix.Forward - upVec * Vector3D.Dot(_ch.WorldMatrix.Forward, upVec);
                            if (fwdVec.LengthSquared() < 0.001) fwdVec = Vector3D.Forward;
                            fwdVec = Vector3D.Normalize(fwdVec);

                            bool wantStatic = ParamHelper.GetBool(_params, "is_static", false);
                            double cellSize = _curDef.CubeSize == MyCubeSize.Large ? 2.5 : 0.5;
                            bool groundFlushStart = !wantStatic && !_stabilizeGrid;
                            double hoverClearance = wantStatic
                                ? 0.3
                                : (groundFlushStart ? ((0.5 - _curMin.Y) * cellSize + 0.03) : 3.5);
                            double distAhead = _curDef.CubeSize == MyCubeSize.Large ? 6.0 : 3.5;
                            Vector3D spawnPos = (_params.ContainsKey("position") && _params["position"] != null)
                                ? ParamHelper.GetVec3D(_params["position"], charPos + fwdVec * distAhead + upVec * hoverClearance)
                                : (charPos + fwdVec * distAhead + upVec * hoverClearance);

                            // Align safely to terrain or static landing pad surface
                            IHitInfo gHit;
                            if (MyAPIGateway.Physics != null &&
                                MyAPIGateway.Physics.CastRay(spawnPos + upVec * 30.0, spawnPos - upVec * 30.0, out gHit) &&
                                gHit != null && (gHit.HitEntity is IMyVoxelBase || (gHit.HitEntity is IMyCubeGrid && ((IMyCubeGrid)gHit.HitEntity).IsStatic)))
                            {
                                if (groundFlushStart && !(_params.ContainsKey("position") && _params["position"] != null))
                                {
                                    spawnPos = gHit.Position + upVec * hoverClearance;
                                }
                                else
                                {
                                    double h = Vector3D.Dot(spawnPos - gHit.Position, upVec);
                                    if (h < hoverClearance)
                                        spawnPos = gHit.Position + upVec * hoverClearance;
                                }
                            }

                            _grid = SpawnSeedGridWithFirstBlock(spawnPos, fwdVec, upVec, wantStatic);
                            if (_grid == null)
                            {
                                RecordFailure("Failed to spawn initial seed grid for block 0.");
                                continue;
                            }
                            if (_stabilizeGrid && !wantStatic)
                                _ctrl.SetBuildStabilization(_grid, true);

                            _placedCount++;
                            _activeSlim = _grid.GetCubeBlock(_curMin);
                            _targetBlockCenter = CharacterController.ComputeBlockWorldCenter(_grid, _curMin, _curMax);
                            _targetStandoffFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curMin, _curMax, 1.8);
                            _phase = _weldToFull ? StepPhase.FlyingToStandoff : StepPhase.SelectNextBlock;
                            _phaseTicks = 0;
                            break;
                        }

                        // Check if block is already placed at _curMin on _grid
                        IMySlimBlock existingAtMin = _grid.GetCubeBlock(_curMin);
                        if (existingAtMin != null &&
                            existingAtMin.Min == _curMin &&
                            string.Equals(existingAtMin.BlockDefinition.Id.SubtypeName, _curDef.Id.SubtypeName, StringComparison.OrdinalIgnoreCase) &&
                            existingAtMin.Orientation.Forward == _curFwd &&
                            existingAtMin.Orientation.Up == _curUp)
                        {
                            if (existingAtMin.IsFullIntegrity || !_weldToFull)
                            {
                                _alreadyCompleteCount++;
                                _blockLogs.Add(new Dictionary<string, object>
                                {
                                    { "min", ParamHelper.ToArray(_curMin) },
                                    { "subtype", _curDef.Id.SubtypeName },
                                    { "status", "already_complete" }
                                });
                                continue;
                            }
                            else
                            {
                                _activeSlim = existingAtMin;
                                _targetBlockCenter = CharacterController.ComputeBlockWorldCenter(_grid, _curMin, _curMax);
                                _targetStandoffFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curMin, _curMax, 1.8);
                                _phase = StepPhase.FlyingToStandoff;
                                _phaseTicks = 0;
                                break;
                            }
                        }

                        _activeSlim = null;
                        _targetBlockCenter = CharacterController.ComputeBlockWorldCenter(_grid, _curMin, _curMax);
                        _targetStandoffFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curMin, _curMax, 1.9);
                        _phase = StepPhase.FlyingToStandoff;
                        _phaseTicks = 0;
                        break;
                    }
                    else if (_phase == StepPhase.FlyingToStandoff)
                    {
                        _phaseTicks++;
                        Vector3D cur = _ch.PositionComp.GetPosition();
                        Vector3D upVec = CharacterController.GetLocalUpVector(cur, _grid, _ch);

                        if (_moveMode == "teleport" || _moveMode == "instant")
                        {
                            CharacterController.SetCharacterPoseAndAim(_ch, _targetStandoffFeet, upVec, _targetBlockCenter);
                            _phase = (_activeSlim != null) ? StepPhase.WeldingBlock : StepPhase.PlaceFrame;
                            _weldTickCounter = 0;
                            continue;
                        }

                        Vector3D delta = _targetStandoffFeet - cur;
                        double dist = delta.Length();
                        double stepM = _flySpeedMps / 60.0;
                        if (dist <= Math.Max(0.18, stepM * 1.25) || _phaseTicks >= 240)
                        {
                            CharacterController.SetCharacterPoseAndAim(_ch, _targetStandoffFeet, upVec, _targetBlockCenter);
                            _phase = (_activeSlim != null) ? StepPhase.WeldingBlock : StepPhase.PlaceFrame;
                            _weldTickCounter = 0;
                            continue;
                        }

                        Vector3D next = cur + (delta / dist) * stepM;
                        CharacterController.SetCharacterPoseAndAim(_ch, next, upVec, _targetBlockCenter);
                        return false;
                    }
                    else if (_phase == StepPhase.PlaceFrame)
                    {
                        string placeErr;
                        if (!TryPlaceCurrentBlockOnGrid(out placeErr))
                        {
                            if (_retryCount < 2)
                            {
                                _retryCount++;
                                _targetStandoffFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curMin, _curMax, 2.6 + _retryCount * 0.8);
                                _phase = StepPhase.FlyingToStandoff;
                                _phaseTicks = 0;
                                return false;
                            }
                            RecordFailure(placeErr);
                            _phase = StepPhase.SelectNextBlock;
                            continue;
                        }

                        _placedCount++;
                        if (_weldToFull && _activeSlim != null && !_activeSlim.IsFullIntegrity)
                        {
                            string eq;
                            CharacterController.EnsureToolInInventoryAndEquip(_ch, "welder", true, out eq);
                            StartWelderEffect(_ch);
                            _weldTickCounter = 0;
                            _phase = StepPhase.WeldingBlock;
                            return false;
                        }
                        else
                        {
                            _blockLogs.Add(new Dictionary<string, object>
                            {
                                { "min", ParamHelper.ToArray(_curMin) },
                                { "subtype", _curDef.Id.SubtypeName },
                                { "status", _activeSlim != null && _activeSlim.IsFullIntegrity ? "placed_and_welded" : "placed_frame" }
                            });
                            _phase = StepPhase.SelectNextBlock;
                            continue;
                        }
                    }
                    else if (_phase == StepPhase.WeldingBlock)
                    {
                        if (_activeSlim == null)
                        {
                            _phase = StepPhase.SelectNextBlock;
                            continue;
                        }

                        if (_weldTickCounter == 0)
                        {
                            string eq;
                            CharacterController.EnsureToolInInventoryAndEquip(_ch, "welder", true, out eq);
                            StartWelderEffect(_ch);
                        }

                        _weldTickCounter++;
                        Vector3D cur = _ch.PositionComp.GetPosition();
                        Vector3D upVec = CharacterController.GetLocalUpVector(cur, _grid, _ch);
                        CharacterController.SetCharacterPoseAndAim(_ch, cur, upVec, _targetBlockCenter);

                        string weldErr;
                        bool doneWelding = StepWeldOnBlock(_ch, _grid, _activeSlim, _weldTicksPerBlock, _pullFromCargo, _autoStockComponents, out weldErr);
                        if (weldErr != null)
                        {
                            StopToolEffect(_ch);
                            RecordFailure(weldErr);
                            _phase = StepPhase.SelectNextBlock;
                            continue;
                        }

                        if (doneWelding || _activeSlim.IsFullIntegrity)
                        {
                            StopToolEffect(_ch);
                            _weldedCount++;
                            _blockLogs.Add(new Dictionary<string, object>
                            {
                                { "min", ParamHelper.ToArray(_curMin) },
                                { "subtype", _curDef.Id.SubtypeName },
                                { "status", "placed_and_welded" },
                                { "is_full_integrity", _activeSlim.IsFullIntegrity },
                                { "integrity_ratio", _activeSlim.MaxIntegrity > 0 ? Math.Round(_activeSlim.Integrity / _activeSlim.MaxIntegrity, 4) : 1.0 }
                            });
                            _phase = StepPhase.SelectNextBlock;
                            continue;
                        }

                        // Stay in WeldingBlock phase for next 60Hz game frame!
                        return false;
                    }
                }

                if (_phase == StepPhase.Finished)
                {
                    StopToolEffect(_ch);
                    if (_grid != null && _releaseStabilizationAtEnd)
                    {
                        _ctrl.SetBuildStabilization(_grid, false);
                    }

                    var gridInspection = _grid != null
                        ? _ctrl.InspectGridBuildState(new Dictionary<string, object> { { "grid_id", _grid.EntityId } })
                        : null;

                    result = new Dictionary<string, object>
                    {
                        { "grid_id", _grid != null ? _grid.EntityId : 0L },
                        { "grid_name", _grid != null ? _grid.DisplayName : null },
                        { "requested_blocks", _blocks.Count },
                        { "placed_count", _placedCount },
                        { "welded_to_full_count", _weldedCount },
                        { "already_complete_count", _alreadyCompleteCount },
                        { "failed_count", _failures.Count },
                        { "failures", _failures },
                        { "all_requested_succeeded", _failures.Count == 0 },
                        { "character_position", ParamHelper.ToArray(_ch.PositionComp.GetPosition()) },
                        { "grid_verification", gridInspection },
                        { "block_log", _blockLogs }
                    };
                    return true;
                }
            }
            catch (Exception ex)
            {
                StopToolEffect(_ch);
                error = "ManualBuildSequence error: " + ex.Message;
                return true;
            }

            return false;
        }

        private void RecordFailure(string reason)
        {
            _failures.Add(new Dictionary<string, object>
            {
                { "index", _index },
                { "min", ParamHelper.ToArray(_curMin) },
                { "subtype", _curDef != null ? _curDef.Id.SubtypeName : ParamHelper.GetString(_curSpec, "subtype", "unknown") },
                { "reason", reason }
            });
        }

        private IMyCubeGrid SpawnSeedGridWithFirstBlock(Vector3D spawnPos, Vector3D fwdVec, Vector3D upVec, bool isStatic)
        {
            string displayName = ParamHelper.GetString(_params, "display_name", "Manual_Ship_Construct");
            long ownerId = MyAPIGateway.Session.LocalHumanPlayer != null
                ? MyAPIGateway.Session.LocalHumanPlayer.IdentityId
                : 0L;

            MatrixD worldMat = MatrixD.CreateWorld(spawnPos, fwdVec, upVec);
            var gridOb = new MyObjectBuilder_CubeGrid
            {
                GridSizeEnum = _curDef.CubeSize,
                IsStatic = isStatic,
                DisplayName = displayName,
                CreatePhysics = true,
                DampenersEnabled = true,
                PersistentFlags = MyPersistentEntityFlags2.InScene | MyPersistentEntityFlags2.CastShadows,
                PositionAndOrientation = new MyPositionAndOrientation(worldMat)
            };

            MyObjectBuilder_CubeBlock blkOb = CreateManualBlockObjectBuilder(_curDef, _curSpec, _curMin, _curFwd, _curUp, ownerId, _asUnweldedFrame);
            gridOb.CubeBlocks.Add(blkOb);

            MyAPIGateway.Entities.RemapObjectBuilder(gridOb);
            IMyEntity ent = MyAPIGateway.Entities.CreateFromObjectBuilderAndAdd(gridOb);
            return ent as IMyCubeGrid;
        }

        private bool TryPlaceCurrentBlockOnGrid(out string err)
        {
            err = null;
            if (_grid == null)
            {
                err = "Target grid is null.";
                return false;
            }

            // Check collisions across [_curMin .. _curMax]
            var conflicting = new List<IMySlimBlock>();
            for (int x = _curMin.X; x <= _curMax.X; x++)
            {
                for (int y = _curMin.Y; y <= _curMax.Y; y++)
                {
                    for (int z = _curMin.Z; z <= _curMax.Z; z++)
                    {
                        IMySlimBlock occ = _grid.GetCubeBlock(new Vector3I(x, y, z));
                        if (occ != null && !conflicting.Contains(occ))
                            conflicting.Add(occ);
                    }
                }
            }

            if (conflicting.Count > 0)
            {
                if (_overwrite)
                {
                    for (int i = 0; i < conflicting.Count; i++)
                        _grid.RemoveBlock(conflicting[i], true);
                }
                else
                {
                    IMySlimBlock c0 = conflicting[0];
                    err = string.Format("Cells [{0}..{1}] already occupied by {2} at [{3},{4},{5}].",
                        _curMin, _curMax, c0.BlockDefinition.Id.SubtypeName, c0.Min.X, c0.Min.Y, c0.Min.Z);
                    return false;
                }
            }

            var existingBlocks = new List<IMySlimBlock>();
            _grid.GetBlocks(existingBlocks);
            if (_requireAdjacent && existingBlocks.Count > 0 && !CharacterController.HasAdjacentNeighborOnGrid(_grid, _curMin, _curMax))
            {
                err = string.Format("Block {0} at [{1},{2},{3}] has no adjacent neighbor on grid '{4}' (cannot place floating block manually).",
                    _curDef.Id.SubtypeName, _curMin.X, _curMin.Y, _curMin.Z, _grid.DisplayName);
                return false;
            }

            // Ensure character is completely outside new block's world AABB before AddBlock
            BoundingBoxD newBlkBox = CharacterController.ComputeBlockWorldAABB(_grid, _curMin, _curMax, 0.45);
            if (_ch.PositionComp.WorldAABB.Intersects(newBlkBox))
            {
                Vector3D safeFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curMin, _curMax, 2.5);
                Vector3D upVec = CharacterController.GetLocalUpVector(safeFeet, _grid, _ch);
                CharacterController.SetCharacterPoseAndAim(_ch, safeFeet, upVec, _targetBlockCenter);
            }

            // Briefly show block in CubeBuilder for visual authenticity
            try
            {
                if (MyCubeBuilder.Static != null)
                    MyCubeBuilder.Static.Activate(_curDef.Id);
            }
            catch { }

            // In Survival with frame placement, consume or ensure 1st component
            if (_asUnweldedFrame && !MyAPIGateway.Session.CreativeMode && _curDef.Components != null && _curDef.Components.Length > 0)
            {
                string firstSub = _curDef.Components[0].Definition.Id.SubtypeName;
                IMyInventory charInv = ((VRage.ModAPI.IMyEntity)_ch).GetInventory(0);
                var needFirst = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase) { { firstSub, 1 } };
                if (charInv != null)
                {
                    var items = charInv.GetItems();
                    for (int i = 0; i < items.Count; i++)
                    {
                        if (items[i].Content != null &&
                            string.Equals(items[i].Content.SubtypeName, firstSub, StringComparison.OrdinalIgnoreCase) &&
                            (double)items[i].Amount >= 1.0)
                        {
                            charInv.RemoveItemsAt(i, (MyFixedPoint)1, true, false);
                            needFirst[firstSub] = 0;
                            break;
                        }
                    }
                }
                if (needFirst[firstSub] > 0 && _pullFromCargo)
                    CharacterController.PullComponentsFromNearbyCargo(_ch, _grid, needFirst);
                if (needFirst[firstSub] > 0 && !_autoStockComponents)
                {
                    err = "Missing initial component '" + firstSub + "' in character inventory to place frame.";
                    return false;
                }
            }

            long ownerId = MyAPIGateway.Session.LocalHumanPlayer != null
                ? MyAPIGateway.Session.LocalHumanPlayer.IdentityId
                : 0L;
            MyObjectBuilder_CubeBlock ob = CreateManualBlockObjectBuilder(_curDef, _curSpec, _curMin, _curFwd, _curUp, ownerId, _asUnweldedFrame);
            IMySlimBlock added = _grid.AddBlock(ob, false);
            if (added == null)
            {
                err = string.Format("Space Engineers grid.AddBlock rejected {0} at [{1},{2},{3}] (check voxel terrain or collision overlap).",
                    _curDef.Id.SubtypeName, _curMin.X, _curMin.Y, _curMin.Z);
                return false;
            }

            string customName = ParamHelper.GetString(_curSpec, "custom_name", "");
            string customData = ParamHelper.GetString(_curSpec, "custom_data", "");
            var term = added.FatBlock as IMyTerminalBlock;
            if (term != null)
            {
                if (!string.IsNullOrEmpty(customName)) term.CustomName = customName;
                if (!string.IsNullOrEmpty(customData)) term.CustomData = customData;
            }

            _activeSlim = added;
            return true;
        }

        public static MyObjectBuilder_CubeBlock CreateManualBlockObjectBuilder(
            MyCubeBlockDefinition def,
            Dictionary<string, object> spec,
            Vector3I minPos,
            Base6Directions.Direction fwd,
            Base6Directions.Direction up,
            long ownerId,
            bool unweldedFrame)
        {
            var blockOb = (MyObjectBuilder_CubeBlock)MyObjectBuilderSerializer.CreateNewObject(def.Id.TypeId, def.Id.SubtypeName);
            blockOb.Min = minPos;
            blockOb.BlockOrientation = new SerializableBlockOrientation(fwd, up);
            blockOb.Owner = ownerId;
            blockOb.BuiltBy = ownerId;

            if (unweldedFrame)
            {
                float firstCompIntegrity = (def.Components != null && def.Components.Length > 0)
                    ? def.Components[0].Definition.MaxIntegrity
                    : 10f;
                float ratio = def.MaxIntegrity > 0f
                    ? Math.Max(0.005f, Math.Min(0.25f, firstCompIntegrity / def.MaxIntegrity))
                    : 0.02f;
                blockOb.BuildPercent = ratio;
                blockOb.IntegrityPercent = ratio;
            }
            else
            {
                blockOb.BuildPercent = 1.0f;
                blockOb.IntegrityPercent = 1.0f;
            }

            if (spec != null && spec.ContainsKey("color_hsv") && spec["color_hsv"] != null)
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
            if (batOb != null && !unweldedFrame && MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode)
            {
                batOb.CurrentStoredPower = 3.0f;
            }
            var tankOb = blockOb as MyObjectBuilder_GasTank;
            if (tankOb != null && !unweldedFrame && MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode)
            {
                tankOb.FilledRatio = 1.0f;
            }

            GridBuilder.SanitizeCubeBlockBuilder(blockOb);
            return blockOb;
        }

        public static bool StepWeldOnBlock(
            MyCharacter ch,
            IMyCubeGrid grid,
            IMySlimBlock slim,
            int targetTicks,
            bool pullFromCargo,
            bool autoStock,
            out string err)
        {
            err = null;
            if (slim == null || slim.IsFullIntegrity)
                return true;

            IMyInventory charInv = ((VRage.ModAPI.IMyEntity)ch).GetInventory(0);
            long ownerId = MyAPIGateway.Session.LocalHumanPlayer != null
                ? MyAPIGateway.Session.LocalHumanPlayer.IdentityId
                : 0L;

            var missing = new Dictionary<string, int>();
            slim.GetMissingComponents(missing);
            if (missing.Count > 0 && charInv != null)
            {
                slim.MoveItemsToConstructionStockpile(charInv);

                missing.Clear();
                slim.GetMissingComponents(missing);
                if (missing.Count > 0 && pullFromCargo)
                {
                    CharacterController.PullComponentsFromNearbyCargo(ch, grid, missing);
                    slim.MoveItemsToConstructionStockpile(charInv);
                }

                missing.Clear();
                slim.GetMissingComponents(missing);
                if (missing.Count > 0)
                {
                    bool canAdminSpawn = MyAPIGateway.Session.CreativeMode ||
                        (MyAPIGateway.Session.LocalHumanPlayer != null &&
                         MyAPIGateway.Session.IsUserAdmin(MyAPIGateway.Session.LocalHumanPlayer.SteamUserId));
                    if (autoStock && canAdminSpawn)
                    {
                        CharacterController.SpawnMissingComponentsIntoInventory(ch, missing, false);
                        slim.MoveItemsToConstructionStockpile(charInv);
                    }
                    else if (!slim.CanContinueBuild(charInv))
                    {
                        var parts = new List<string>();
                        foreach (var kv in missing)
                            parts.Add(kv.Key + "x" + kv.Value);
                        err = "Missing components to finish welding " + slim.BlockDefinition.Id.SubtypeName + ": " + string.Join(", ", parts.ToArray());
                        return false;
                    }
                }
            }

            float stepAmount = Math.Max(2.0f, slim.MaxIntegrity / Math.Max(1, targetTicks));
            slim.IncreaseMountLevel(stepAmount, ownerId, charInv, 0.0f, false, MyOwnershipShareModeEnum.Faction);
            slim.UpdateVisual();

            if (slim.IsFullIntegrity)
            {
                // Auto-lock freshly welded Landing Gear onto ground/deck in Survival & Creative!
                if (slim.FatBlock != null)
                {
                    var lg = slim.FatBlock as SpaceEngineers.Game.ModAPI.IMyLandingGear;
                    if (lg != null)
                    {
                        lg.AutoLock = true;
                        if (!lg.IsLocked)
                        {
                            try { lg.Lock(); } catch { }
                        }
                    }
                }
                if (MyAPIGateway.Session != null && MyAPIGateway.Session.CreativeMode && slim.FatBlock != null)
                {
                    var func = slim.FatBlock as Sandbox.ModAPI.Ingame.IMyFunctionalBlock;
                    if (func != null && !func.Enabled)
                        func.Enabled = true;
                }
                return true;
            }
            return false;
        }

        public static void StartWelderEffect(MyCharacter ch)
        {
            try
            {
                if (ch != null && ch.CurrentWeapon != null)
                {
                    ch.BeginShoot(MyShootActionEnum.PrimaryAction);
                }
            }
            catch { }
        }

        public static void StopToolEffect(MyCharacter ch)
        {
            try
            {
                if (ch != null)
                {
                    ch.EndShoot(MyShootActionEnum.PrimaryAction);
                }
            }
            catch { }
        }
    }

    internal class ManualWeldOrGrindJob : IMultiTickJob
    {
        private enum Phase { NextTarget, Flying, Operating, Done }

        private readonly CharacterController _ctrl;
        private readonly Dictionary<string, object> _params;
        private readonly bool _isGrind;
        private readonly MyCharacter _ch;
        private readonly IMyCubeGrid _grid;
        private readonly IMyProjector _projector;
        private readonly List<Vector3I> _targets = new List<Vector3I>();
        private readonly string _moveMode;
        private readonly double _flySpeedMps;
        private readonly int _ticksPerBlock;
        private readonly bool _pullFromCargo;
        private readonly bool _autoStock;

        private int _idx = -1;
        private Phase _phase = Phase.NextTarget;
        private Vector3I _curCell;
        private IMySlimBlock _curSlim;
        private Vector3D _standoffFeet;
        private Vector3D _blockCenter;
        private int _phaseTicks;
        private int _completedCount;
        private readonly List<string> _errors = new List<string>();

        public ManualWeldOrGrindJob(CharacterController ctrl, Dictionary<string, object> p, bool isGrind)
        {
            _ctrl = ctrl;
            _params = p ?? new Dictionary<string, object>();
            _isGrind = isGrind;
            _ch = CharacterController.ResolveCharacter(true, true);
            _grid = ParamHelper.ResolveGrid(_params);

            _moveMode = ParamHelper.GetString(_params, "move_mode", "fly").ToLowerInvariant();
            _flySpeedMps = Math.Max(1.5, Math.Min(40.0, ParamHelper.GetDouble(_params, "fly_speed_mps", 10.0)));
            _ticksPerBlock = Math.Max(1, Math.Min(300, ParamHelper.GetInt(_params, "ticks_per_block", 12)));
            _pullFromCargo = ParamHelper.GetBool(_params, "pull_from_cargo", true);
            _autoStock = ParamHelper.GetBool(_params, "auto_stock_components", true);

            // Optional projector lookup for Survival projector welding!
            string projName = ParamHelper.GetString(_params, "projector_name", "");
            if (!string.IsNullOrEmpty(projName) || (_params.ContainsKey("projector_pos") && _params["projector_pos"] != null))
            {
                var all = new List<IMySlimBlock>();
                _grid.GetBlocks(all);
                Vector3I pPos = _params.ContainsKey("projector_pos") ? ParamHelper.GetVec3I(_params["projector_pos"], new Vector3I(int.MinValue, 0, 0)) : new Vector3I(int.MinValue, 0, 0);
                for (int i = 0; i < all.Count; i++)
                {
                    var pr = all[i].FatBlock as IMyProjector;
                    if (pr == null) continue;
                    if (all[i].Min == pPos || (!string.IsNullOrEmpty(projName) && pr.CustomName != null && pr.CustomName.IndexOf(projName, StringComparison.OrdinalIgnoreCase) >= 0))
                    {
                        _projector = pr;
                        break;
                    }
                }
            }

            var posList = _params.ContainsKey("positions") ? (_params["positions"] as IList) : null;
            if (posList != null && posList.Count > 0)
            {
                for (int i = 0; i < posList.Count; i++)
                {
                    _targets.Add(ParamHelper.GetVec3I(posList[i], Vector3I.Zero));
                }
            }
            else if (!_isGrind)
            {
                // Auto-collect all incomplete blocks on _grid (or buildable projected blocks if projector specified!)
                var blocks = new List<IMySlimBlock>();
                _grid.GetBlocks(blocks);
                for (int i = 0; i < blocks.Count; i++)
                {
                    if (!blocks[i].IsFullIntegrity)
                        _targets.Add(blocks[i].Min);
                }

                if (_projector != null && _projector.ProjectedGrid != null)
                {
                    int maxProj = Math.Max(1, ParamHelper.GetInt(_params, "max_blocks", 25));
                    var projBlocks = new List<IMySlimBlock>();
                    _projector.ProjectedGrid.GetBlocks(projBlocks);
                    for (int i = 0; i < projBlocks.Count && _targets.Count < maxProj; i++)
                    {
                        if (_projector.CanBuild(projBlocks[i], true) == BuildCheckResult.OK)
                        {
                            // Materialize buildable projected block onto real grid and queue its cell for welding!
                            long ownerId = MyAPIGateway.Session.LocalHumanPlayer != null ? MyAPIGateway.Session.LocalHumanPlayer.IdentityId : 0L;
                            _projector.Build(projBlocks[i], ownerId, _ch.EntityId, false, ownerId);
                        }
                    }
                    // Refresh incomplete blocks on real grid after projector.Build
                    _targets.Clear();
                    blocks.Clear();
                    _grid.GetBlocks(blocks);
                    for (int i = 0; i < blocks.Count && _targets.Count < maxProj; i++)
                    {
                        if (!blocks[i].IsFullIntegrity)
                            _targets.Add(blocks[i].Min);
                    }
                }
            }

            CharacterController.EnsureJetpackAndDampeners(_ch, true, true);
            string eq;
            CharacterController.EnsureToolInInventoryAndEquip(_ch, _isGrind ? "grinder" : "welder", true, out eq);
        }

        public bool TickOnGameThread(out object result, out string error)
        {
            result = null;
            error = null;

            if (_ch == null || _ch.Closed || _ch.IsDead)
            {
                error = "Character unavailable during tool operation.";
                return true;
            }

            if (_phase == Phase.NextTarget)
            {
                ManualBuildSequenceJob.StopToolEffect(_ch);
                _idx++;
                if (_idx >= _targets.Count)
                {
                    _phase = Phase.Done;
                }
                else
                {
                    _curCell = _targets[_idx];
                    _curSlim = _grid.GetCubeBlock(_curCell);
                    if (_curSlim == null || (!_isGrind && _curSlim.IsFullIntegrity))
                    {
                        return false;
                    }
                    _blockCenter = CharacterController.ComputeBlockWorldCenter(_grid, _curSlim.Min, _curSlim.Max);
                    _standoffFeet = CharacterController.ComputeStandoffFeetPosition(_ch, _grid, _curSlim.Min, _curSlim.Max, 1.8);
                    _phase = Phase.Flying;
                    _phaseTicks = 0;
                    return false;
                }
            }

            if (_phase == Phase.Flying)
            {
                _phaseTicks++;
                Vector3D cur = _ch.PositionComp.GetPosition();
                Vector3D upVec = CharacterController.GetLocalUpVector(cur, _grid, _ch);
                if (_moveMode == "teleport" || _moveMode == "instant")
                {
                    CharacterController.SetCharacterPoseAndAim(_ch, _standoffFeet, upVec, _blockCenter);
                    ManualBuildSequenceJob.StartWelderEffect(_ch);
                    _phase = Phase.Operating;
                    _phaseTicks = 0;
                    return false;
                }

                Vector3D delta = _standoffFeet - cur;
                double dist = delta.Length();
                double step = _flySpeedMps / 60.0;
                if (dist <= Math.Max(0.18, step * 1.25) || _phaseTicks >= 240)
                {
                    CharacterController.SetCharacterPoseAndAim(_ch, _standoffFeet, upVec, _blockCenter);
                    ManualBuildSequenceJob.StartWelderEffect(_ch);
                    _phase = Phase.Operating;
                    _phaseTicks = 0;
                    return false;
                }

                CharacterController.SetCharacterPoseAndAim(_ch, cur + (delta / dist) * step, upVec, _blockCenter);
                return false;
            }

            if (_phase == Phase.Operating)
            {
                _phaseTicks++;
                if (_curSlim == null)
                {
                    _phase = Phase.NextTarget;
                    return false;
                }

                Vector3D cur = _ch.PositionComp.GetPosition();
                Vector3D upVec = CharacterController.GetLocalUpVector(cur, _grid, _ch);
                CharacterController.SetCharacterPoseAndAim(_ch, cur, upVec, _blockCenter);

                if (!_isGrind)
                {
                    string wErr;
                    bool done = ManualBuildSequenceJob.StepWeldOnBlock(_ch, _grid, _curSlim, _ticksPerBlock, _pullFromCargo, _autoStock, out wErr);
                    if (wErr != null)
                    {
                        _errors.Add(wErr);
                        _phase = Phase.NextTarget;
                        return false;
                    }
                    if (done || _curSlim.IsFullIntegrity)
                    {
                        _completedCount++;
                        _phase = Phase.NextTarget;
                    }
                }
                else
                {
                    IMyInventory charInv = ((VRage.ModAPI.IMyEntity)_ch).GetInventory(0);
                    float stepAmt = Math.Max(2.0f, _curSlim.MaxIntegrity / Math.Max(1, _ticksPerBlock));
                    _curSlim.DecreaseMountLevel(stepAmt, charInv, true);
                    if (charInv != null)
                        _curSlim.MoveItemsFromConstructionStockpile(charInv, MyItemFlags.None);
                    _curSlim.UpdateVisual();

                    if (_curSlim.IsFullyDismounted || _curSlim.BuildIntegrity <= 0.05f || _phaseTicks > _ticksPerBlock + 5)
                    {
                        if (charInv != null)
                            _curSlim.FullyDismount(charInv);
                        _grid.RemoveBlock(_curSlim, true);
                        _completedCount++;
                        _phase = Phase.NextTarget;
                    }
                }
                return false;
            }

            ManualBuildSequenceJob.StopToolEffect(_ch);
            result = new Dictionary<string, object>
            {
                { "grid_id", _grid.EntityId },
                { "operation", _isGrind ? "grind" : "weld" },
                { "targeted_blocks", _targets.Count },
                { "completed_blocks", _completedCount },
                { "errors", _errors },
                { "character_position", ParamHelper.ToArray(_ch.PositionComp.GetPosition()) }
            };
            return true;
        }
    }
}
