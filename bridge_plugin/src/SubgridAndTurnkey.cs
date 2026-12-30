using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using Sandbox.Game.Entities;
using Sandbox.Game.Entities.Cube;
using Sandbox.Game.GameSystems;
using Sandbox.Game.Screens.Helpers;
using Sandbox.ModAPI;
using Sandbox.ModAPI.Interfaces;
using VRage.Game;
using VRage.Game.GUI.TextPanel;
using VRage.Game.ModAPI;
using VRageMath;

namespace SpaceEngineersMcpBridge
{
    public class SubgridAndTurnkey
    {
        private readonly GridBuilder _gridBuilder;

        public SubgridAndTurnkey(GridBuilder gridBuilder)
        {
            _gridBuilder = gridBuilder;
        }

        private IMyTerminalBlock ResolveTerminalBlock(IMyCubeGrid grid, Dictionary<string, object> p, string posKey = "block_pos", string nameKey = "block_name")
        {
            if (p != null && p.ContainsKey(posKey) && p[posKey] != null)
            {
                Vector3I pos = ParamHelper.GetVec3I(p[posKey], Vector3I.Zero);
                IMySlimBlock slim = grid.GetCubeBlock(pos);
                if (slim != null && slim.FatBlock is IMyTerminalBlock)
                    return (IMyTerminalBlock)slim.FatBlock;
            }

            string targetName = ParamHelper.GetString(p, nameKey, "");
            if (!string.IsNullOrEmpty(targetName))
            {
                var blocks = new List<IMySlimBlock>();
                grid.GetBlocks(blocks);
                IMyTerminalBlock partial = null;
                foreach (IMySlimBlock b in blocks)
                {
                    var t = b.FatBlock as IMyTerminalBlock;
                    if (t != null && t.CustomName != null)
                    {
                        if (string.Equals(t.CustomName, targetName, StringComparison.OrdinalIgnoreCase))
                            return t;
                        if (t.CustomName.IndexOf(targetName, StringComparison.OrdinalIgnoreCase) >= 0)
                            partial = t;
                    }
                }
                if (partial != null)
                    return partial;
            }

            throw new ArgumentException("Could not find target terminal block by position or name on grid " + grid.DisplayName);
        }

        public Dictionary<string, object> AttachSubgrid(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            IMyTerminalBlock block = ResolveTerminalBlock(grid, p);
            bool useSmallHead = ParamHelper.GetBool(p, "small_head", false);

            // Try built-in terminal actions first (handles Wheels, Rotors, Hinges, Pistons cleanly via SE physics!)
            string[] candidateActions = useSmallHead
                ? new string[] { "Add Small Top Part", "AddSmallRotorTopPart", "Add Top Part", "AddRotorTopPart", "Add Wheel" }
                : new string[] { "Add Top Part", "AddRotorTopPart", "Add Wheel" };

            string appliedAction = null;
            foreach (string actName in candidateActions)
            {
                ITerminalAction action = block.GetActionWithName(actName);
                if (action != null)
                {
                    action.Apply(block);
                    appliedAction = actName;
                    break;
                }
            }

            IMyCubeGrid topGrid = null;
            var mech = block as IMyMechanicalConnectionBlock;
            if (mech != null)
            {
                topGrid = mech.TopGrid;
            }

            return new Dictionary<string, object>
            {
                { "base_grid_id", grid.EntityId },
                { "base_block_name", block.CustomName },
                { "applied_action", appliedAction },
                { "attached", topGrid != null },
                { "subgrid_id", topGrid != null ? topGrid.EntityId : 0L },
                { "subgrid_name", topGrid != null ? topGrid.DisplayName : null },
                { "subgrid_size", topGrid != null ? topGrid.GridSizeEnum.ToString() : null }
            };
        }

        public Dictionary<string, object> ConfigureTerminal(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            var results = new List<string>();

            // Optional Block Group creation
            string createGroupName = ParamHelper.GetString(p, "create_group_name", "");
            var groupPositions = p != null && p.ContainsKey("group_block_positions") ? (p["group_block_positions"] as IList) : null;
            if (!string.IsNullOrEmpty(createGroupName) && groupPositions != null)
            {
                var myGrid = grid as MyCubeGrid;
                if (myGrid != null)
                {
                    var ctor = typeof(MyBlockGroup).GetConstructor(
                        BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public,
                        null, Type.EmptyTypes, null);
                    FieldInfo blocksField = typeof(MyBlockGroup).GetField(
                        "Blocks", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                    if (ctor != null && blocksField != null)
                    {
                        var bg = (MyBlockGroup)ctor.Invoke(null);
                        bg.Name.Clear().Append(createGroupName);
                        var blockSet = (HashSet<MyTerminalBlock>)blocksField.GetValue(bg);
                        foreach (object item in groupPositions)
                        {
                            Vector3I pos = ParamHelper.GetVec3I(item, Vector3I.Zero);
                            IMySlimBlock slim = grid.GetCubeBlock(pos);
                            var termBlk = slim != null ? (slim.FatBlock as MyTerminalBlock) : null;
                            if (termBlk != null)
                                blockSet.Add(termBlk);
                        }
                        myGrid.ModifyGroup(bg);
                        results.Add("Created/updated group '" + createGroupName + "' with " + blockSet.Count + " blocks.");
                    }
                }
            }

            // Optional single or multi-block property/action configuration
            if ((p.ContainsKey("block_pos") && p["block_pos"] != null) || !string.IsNullOrEmpty(ParamHelper.GetString(p, "block_name", "")))
            {
                IMyTerminalBlock term = ResolveTerminalBlock(grid, p);

                string newName = ParamHelper.GetString(p, "new_name", "");
                if (!string.IsNullOrEmpty(newName))
                {
                    term.CustomName = newName;
                    results.Add("Renamed to '" + newName + "'");
                }

                if (p.ContainsKey("custom_data") && p["custom_data"] != null)
                {
                    term.CustomData = p["custom_data"].ToString();
                    results.Add("Updated CustomData");
                }

                var props = p.ContainsKey("properties") ? (p["properties"] as Dictionary<string, object>) : null;
                if (props != null)
                {
                    foreach (var kv in props)
                    {
                        ITerminalProperty prop = term.GetProperty(kv.Key);
                        if (prop == null)
                        {
                            results.Add("Skipped unknown property '" + kv.Key + "'");
                            continue;
                        }
                        if (prop.Is<bool>())
                        {
                            term.SetValueBool(kv.Key, Convert.ToBoolean(kv.Value));
                            results.Add("Set bool " + kv.Key + "=" + kv.Value);
                        }
                        else if (prop.Is<float>())
                        {
                            term.SetValueFloat(kv.Key, Convert.ToSingle(kv.Value));
                            results.Add("Set float " + kv.Key + "=" + kv.Value);
                        }
                        else if (prop.Is<long>())
                        {
                            term.SetValue<long>(kv.Key, Convert.ToInt64(kv.Value));
                            results.Add("Set long " + kv.Key + "=" + kv.Value);
                        }
                        else if (prop.Is<Color>())
                        {
                            Vector3D rgb = ParamHelper.GetVec3D(kv.Value, new Vector3D(255, 255, 255));
                            term.SetValueColor(kv.Key, new Color((int)rgb.X, (int)rgb.Y, (int)rgb.Z));
                            results.Add("Set color " + kv.Key);
                        }
                    }
                }

                string triggerAction = ParamHelper.GetString(p, "trigger_action", "");
                if (!string.IsNullOrEmpty(triggerAction))
                {
                    ITerminalAction act = term.GetActionWithName(triggerAction);
                    if (act == null)
                        throw new ArgumentException("Unknown terminal action '" + triggerAction + "' on block " + term.CustomName);
                    act.Apply(term);
                    results.Add("Triggered action '" + triggerAction + "'");
                }
            }

            return new Dictionary<string, object>
            {
                { "grid_id", grid.EntityId },
                { "changes", results }
            };
        }

        public Dictionary<string, object> ConfigureCockpitToolbar(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            IMyTerminalBlock term = ResolveTerminalBlock(grid, p, "cockpit_pos", "cockpit_name");
            var cockpit = term as MyShipController;
            if (cockpit == null || cockpit.Toolbar == null)
                throw new ArgumentException("Target block '" + term.CustomName + "' is not a Cockpit / ShipController with a Toolbar.");

            var bindings = p != null && p.ContainsKey("bindings") ? (p["bindings"] as IList) : null;
            if (bindings == null)
                throw new ArgumentException("configure_cockpit_toolbar requires a 'bindings' array.");

            var myGrid = grid as MyCubeGrid;
            int boundCount = 0;

            foreach (object item in bindings)
            {
                var b = item as Dictionary<string, object>;
                if (b == null) continue;

                // slot: 1..9 (1-indexed for user convenience, or 0..8 if 0-indexed), page: 0..8
                int slot1Based = ParamHelper.GetInt(b, "slot", 1);
                int page = ParamHelper.GetInt(b, "page", 0);
                int slotIdx = Math.Max(0, Math.Min(8, slot1Based - 1)) + page * 9;
                string actionId = ParamHelper.GetString(b, "action", "OnOff");
                string groupName = ParamHelper.GetString(b, "target_group", "");

                MyObjectBuilder_ToolbarItem tbOb = null;
                FieldInfo gridGroupsField = typeof(MyCubeGrid).GetField(
                    "BlockGroups", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var gridBlockGroups = (myGrid != null && gridGroupsField != null)
                    ? (gridGroupsField.GetValue(myGrid) as List<MyBlockGroup>)
                    : null;
                if (!string.IsNullOrEmpty(groupName) && gridBlockGroups != null)
                {
                    foreach (MyBlockGroup grp in gridBlockGroups)
                    {
                        if (string.Equals(grp.Name.ToString(), groupName, StringComparison.OrdinalIgnoreCase))
                        {
                            var grpOb = MyToolbarItemFactory.TerminalGroupObjectBuilderFromGroup(grp);
                            grpOb._Action = actionId;
                            grpOb.BlockEntityId = cockpit.EntityId;
                            tbOb = grpOb;
                            break;
                        }
                    }
                }
                else
                {
                    IMyTerminalBlock targetBlk = ResolveTerminalBlock(grid, b, "target_pos", "target_name");
                    var myTarget = targetBlk as MyTerminalBlock;
                    if (myTarget != null)
                    {
                        var blkOb = MyToolbarItemFactory.TerminalBlockObjectBuilderFromBlock(myTarget);
                        blkOb._Action = actionId;
                        string pbArg = ParamHelper.GetString(b, "argument", "");
                        if (!string.IsNullOrEmpty(pbArg) && blkOb.Parameters != null)
                        {
                            blkOb.Parameters.Clear();
                            blkOb.Parameters.Add(new MyObjectBuilder_ToolbarItemActionParameter
                            {
                                TypeCode = TypeCode.String,
                                Value = pbArg
                            });
                        }
                        tbOb = blkOb;
                    }
                }

                if (tbOb != null)
                {
                    MyToolbarItem tbItem = MyToolbarItemFactory.CreateToolbarItem(tbOb);
                    if (tbItem != null)
                    {
                        cockpit.Toolbar.SetItemAtIndex(slotIdx, tbItem);
                        boundCount++;
                    }
                }
            }

            return new Dictionary<string, object>
            {
                { "cockpit", cockpit.CustomName },
                { "slots_bound", boundCount }
            };
        }

        public Dictionary<string, object> ConfigureLcd(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            IMyTerminalBlock term = ResolveTerminalBlock(grid, p);
            int surfaceIdx = ParamHelper.GetInt(p, "surface_index", 0);

            Sandbox.ModAPI.Ingame.IMyTextSurface surface = term as Sandbox.ModAPI.Ingame.IMyTextSurface;
            if (surface == null)
            {
                var provider = term as Sandbox.ModAPI.Ingame.IMyTextSurfaceProvider;
                if (provider == null || surfaceIdx < 0 || surfaceIdx >= provider.SurfaceCount)
                    throw new ArgumentException("Block '" + term.CustomName + "' has no text surface at index " + surfaceIdx);
                surface = provider.GetSurface(surfaceIdx);
            }

            string scriptName = ParamHelper.GetString(p, "script_name", "");
            if (!string.IsNullOrEmpty(scriptName))
            {
                surface.ContentType = ContentType.SCRIPT;
                surface.Script = scriptName;
            }
            else
            {
                surface.ContentType = ContentType.TEXT_AND_IMAGE;
                string text = ParamHelper.GetString(p, "text", "");
                bool append = ParamHelper.GetBool(p, "append", false);
                surface.WriteText(text, append);
                if (p.ContainsKey("font_size"))
                    surface.FontSize = (float)ParamHelper.GetDouble(p, "font_size", 1.0);
            }

            if (p.ContainsKey("font_color") && p["font_color"] != null)
            {
                Vector3D c = ParamHelper.GetVec3D(p["font_color"], new Vector3D(255, 255, 255));
                surface.FontColor = new Color((int)c.X, (int)c.Y, (int)c.Z);
                surface.ScriptForegroundColor = surface.FontColor;
            }
            if (p.ContainsKey("background_color") && p["background_color"] != null)
            {
                Vector3D c = ParamHelper.GetVec3D(p["background_color"], new Vector3D(0, 0, 0));
                surface.BackgroundColor = new Color((int)c.X, (int)c.Y, (int)c.Z);
                surface.ScriptBackgroundColor = surface.BackgroundColor;
            }

            return new Dictionary<string, object>
            {
                { "block", term.CustomName },
                { "surface_index", surfaceIdx },
                { "content_type", surface.ContentType.ToString() },
                { "script", surface.Script }
            };
        }

        public Dictionary<string, object> UploadPbScript(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            IMyTerminalBlock term = ResolveTerminalBlock(grid, p);
            var pb = term as IMyProgrammableBlock;
            if (pb == null)
                throw new ArgumentException("Target block '" + term.CustomName + "' is not a Programmable Block.");

            string code = ParamHelper.GetString(p, "code", "");
            pb.ProgramData = code;
            pb.Recompile();

            bool ran = false;
            if (!pb.HasCompileErrors && ParamHelper.GetBool(p, "run_after_compile", false))
            {
                string arg = ParamHelper.GetString(p, "run_argument", "");
                ran = pb.TryRun(arg);
            }

            return new Dictionary<string, object>
            {
                { "programmable_block", pb.CustomName },
                { "has_compile_errors", pb.HasCompileErrors },
                { "detailed_info", pb.DetailedInfo },
                { "executed", ran }
            };
        }

        public Dictionary<string, object> LoadIntoProjector(Dictionary<string, object> p)
        {
            IMyCubeGrid grid = ParamHelper.ResolveGrid(p);
            IMyTerminalBlock term = ResolveTerminalBlock(grid, p, "projector_pos", "projector_name");
            var proj = term as IMyProjector;
            if (proj == null)
                throw new ArgumentException("Target block '" + term.CustomName + "' is not a Projector.");

            string sbcPath = ParamHelper.GetString(p, "sbc_path", "");
            if (string.IsNullOrEmpty(sbcPath))
                throw new ArgumentException("load_into_projector requires 'sbc_path'.");

            if (p.ContainsKey("offset") && p["offset"] != null)
                proj.ProjectionOffset = ParamHelper.GetVec3I(p["offset"], Vector3I.Zero);
            if (p.ContainsKey("rotation") && p["rotation"] != null)
                proj.ProjectionRotation = ParamHelper.GetVec3I(p["rotation"], Vector3I.Zero);

            bool ok = proj.LoadBlueprint(sbcPath);
            proj.UpdateOffsetAndRotation();

            return new Dictionary<string, object>
            {
                { "projector", proj.CustomName },
                { "loaded", ok },
                { "total_blocks", proj.TotalBlocks },
                { "remaining_blocks", proj.RemainingBlocks },
                { "buildable_blocks_now", proj.BuildableBlocksCount },
                { "remaining_armor_blocks", proj.RemainingArmorBlocks }
            };
        }
    }
}
