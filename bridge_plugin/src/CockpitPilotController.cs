using System;
using System.Collections;
using System.Collections.Generic;
using Sandbox.Common.ObjectBuilders;
using Sandbox.Game.Entities;
using Sandbox.Game.Entities.Character;
using Sandbox.Game.Entities.Cube;
using Sandbox.Game.Screens.Helpers;
using Sandbox.ModAPI;
using Sandbox.ModAPI.Interfaces;
using VRage.Game;
using VRage.Game.Entity;
using VRage.Game.ModAPI;
using VRage.ModAPI;
using VRageMath;

namespace SpaceEngineersMcpBridge
{
    public partial class CharacterController
    {
        public Dictionary<string, object> SaveWorld(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            string customName = ParamHelper.GetString(p, "custom_save_name", null);
            if (string.IsNullOrEmpty(customName)) customName = null;
            bool ok = MyAPIGateway.Session.Save(customName);
            return new Dictionary<string, object>
            {
                { "saved", ok },
                { "world_name", MyAPIGateway.Session.Name },
                { "session_path", MyAPIGateway.Session.CurrentPath }
            };
        }

        public static MyShipController GetCurrentlySeatedShipController()
        {
            ParamHelper.EnsureWorldLoaded();
            IMyPlayer player = MyAPIGateway.Session.LocalHumanPlayer;
            if (player == null || player.Controller == null || player.Controller.ControlledEntity == null)
                return null;
            return player.Controller.ControlledEntity as MyShipController;
        }

        public static MyCockpit ResolveCockpitOnGrid(IMyCubeGrid grid, Dictionary<string, object> p)
        {
            if (grid == null)
                throw new ArgumentException("Grid cannot be null when resolving a Cockpit.");

            var blocks = new List<IMySlimBlock>();
            grid.GetBlocks(blocks);

            bool hasPos = p != null && p.ContainsKey("cockpit_pos") && p["cockpit_pos"] != null;
            Vector3I wantedPos = hasPos ? ParamHelper.GetVec3I(p["cockpit_pos"], Vector3I.Zero) : Vector3I.Zero;
            string wantedName = ParamHelper.GetString(p, "cockpit_name", "").Trim();

            MyCockpit mainCandidate = null;
            MyCockpit firstFunctional = null;
            MyCockpit anyCandidate = null;

            for (int i = 0; i < blocks.Count; i++)
            {
                var cp = blocks[i].FatBlock as MyCockpit;
                if (cp == null) continue;

                if (hasPos && blocks[i].Min == wantedPos)
                    return cp;

                string cName = cp.CustomName != null ? cp.CustomName.ToString() : "";
                if (!string.IsNullOrEmpty(wantedName) &&
                    string.Equals(cName, wantedName, StringComparison.OrdinalIgnoreCase))
                {
                    return cp;
                }

                if (anyCandidate == null) anyCandidate = cp;
                if (cp.IsFunctional)
                {
                    if (firstFunctional == null) firstFunctional = cp;
                    if (cp.IsMainCockpit && mainCandidate == null) mainCandidate = cp;
                }
            }

            if (!string.IsNullOrEmpty(wantedName))
            {
                for (int i = 0; i < blocks.Count; i++)
                {
                    var cp = blocks[i].FatBlock as MyCockpit;
                    if (cp == null) continue;
                    string cName = cp.CustomName != null ? cp.CustomName.ToString() : "";
                    if (cName.IndexOf(wantedName, StringComparison.OrdinalIgnoreCase) >= 0)
                        return cp;
                }
                throw new ArgumentException("No Cockpit matching '" + wantedName + "' found on grid '" + grid.DisplayName + "'.");
            }
            if (hasPos)
                throw new ArgumentException("No Cockpit found at position [" + wantedPos.X + "," + wantedPos.Y + "," + wantedPos.Z + "] on grid '" + grid.DisplayName + "'.");

            MyCockpit picked = mainCandidate ?? firstFunctional ?? anyCandidate;
            if (picked == null)
                throw new InvalidOperationException("Grid '" + grid.DisplayName + "' has no Cockpit / Flight Seat blocks.");
            return picked;
        }

        public static double DistanceToCockpitSurface(MyCharacter ch, MyShipController cockpit)
        {
            if (ch == null || cockpit == null) return double.MaxValue;
            Vector3D charCenter = ch.PositionComp.WorldAABB.Center;
            BoundingBoxD box = cockpit.PositionComp.WorldAABB;
            Vector3D clamped = Vector3D.Clamp(charCenter, box.Min, box.Max);
            return Vector3D.Distance(charCenter, clamped);
        }

        public static void BoardCockpitNow(MyCharacter ch, MyCockpit cockpit)
        {
            if (ch == null) throw new InvalidOperationException("Character is unavailable.");
            if (cockpit == null) throw new InvalidOperationException("Cockpit is null.");
            if (!cockpit.IsFunctional)
                throw new InvalidOperationException("Survival Error: Cockpit '" + cockpit.CustomName + "' is not functional (must be welded above functional threshold before entering!).");
            if (cockpit.Pilot != null && cockpit.Pilot != ch)
                throw new InvalidOperationException("Cockpit '" + cockpit.CustomName + "' is already occupied by another pilot.");

            ManualBuildSequenceJob.StopToolEffect(ch);
            try
            {
                if (MyCubeBuilder.Static != null && MyCubeBuilder.Static.IsActivated)
                    MyCubeBuilder.Static.Deactivate();
            }
            catch { }

            if (cockpit.Pilot != ch)
            {
                ((Sandbox.ModAPI.IMyCockpit)cockpit).AttachPilot(ch);
            }
            try
            {
                MyAPIGateway.Session.SetCameraController(MyCameraControllerEnum.Entity, cockpit, null);
            }
            catch { }
        }

        public static void ExitCurrentCockpitNow()
        {
            MyShipController seated = GetCurrentlySeatedShipController();
            if (seated == null) return;

            var modCp = seated as Sandbox.ModAPI.IMyCockpit;
            MyCharacter pilotChar = (seated as MyCockpit) != null ? ((MyCockpit)seated).Pilot : null;
            if (modCp != null)
            {
                modCp.RemovePilot();
            }
            else
            {
                try { ((VRage.Game.ModAPI.Interfaces.IMyControllableEntity)seated).Use(); } catch { }
            }

            if (pilotChar == null && MyAPIGateway.Session.LocalHumanPlayer != null)
                pilotChar = MyAPIGateway.Session.LocalHumanPlayer.Character as MyCharacter;

            if (pilotChar != null)
            {
                try
                {
                    MyAPIGateway.Session.SetCameraController(MyCameraControllerEnum.Entity, pilotChar, null);
                }
                catch { }
            }
        }

        public static Dictionary<string, object> BuildSeatedCockpitState(MyShipController sc)
        {
            if (sc == null)
            {
                return new Dictionary<string, object>
                {
                    { "in_cockpit", false },
                    { "cockpit_name", null }
                };
            }

            MyShipController activeSeated = GetCurrentlySeatedShipController();
            bool isSeatedHere = activeSeated != null && activeSeated.EntityId == sc.EntityId;
            IMyCubeGrid grid = sc.CubeGrid;
            Vector3D worldPos = sc.PositionComp.GetPosition();
            Vector3 vel = (grid != null && grid.Physics != null) ? grid.Physics.LinearVelocity : Vector3.Zero;

            // Measure altitude above terrain along local gravity-up
            double? altitudeM = null;
            Vector3D upVec = GetLocalUpVector(worldPos, grid, null);
            IHitInfo hit;
            if (MyAPIGateway.Physics != null &&
                MyAPIGateway.Physics.CastRay(worldPos, worldPos - upVec * 500.0, out hit) &&
                hit != null)
            {
                altitudeM = Math.Round(Vector3D.Distance(worldPos, hit.Position), 2);
            }

            // Count landing gear lock states on grid
            int gearsTotal = 0;
            int gearsLocked = 0;
            var allBlocks = new List<IMySlimBlock>();
            if (grid != null)
            {
                grid.GetBlocks(allBlocks);
                for (int i = 0; i < allBlocks.Count; i++)
                {
                    var lg = allBlocks[i].FatBlock as SpaceEngineers.Game.ModAPI.IMyLandingGear;
                    if (lg != null)
                    {
                        gearsTotal++;
                        if (lg.IsLocked) gearsLocked++;
                    }
                }
            }

            // Read back bound toolbar items across all 90 slots (pages 0..9, slots 1..9)
            var toolbarList = new List<Dictionary<string, object>>();
            if (sc.Toolbar != null)
            {
                int slotTotal = sc.Toolbar.ItemCount;
                for (int i = 0; i < slotTotal; i++)
                {
                    MyToolbarItem item = sc.Toolbar.GetItemAtIndex(i);
                    if (item == null) continue;

                    var ob = item.GetObjectBuilder();
                    string act = null;
                    string grpName = null;
                    long targetEntId = 0L;

                    var termGrpOb = ob as MyObjectBuilder_ToolbarItemTerminalGroup;
                    if (termGrpOb != null)
                    {
                        act = termGrpOb._Action;
                        grpName = termGrpOb.GroupName;
                    }
                    var termBlkOb = ob as MyObjectBuilder_ToolbarItemTerminalBlock;
                    if (termBlkOb != null)
                    {
                        act = termBlkOb._Action;
                        targetEntId = termBlkOb.BlockEntityId;
                    }

                    toolbarList.Add(new Dictionary<string, object>
                    {
                        { "index", i },
                        { "page", i / 9 },
                        { "slot", (i % 9) + 1 },
                        { "display_name", item.DisplayName != null ? item.DisplayName.ToString() : "" },
                        { "action", act },
                        { "target_group", grpName },
                        { "target_block_entity_id", targetEntId },
                        { "enabled", item.Enabled },
                        { "wants_to_be_activated", item.WantsToBeActivated }
                    });
                }
            }

            // Read back Cockpit LCD surfaces
            var lcdList = new List<Dictionary<string, object>>();
            var surfProv = sc as Sandbox.ModAPI.Ingame.IMyTextSurfaceProvider;
            if (surfProv != null)
            {
                for (int s = 0; s < surfProv.SurfaceCount; s++)
                {
                    var surf = surfProv.GetSurface(s);
                    if (surf == null) continue;
                    lcdList.Add(new Dictionary<string, object>
                    {
                        { "surface_index", s },
                        { "content_type", surf.ContentType.ToString() },
                        { "script", surf.Script ?? "" }
                    });
                }
            }

            var igSc = sc as Sandbox.ModAPI.Ingame.IMyShipController;
            return new Dictionary<string, object>
            {
                { "in_cockpit", isSeatedHere },
                { "grid_id", grid != null ? grid.EntityId : 0L },
                { "grid_name", grid != null ? grid.DisplayName : null },
                { "cockpit_entity_id", sc.EntityId },
                { "cockpit_name", sc.CustomName != null ? sc.CustomName.ToString() : "" },
                { "cockpit_pos", ParamHelper.ToArray(sc.Position) },
                { "cockpit_subtype", sc.BlockDefinition != null ? sc.BlockDefinition.Id.SubtypeName : "" },
                { "is_functional", sc.IsFunctional },
                { "is_main_cockpit", sc.IsMainCockpit },
                { "control_thrusters", sc.ControlThrusters },
                { "control_gyros", sc.ControlGyros },
                { "control_wheels", sc.ControlWheels },
                { "dampeners_enabled", igSc != null ? igSc.DampenersOverride : true },
                { "handbrake", igSc != null ? igSc.HandBrake : false },
                { "horizon_indicator", sc.HorizonIndicatorEnabled },
                { "world_position", ParamHelper.ToArray(worldPos) },
                { "speed_mps", Math.Round(vel.Length(), 3) },
                { "altitude_above_surface_m", altitudeM },
                { "landing_gears_locked", gearsLocked },
                { "landing_gears_total", gearsTotal },
                { "toolbar_bound_count", toolbarList.Count },
                { "toolbar_slots", toolbarList },
                { "lcd_surfaces", lcdList }
            };
        }

        public object EnterOrExitCockpit(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            string action = ParamHelper.GetString(p, "action", "enter").Trim().ToLowerInvariant();

            if (action == "inspect")
            {
                MyShipController cur = GetCurrentlySeatedShipController();
                if (cur != null) return BuildSeatedCockpitState(cur);
                if (p != null && (p.ContainsKey("grid_id") || p.ContainsKey("grid_name")))
                {
                    IMyCubeGrid g = ParamHelper.ResolveGrid(p);
                    MyCockpit cp = ResolveCockpitOnGrid(g, p);
                    return BuildSeatedCockpitState(cp);
                }
                return BuildSeatedCockpitState(null);
            }

            if (action == "exit" || action == "leave")
            {
                ExitCurrentCockpitNow();
                return GetCharacterState(null);
            }

            // action == "enter"
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            MyCockpit targetCockpit = ResolveCockpitOnGrid(grid, p);
            if (!targetCockpit.IsFunctional)
                throw new InvalidOperationException("Survival Error: Cockpit '" + targetCockpit.CustomName + "' is incomplete/non-functional. Weld it first!");

            MyShipController alreadySeated = GetCurrentlySeatedShipController();
            if (alreadySeated != null)
            {
                if (alreadySeated.EntityId == targetCockpit.EntityId)
                    return BuildSeatedCockpitState(targetCockpit);
                ExitCurrentCockpitNow();
            }

            MyCharacter ch = ResolveCharacter(false, true);
            double dist = DistanceToCockpitSurface(ch, targetCockpit);
            double maxReach = Math.Max(1.5, ParamHelper.GetDouble(p, "max_interact_distance", 3.5));
            bool autoApproach = ParamHelper.GetBool(p, "auto_approach", true);
            string moveMode = ParamHelper.GetString(p, "move_mode", "fly").ToLowerInvariant();
            double speedMps = Math.Max(1.5, Math.Min(30.0, ParamHelper.GetDouble(p, "speed_mps", 8.0)));

            if (dist <= maxReach)
            {
                Vector3D upVec = GetLocalUpVector(ch.PositionComp.GetPosition(), grid, ch);
                SetCharacterPoseAndAim(ch, ch.PositionComp.GetPosition(), upVec, targetCockpit.PositionComp.WorldAABB.Center);
                BoardCockpitNow(ch, targetCockpit);
                var st = BuildSeatedCockpitState(targetCockpit);
                st["boarding_distance_m"] = Math.Round(dist, 2);
                st["approached_automatically"] = false;
                return st;
            }

            if (!autoApproach)
            {
                throw new InvalidOperationException(string.Format(
                    "Survival Reach Error: Character is {0:F2}m from Cockpit '{1}' (max interactive reach {2:F2}m). Walk/fly closer or set auto_approach=true.",
                    dist, targetCockpit.CustomName, maxReach));
            }

            Vector3D standFeet = ComputeStandoffFeetPosition(ch, grid, targetCockpit.Min, targetCockpit.Max, 1.15);
            if (moveMode == "teleport" || moveMode == "instant")
            {
                Vector3D upVec = GetLocalUpVector(standFeet, grid, ch);
                SetCharacterPoseAndAim(ch, standFeet, upVec, targetCockpit.PositionComp.WorldAABB.Center);
                BoardCockpitNow(ch, targetCockpit);
                var st = BuildSeatedCockpitState(targetCockpit);
                st["boarding_distance_m"] = Math.Round(DistanceToCockpitSurface(ch, targetCockpit), 2);
                st["approached_automatically"] = true;
                return st;
            }

            return new BoardCockpitJob(ch, grid, targetCockpit, standFeet, speedMps, moveMode == "walk");
        }

        public Dictionary<string, object> SeatedConfigureCockpit(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            if (_turnkey == null)
                throw new InvalidOperationException("Turnkey controller reference not initialized.");

            MyShipController seated = GetCurrentlySeatedShipController();
            if (seated == null)
            {
                throw new InvalidOperationException(
                    "Survival Realism Error: Character is NOT inside a Cockpit! Call se_character_enter_cockpit first to physically climb into the pilot seat before setting up Cockpit controls, LCDs, or G-menu toolbar slots.");
            }

            // If caller specified live_grid, verify they are seated on that grid (or connected subgrid)
            if (p != null && (p.ContainsKey("grid_id") || p.ContainsKey("grid_name")))
            {
                IMyCubeGrid expectedGrid = ParamHelper.ResolveGrid(p);
                if (expectedGrid != null && seated.CubeGrid != null && expectedGrid.EntityId != seated.CubeGrid.EntityId)
                {
                    throw new InvalidOperationException(string.Format(
                        "Character is seated in '{0}' on grid '{1}', not requested grid '{2}'.",
                        seated.CustomName, seated.CubeGrid.DisplayName, expectedGrid.DisplayName));
                }
            }

            IMyCubeGrid grid = seated.CubeGrid;
            var allChanges = new List<string>();

            // 1. Optional toolbar clear
            if (ParamHelper.GetBool(p, "clear_toolbar_first", false) && seated.Toolbar != null)
            {
                int count = seated.Toolbar.ItemCount;
                for (int i = 0; i < count; i++)
                {
                    seated.Toolbar.SetItemAtIndex(i, null);
                }
                allChanges.Add("Cleared existing Cockpit toolbar slots.");
            }

            // 2. Create/update Block Groups from inside Cockpit K-menu
            var groups = (p != null && p.ContainsKey("groups")) ? (p["groups"] as IList) : null;
            if (groups != null)
            {
                for (int i = 0; i < groups.Count; i++)
                {
                    var gSpec = groups[i] as Dictionary<string, object>;
                    if (gSpec == null) continue;
                    string gName = ParamHelper.GetString(gSpec, "name", "");
                    var gPos = gSpec.ContainsKey("positions") ? gSpec["positions"] : null;
                    if (!string.IsNullOrEmpty(gName) && gPos != null)
                    {
                        var subRes = _turnkey.ConfigureTerminal(new Dictionary<string, object>
                        {
                            { "grid_id", grid.EntityId },
                            { "create_group_name", gName },
                            { "group_block_positions", gPos }
                        });
                        var chg = subRes["changes"] as List<string>;
                        if (chg != null) allChanges.AddRange(chg);
                    }
                }
            }

            // 3. Configure Cockpit flight flags, CustomName, CustomData
            var cpProps = (p != null && p.ContainsKey("cockpit_properties")) ? (p["cockpit_properties"] as Dictionary<string, object>) : null;
            string cpNewName = ParamHelper.GetString(p, "cockpit_new_name", "");
            object cpCustomData = (p != null && p.ContainsKey("cockpit_custom_data")) ? p["cockpit_custom_data"] : null;
            if (cpProps != null || !string.IsNullOrEmpty(cpNewName) || cpCustomData != null)
            {
                var cpCall = new Dictionary<string, object>
                {
                    { "grid_id", grid.EntityId },
                    { "block_pos", ParamHelper.ToArray(seated.Position) }
                };
                if (!string.IsNullOrEmpty(cpNewName)) cpCall["new_name"] = cpNewName;
                if (cpCustomData != null) cpCall["custom_data"] = cpCustomData;
                if (cpProps != null) cpCall["properties"] = cpProps;

                var subRes = _turnkey.ConfigureTerminal(cpCall);
                var chg = subRes["changes"] as List<string>;
                if (chg != null) allChanges.AddRange(chg);
            }

            // 4. Configure connected grid terminal blocks via seated K-menu
            var termConfigs = (p != null && p.ContainsKey("terminal_configs")) ? (p["terminal_configs"] as IList) : null;
            if (termConfigs != null)
            {
                for (int i = 0; i < termConfigs.Count; i++)
                {
                    var tc = termConfigs[i] as Dictionary<string, object>;
                    if (tc == null) continue;
                    var tCall = new Dictionary<string, object>(tc);
                    tCall["grid_id"] = grid.EntityId;
                    var subRes = _turnkey.ConfigureTerminal(tCall);
                    var chg = subRes["changes"] as List<string>;
                    if (chg != null) allChanges.AddRange(chg);
                }
            }

            // 5. Configure Cockpit Multi-Panel LCD Displays
            var lcdPanels = (p != null && p.ContainsKey("lcd_panels")) ? (p["lcd_panels"] as IList) : null;
            if (lcdPanels != null)
            {
                for (int i = 0; i < lcdPanels.Count; i++)
                {
                    var lp = lcdPanels[i] as Dictionary<string, object>;
                    if (lp == null) continue;
                    var lCall = new Dictionary<string, object>(lp);
                    lCall["grid_id"] = grid.EntityId;
                    if (!lCall.ContainsKey("block_pos") && !lCall.ContainsKey("block_name"))
                    {
                        lCall["block_pos"] = ParamHelper.ToArray(seated.Position);
                    }
                    _turnkey.ConfigureLcd(lCall);
                    allChanges.Add("Configured Cockpit LCD surface " + ParamHelper.GetInt(lp, "surface_index", 0));
                }
            }

            // 6. Bind Cockpit G-Menu Toolbar Slots 1..9
            var bindings = (p != null && p.ContainsKey("toolbar_bindings")) ? (p["toolbar_bindings"] as IList) : null;
            if (bindings != null && bindings.Count > 0)
            {
                var tbRes = _turnkey.ConfigureCockpitToolbar(new Dictionary<string, object>
                {
                    { "grid_id", grid.EntityId },
                    { "cockpit_pos", ParamHelper.ToArray(seated.Position) },
                    { "bindings", bindings }
                });
                allChanges.Add("Bound " + tbRes["slots_bound"] + " Cockpit G-menu toolbar slot(s).");
            }

            return new Dictionary<string, object>
            {
                { "ok", true },
                { "changes_count", allChanges.Count },
                { "changes", allChanges },
                { "cockpit_state", BuildSeatedCockpitState(seated) }
            };
        }

        public object SeatedPilotAction(Dictionary<string, object> p)
        {
            ParamHelper.EnsureWorldLoaded();
            MyShipController seated = GetCurrentlySeatedShipController();
            if (seated == null)
            {
                throw new InvalidOperationException(
                    "Survival Pilot Error: Character is not seated inside a Cockpit. Call se_character_enter_cockpit first!");
            }

            var actionsLog = new List<string>();
            var ctrlEnt = (VRage.Game.ModAPI.Interfaces.IMyControllableEntity)seated;

            if (ParamHelper.GetBool(p, "switch_dampeners", false))
            {
                var ig = seated as Sandbox.ModAPI.Ingame.IMyShipController;
                var term = seated as IMyTerminalBlock;
                if (ig != null && term != null)
                {
                    term.SetValueBool("DampenersOverride", !ig.DampenersOverride);
                }
                actionsLog.Add("Toggled Inertial Dampeners (Z)");
            }
            if (ParamHelper.GetBool(p, "switch_landing_gears", false))
            {
                seated.SwitchLandingGears();
                actionsLog.Add("Toggled Landing Gears (P)");
            }
            if (ParamHelper.GetBool(p, "switch_lights", false))
            {
                seated.SwitchLights();
                actionsLog.Add("Toggled Ship Lights (L)");
            }
            if (ParamHelper.GetBool(p, "switch_thrusters", false))
            {
                seated.SwitchThrusts();
                actionsLog.Add("Toggled Thrusters");
            }
            if (ParamHelper.GetBool(p, "switch_handbrake", false))
            {
                seated.SwitchHandbrake();
                actionsLog.Add("Toggled Handbrake");
            }
            if (ParamHelper.GetBool(p, "switch_reactors", false))
            {
                seated.SwitchReactors();
                actionsLog.Add("Toggled Ship Power (Y)");
            }

            // Trigger 1 or more G-menu toolbar hotkey slots (1..9)
            int page = Math.Max(0, Math.Min(9, ParamHelper.GetInt(p, "page", 0)));
            var slotsToTrigger = new List<int>();
            if (p != null && p.ContainsKey("trigger_slot") && p["trigger_slot"] != null)
            {
                slotsToTrigger.Add(ParamHelper.GetInt(p, "trigger_slot", 0));
            }
            var multiSlots = (p != null && p.ContainsKey("trigger_slots")) ? (p["trigger_slots"] as IList) : null;
            if (multiSlots != null)
            {
                for (int i = 0; i < multiSlots.Count; i++)
                    slotsToTrigger.Add(Convert.ToInt32(multiSlots[i]));
            }

            if (slotsToTrigger.Count > 0 && seated.Toolbar != null)
            {
                for (int i = 0; i < slotsToTrigger.Count; i++)
                {
                    int s1 = slotsToTrigger[i];
                    if (s1 < 1 || s1 > 9) continue;
                    int idx = (s1 - 1) + page * 9;
                    MyToolbarItem item = seated.Toolbar.GetItemAtIndex(idx);
                    string label = (item != null && item.DisplayName != null) ? item.DisplayName.ToString() : "empty";
                    seated.Toolbar.ActivateItemAtIndex(idx, false);
                    actionsLog.Add(string.Format("Pressed Toolbar Slot {0} (Page {1}): '{2}'", s1, page + 1, label));
                }
            }

            int durationTicks = Math.Max(0, Math.Min(600, ParamHelper.GetInt(p, "duration_ticks", 0)));
            bool exitAfter = ParamHelper.GetBool(p, "exit_after", false);

            Vector3D moveD = (p != null && p.ContainsKey("move_indicator") && p["move_indicator"] != null)
                ? ParamHelper.GetVec3D(p["move_indicator"], Vector3D.Zero)
                : Vector3D.Zero;
            Vector3 moveVec = new Vector3(
                MathHelper.Clamp((float)moveD.X, -1f, 1f),
                MathHelper.Clamp((float)moveD.Y, -1f, 1f),
                MathHelper.Clamp((float)moveD.Z, -1f, 1f));

            Vector2 rotVec = Vector2.Zero;
            var rotList = (p != null && p.ContainsKey("rotation_indicator")) ? (p["rotation_indicator"] as IList) : null;
            if (rotList != null && rotList.Count >= 2)
            {
                rotVec = new Vector2(Convert.ToSingle(rotList[0]), Convert.ToSingle(rotList[1]));
            }
            float roll = (float)ParamHelper.GetDouble(p, "roll_indicator", 0.0);

            if (durationTicks > 0)
            {
                return new SeatedPilotFlightJob(seated, moveVec, rotVec, roll, durationTicks, exitAfter, actionsLog);
            }

            if (exitAfter)
            {
                ExitCurrentCockpitNow();
                actionsLog.Add("Exited Cockpit.");
            }

            return new Dictionary<string, object>
            {
                { "ok", true },
                { "actions_executed", actionsLog },
                { "cockpit_state", BuildSeatedCockpitState(seated) }
            };
        }
    }

    internal class BoardCockpitJob : IMultiTickJob
    {
        private readonly MyCharacter _ch;
        private readonly IMyCubeGrid _grid;
        private readonly MyCockpit _cockpit;
        private readonly Vector3D _targetFeet;
        private readonly double _speedMps;
        private readonly bool _walkMode;
        private int _ticks;

        public BoardCockpitJob(
            MyCharacter ch,
            IMyCubeGrid grid,
            MyCockpit cockpit,
            Vector3D targetFeet,
            double speedMps,
            bool walkMode)
        {
            _ch = ch;
            _grid = grid;
            _cockpit = cockpit;
            _targetFeet = targetFeet;
            _speedMps = speedMps;
            _walkMode = walkMode;

            if (!walkMode)
                CharacterController.EnsureJetpackAndDampeners(_ch, true, true);
        }

        public bool TickOnGameThread(out object result, out string error)
        {
            result = null;
            error = null;

            if (_ch == null || _ch.Closed || _ch.IsDead)
            {
                error = "Character unavailable while approaching Cockpit.";
                return true;
            }
            if (_cockpit == null || _cockpit.Closed || !_cockpit.IsFunctional)
            {
                error = "Target Cockpit closed or became non-functional before boarding.";
                return true;
            }

            _ticks++;
            Vector3D cur = _ch.PositionComp.GetPosition();
            Vector3D cpCenter = _cockpit.PositionComp.WorldAABB.Center;
            Vector3D upVec = CharacterController.GetLocalUpVector(cur, _grid, _ch);
            double surfaceDist = CharacterController.DistanceToCockpitSurface(_ch, _cockpit);
            Vector3D delta = _targetFeet - cur;
            double distToFeet = delta.Length();
            double stepM = _speedMps / 60.0;

            if (surfaceDist <= 2.3 || distToFeet <= Math.Max(0.18, stepM * 1.25) || _ticks >= 360)
            {
                if (surfaceDist > 3.2)
                {
                    CharacterController.SetCharacterPoseAndAim(_ch, _targetFeet, upVec, cpCenter);
                }
                else
                {
                    CharacterController.SetCharacterPoseAndAim(_ch, cur, upVec, cpCenter);
                }

                double finalDist = CharacterController.DistanceToCockpitSurface(_ch, _cockpit);
                CharacterController.BoardCockpitNow(_ch, _cockpit);
                var st = CharacterController.BuildSeatedCockpitState(_cockpit);
                st["approach_ticks"] = _ticks;
                st["boarding_distance_m"] = Math.Round(finalDist, 2);
                st["approached_automatically"] = true;
                result = st;
                return true;
            }

            Vector3D nextPos = cur + (delta / distToFeet) * stepM;
            CharacterController.SetCharacterPoseAndAim(_ch, nextPos, upVec, cpCenter);
            return false;
        }
    }

    internal class SeatedPilotFlightJob : IMultiTickJob
    {
        private readonly MyShipController _sc;
        private readonly Vector3 _move;
        private readonly Vector2 _rot;
        private readonly float _roll;
        private readonly int _targetTicks;
        private readonly bool _exitAfter;
        private readonly List<string> _actionsLog;
        private readonly Vector3D _startPos;
        private readonly Vector3D _upVec;
        private int _ticks;

        public SeatedPilotFlightJob(
            MyShipController sc,
            Vector3 move,
            Vector2 rot,
            float roll,
            int targetTicks,
            bool exitAfter,
            List<string> actionsLog)
        {
            _sc = sc;
            _move = move;
            _rot = rot;
            _roll = roll;
            _targetTicks = targetTicks;
            _exitAfter = exitAfter;
            _actionsLog = actionsLog ?? new List<string>();
            _startPos = sc.PositionComp.GetPosition();
            _upVec = CharacterController.GetLocalUpVector(_startPos, sc.CubeGrid, null);
        }

        public bool TickOnGameThread(out object result, out string error)
        {
            result = null;
            error = null;

            if (_sc == null || _sc.Closed)
            {
                error = "Cockpit closed during pilot flight input.";
                return true;
            }

            _ticks++;
            if (_ticks <= _targetTicks)
            {
                _sc.MoveAndRotate(_move, _rot, _roll);
                return false;
            }

            _sc.MoveAndRotateStopped();
            Vector3D endPos = _sc.PositionComp.GetPosition();
            double totalDisp = Math.Round(Vector3D.Distance(_startPos, endPos), 3);
            double altDelta = Math.Round(Vector3D.Dot(endPos - _startPos, _upVec), 3);
            _actionsLog.Add(string.Format("Applied seated flight input {0} for {1} ticks (altitude delta {2:+0.00;-0.00;0.00}m)", _move, _targetTicks, altDelta));

            if (_exitAfter)
            {
                CharacterController.ExitCurrentCockpitNow();
                _actionsLog.Add("Exited Cockpit.");
            }

            result = new Dictionary<string, object>
            {
                { "ok", true },
                { "flight_ticks", _targetTicks },
                { "start_position", ParamHelper.ToArray(_startPos) },
                { "end_position", ParamHelper.ToArray(endPos) },
                { "displacement_meters", totalDisp },
                { "altitude_delta_meters", altDelta },
                { "actions_executed", _actionsLog },
                { "cockpit_state", CharacterController.BuildSeatedCockpitState(_sc) }
            };
            return true;
        }
    }
}
