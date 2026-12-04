import bpy

from bpy.types import Panel

from . import plugin_operators
from .core import animation_lists
from .icon_viewer import IconsLoader
from .plugin_operators import ConnectOperator
from .plugin_skeletons import MotiveArmatureOperator
from .repository.action import ActionRepository


class PluginMotive(Panel):
    bl_idname = "VIEW3D_PT_plugin_motive"
    bl_label = "Optitrack"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"

    def draw(self, context):
        layout = self.layout

        row = layout.row(align=True)
        row.label(text="Motive Plugin", icon_value=IconsLoader.get_icon("Motive"))


class InitialSettings(Panel):
    bl_idname = "VIEW3D_PT_initial_settings"
    bl_label = "Settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"

    def draw(self, context):
        layout = self.layout
        Scene = context.scene
        initprop = Scene.init_prop

        box = layout.box()
        box.prop(initprop, "server_address")
        box.prop(initprop, "client_address")
        box2 = box.box()
        row = box2.row(align=True)
        row.label(text="Set Transmission Type to")
        row = box2.row(align=True)
        row.label(text="Multicast in Streaming Settings.")


class Connection(Panel):
    bl_idname = "VIEW3D_PT_connection"
    bl_label = "Connection"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"

    def draw(self, context):
        layout = self.layout

        row = layout.row(align=True)
        if context.window_manager.connection_status:
            row.operator(
                plugin_operators.ResetOperator.bl_idname,
                text=plugin_operators.ResetOperator.bl_label,
                icon_value=IconsLoader.get_icon("Stop"),
            )

            row = layout.row(align=True)
            row.label(text="Motive Assets (ID: Name)")
            row = layout.row(align=True)
            client = ConnectOperator.connection_setup.streaming_client
            obj_ls = client.desc_dict if client else None
            if obj_ls:
                box = layout.box()
                for key, val in obj_ls.items():
                    if key == "rb_desc":
                        for k1, v1 in val.items():
                            row = box.row(align=True)
                            row.label(
                                text=str(k1) + " : " + str(v1["name"]),
                                icon_value=IconsLoader.get_icon("RigidBody"),
                            )

                    if key == "ske_desc":
                        for k2, v2 in val.items():
                            row = box.row(align=True)
                            row.label(
                                text=str(k2) + " : " + str(v2["name"]),
                                icon="OUTLINER_OB_ARMATURE",
                            )
            else:
                box = layout.box()
                row = box.row(align=True)

            row = layout.row(align=True)
            row.operator(
                plugin_operators.RefreshAssetsOperator.bl_idname,
                text=plugin_operators.RefreshAssetsOperator.bl_label,
                icon_value=IconsLoader.get_icon("Refresh"),
            )

            layout.row().separator()
            row = layout.row(align=True)
            row.operator(
                MotiveArmatureOperator.bl_idname,
                text=MotiveArmatureOperator.bl_label,
                icon="OUTLINER_OB_ARMATURE",
            )

            row = layout.row(align=True)
            if context.window_manager.start_status:
                row.label(
                    text="Receiving", icon_value=IconsLoader.get_icon("Checkmark")
                )
                row.operator(
                    plugin_operators.PauseOperator.bl_idname,
                    text=plugin_operators.PauseOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Pause"),
                )
            else:
                row.operator(
                    plugin_operators.StartOperator.bl_idname,
                    text=plugin_operators.StartOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Awaiting"),
                )

        else:
            layout.operator(
                plugin_operators.ConnectOperator.bl_idname,
                text=plugin_operators.ConnectOperator.bl_label,
                icon_value=IconsLoader.get_icon("Connect"),
            )


class Recorder(Panel):
    bl_idname = "VIEW3D_PT_recorder"
    bl_label = "Recorder"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_connection"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        Scene = context.scene
        initprop = Scene.init_prop

        row = layout.row(align=True)
        if context.window_manager.connection_status:
            # no definite keyframes
            row.enabled = not initprop.custom_recording
            if context.window_manager.record2_status:
                row.operator(
                    plugin_operators.StopRecordOperator.bl_idname,
                    text=plugin_operators.StopRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("RecordStop"),
                )
            else:
                row.operator(
                    plugin_operators.StartRecordOperator.bl_idname,
                    text=plugin_operators.StartRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Record"),
                )

            row = layout.row(align=True)
            row.prop(initprop, "custom_recording")

            # selective keyframes
            row = layout.row(align=True)
            row.enabled = initprop.custom_recording
            row.operator(
                plugin_operators.StartEndFrameOperator.bl_idname,
                text="Select Frame Range",
            )
            row = layout.row(align=True)
            row.enabled = initprop.custom_recording
            if context.window_manager.record1_status:
                row.operator(
                    plugin_operators.StopFrameRecordOperator.bl_idname,
                    text=plugin_operators.StopRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("RecordStop"),
                )
            else:
                row.operator(
                    plugin_operators.StartFrameRecordOperator.bl_idname,
                    text=plugin_operators.StartRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Record"),
                )

            layout.label(
                text=f"Current Action Name: {ActionRepository.get_action_name()}"
            )
            row = layout.row(align=True)
            row.operator(
                plugin_operators.newActionOperator.bl_idname,
                text=plugin_operators.newActionOperator.bl_label,
            )
        else:
            row.label(text="Start the connection first")


# Object Properties Pane
class AssignObjects(Panel):
    bl_idname = "OBJECT_PT_assign_objects"
    bl_label = "Motive: Assign Assets"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_options = {"HEADER_LAYOUT_EXPAND"}

    def draw(self, context):
        layout = self.layout
        obj = context.active_object or context.object

        if not obj:
            row = layout.row(align=True)
            row.label(text="Select an object.")
            return

        layout.use_property_split = False

        existing_conn = plugin_operators.ConnectOperator.connection_setup
        if existing_conn.streaming_client:
            existing_conn.get_desc_dict(context)

        objprop = getattr(obj, "obj_prop", None)

        if obj.type in ["MESH", "EMPTY", "CAMERA"]:
            row = layout.row(align=True)
            row.label(text="Attach to Rigid Body:", icon="SNAP_INCREMENT")

            if objprop and existing_conn.streaming_client:
                row = layout.row(align=True)
                row.prop(objprop, "rigid_bodies", text=obj.name)
            else:
                row = layout.row(align=True)
                row.label(text="Start the connection first.", icon="INFO")

        elif obj.type == "ARMATURE":
            row = layout.row(align=True)
            row.label(text="Attach to Motive Skeleton:", icon="OUTLINER_OB_ARMATURE")

            if objprop and existing_conn.streaming_client:
                row = layout.row(align=True)
                row.prop(objprop, "skeletons", text="")
            else:
                row = layout.row(align=True)
                row.label(text="Start Motive connection to stream.", icon="INFO")

            # Real-time character bone retargeting controls
            self.draw_actor_retarget(layout, obj)

    @staticmethod
    def draw_actor_retarget(layout, obj):
        layout.separator()

        ctrl_box = layout.box()
        ctrl_box.label(text="Actor Bone Mapping & Reference Pose:")
        btn_row = ctrl_box.row(align=True)
        btn_row.operator("motive.detect_actor_bones", text="Auto Detect", icon="AUTO")
        btn_row.operator("motive.init_tpose", text="Set as T-Pose")
        btn_row.operator("motive.reset_tpose", text="Reset to T-Pose")

        custom_data = obj.get("CUSTOM")
        if not (custom_data and custom_data.get("motive_tpose_bones")):
            ctrl_box.label(text="Optional: Set reference T-Pose if needed.", icon="INFO")

        draw_custom_scheme_controls(layout)

        body_box = layout.box()
        body_box.label(text="Body Bones:")
        for bone_key in animation_lists.BODY_BONE_KEYS:
            row = body_box.split(factor=0.34, align=True)
            row.label(text=f"{bone_key}:")
            row.prop_search(obj, f"motive_actor_{bone_key}", obj.pose, "bones", text="")

        finger_box = layout.box()
        finger_box.label(text="Hand & Finger Bones:", icon="VIEW_PAN")
        for bone_key in animation_lists.FINGER_BONE_KEYS:
            row = finger_box.split(factor=0.38, align=True)
            row.label(text=f"{bone_key}:")
            row.prop_search(obj, f"motive_actor_{bone_key}", obj.pose, "bones", text="")


def draw_custom_scheme_controls(layout):
    scheme_box = layout.box()
    scheme_box.label(text="Custom Naming Schemes:")
    scheme_box.operator("motive.save_custom_bones", text="Save Current Naming Scheme")

    btn_row = scheme_box.row(align=True)
    btn_row.scale_y = 0.95
    btn_row.operator("motive.import_custom_schemes", text="Import")
    btn_row.operator("motive.export_custom_schemes", text="Export")

    clear_row = btn_row.row(align=True)
    clear_row.alignment = "RIGHT"
    clear_row.operator("motive.clear_custom_bones", text="", icon="X")


class AllocatedObjects(Panel):
    bl_idname = "OBJECT_PT_allocated_objects"
    bl_label = "Motive: Assets in Use"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_parent_id = "OBJECT_PT_assign_objects"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(
        cls, context
    ):  # sub panel created only if there are assigned motive objects to show
        d = plugin_operators.ConnectOperator.connection_setup.assets_blender
        if d:
            if ("rigid_body" in d and bool(d["rigid_body"])) or (
                "skeleton" in d and bool(d["skeleton"])
            ):
                return True

    def draw(self, context):
        existing_conn = plugin_operators.ConnectOperator.connection_setup
        layout = self.layout
        desc_source = (
            existing_conn.assets_motive
            or (existing_conn.streaming_client.desc_dict if existing_conn.streaming_client else {})
            or {}
        )
        for key, val in list(existing_conn.assets_blender.items()):
            for k, v in list(val.items()):
                m_ID = k
                b_ID = v.get("b_ID")
                rev_entry = existing_conn.rev_assets_blender.get(b_ID)
                if not rev_entry or not rev_entry.get("obj"):
                    continue
                try:
                    b_obj_name = rev_entry["obj"].name
                except ReferenceError:
                    continue

                row = layout.row(align=True)
                row.alert = True

                if key == "rigid_body":
                    m_obj_name = desc_source.get("rb_desc", {}).get(k, {}).get("name", f"RB_{k}")
                    row.label(
                        text=b_obj_name + " : " + str(m_ID) + " : " + str(m_obj_name),
                        icon="OUTLINER_DATA_MESH",
                    )

                elif key == "skeleton":
                    m_obj_name = desc_source.get("ske_desc", {}).get(k, {}).get("name", f"Skeleton_{k}")
                    row.label(
                        text=b_obj_name + " : " + str(m_ID) + " : " + str(m_obj_name),
                        icon="OUTLINER_OB_ARMATURE",
                    )


class AllocatedArmatureBones(Panel):
    bl_idname = "OBJECT_PT_allocated_arm_bones"
    bl_label = "Motive: Skeleton Bones"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_parent_id = "OBJECT_PT_allocated_objects"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(
        cls, context
    ):  # sub panel created only if there are assigned skeleton bones to show
        if (
            "skeleton"
            in plugin_operators.ConnectOperator.connection_setup.assets_blender
        ):
            if plugin_operators.ConnectOperator.connection_setup.assets_blender[
                "skeleton"
            ]:
                return True

    def draw(self, context):
        existing_conn = plugin_operators.ConnectOperator.connection_setup
        layout = self.layout
        desc_source = (
            existing_conn.assets_motive
            or (existing_conn.streaming_client.desc_dict if existing_conn.streaming_client else {})
            or {}
        )
        for key, val in existing_conn.assets_blender.get("skeleton", {}).items():
            ske_info = desc_source.get("ske_desc", {}).get(key, {})
            row = layout.row(align=True)
            row.alert = True
            row.label(text=ske_info.get("name", f"Skeleton_{key}") + ": ")
            for k, v in val.get("ske_rb_map", {}).get("b_to_m", {}).items():
                rb_name = ske_info.get("rb_id", {}).get(v, {}).get("name", str(v))
                row = layout.row(align=True)
                row.label(text=f"{k} : {v} : {rb_name}")


class Info(Panel):
    bl_idname = "VIEW3D_PT_info"
    bl_label = "Info"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout

        row = layout.row(align=True)
        row.label(
            text="OptiTrack Documentation", icon_value=IconsLoader.get_icon("Info")
        )
        row = layout.row(align=True)

        row.operator("wm.url_open", text="Website").url = "https://optitrack.com"
        row.operator("wm.url_open", text="Documentation").url = (
            "https://docs.optitrack.com/plugins/optitrack-blender-plugin/optitrack-blender-plugin"
        )
