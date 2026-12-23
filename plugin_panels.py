# Implements the plugin's panels. They draw state and buttons, and change nothing.
# - Motive tab in the 3D Viewport sidebar: Settings, Connection, Recorder, Info
# - Motive: Assign Assets and Motive: Assets in Use in Properties -> Object

from bpy.types import Panel
from .blender_utils import timeline_playing
from .connection import natnet
from .icon_viewer import IconsLoader
from .plugin_operators import (
    AddMotiveArmatureOperator,
    NewActionOperator,
    PauseReceiverOperator,
    RefreshAssetsOperator,
    ShowMarkersOperator,
    StartConnectionOperator,
    StartReceiverOperator,
    StartRecordOperator,
    StopConnectionOperator,
    StopRecordOperator,
)
from .receiver import receiver
from .repository.action import ActionRepository
from .repository.marker import UNLABELED
from .repository.rigid_body import RigidBodyRepository
from .repository.skeleton import SkeletonRepository

# 3D Viewport sidebar, Motive tab


class MotivePanel(Panel):
    """The Motive tab's top panel. The other sidebar panels sit inside it."""

    bl_idname = "VIEW3D_PT_plugin_motive"
    bl_label = "Optitrack"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"

    def draw(self, context):
        """Draws the plugin's title."""
        layout = self.layout

        row = layout.row(align=True)
        row.label(text="Motive Plugin", icon_value=IconsLoader.get_icon("Motive"))


# TODO: rename or re-section this to introduce settings that aren't connection related
class SettingsPanel(Panel):
    """The connection settings containing the Server and Client IPs."""

    bl_idname = "VIEW3D_PT_initial_settings"
    bl_label = "Settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"

    def draw(self, context):
        """Draws the IP fields and a reminder to stream with Multicast."""
        layout = self.layout
        initprop = context.scene.init_prop

        box = layout.box()
        box.prop(initprop, "server_address")
        box.prop(initprop, "client_address")
        box2 = box.box()
        row = box2.row(align=True)
        row.label(text="Set Transmission Type to")
        row = box2.row(align=True)
        row.label(text="Multicast in Streaming Settings.")


class AdvancedSettingsPanel(Panel):
    """Rarely changed settings, collapsed inside Settings."""

    bl_idname = "VIEW3D_PT_advanced_settings"
    bl_label = "Advanced"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_initial_settings"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        """Draws the Stream Markers switch."""
        self.layout.prop(context.scene.init_prop, "stream_markers")


class ConnectionPanel(Panel):
    """Connecting, Motive's asset list, and receiving."""

    bl_idname = "VIEW3D_PT_connection"
    bl_label = "Connection"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"

    def draw_marker_toggle(self, context, row, asset_name, text=""):
        """Draws a button that shows or hides an asset's markers."""
        asset = context.scene.init_prop.marker_assets.get(asset_name)
        row.operator(
            ShowMarkersOperator.bl_idname,
            text=text,
            icon_value=IconsLoader.get_icon("Marker"),
            depress=asset is not None and asset.show,
        ).asset_name = asset_name

    def draw_marker_color(self, context, row, asset_name):
        """Draws the color of an asset's markers while they're shown."""
        asset = context.scene.init_prop.marker_assets.get(asset_name)
        if asset is not None and asset.show:
            swatch = row.row(align=True)
            swatch.ui_units_x = 1.5
            swatch.prop(asset, "color", text="")

    def draw(self, context):
        """Disconnected draws Start Connection. Connected draws Stop Connection.
        Motive's asset list, Refresh Assets, Unlabeled Markers, Add Motive Armature,
        and Start Receiver or Pause items also included."""
        layout = self.layout

        row = layout.row(align=True)
        if context.window_manager.connection_status:
            row.operator(
                StopConnectionOperator.bl_idname,
                text=StopConnectionOperator.bl_label,
                icon_value=IconsLoader.get_icon("Stop"),
            )

            row = layout.row(align=True)
            row.label(text="Motive Assets (ID: Name)")
            row = layout.row(align=True)
            obj_ls = natnet.assets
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
                            self.draw_marker_color(context, row, v1["name"])
                            self.draw_marker_toggle(context, row, v1["name"])

                    if key == "ske_desc":
                        for k2, v2 in val.items():
                            row = box.row(align=True)
                            row.label(
                                text=str(k2) + " : " + str(v2["name"]),
                                icon="OUTLINER_OB_ARMATURE",
                            )
                            self.draw_marker_color(context, row, v2["name"])
                            self.draw_marker_toggle(context, row, v2["name"])
            else:
                box = layout.box()
                row = box.row(align=True)

            row = layout.row(align=True)
            row.operator(
                RefreshAssetsOperator.bl_idname,
                text=RefreshAssetsOperator.bl_label,
                icon_value=IconsLoader.get_icon("Refresh"),
            )

            layout.row().separator()
            row = layout.split(factor=0.75, align=True)
            toggle_row = row.row(align=True)
            self.draw_marker_toggle(
                context, toggle_row, UNLABELED, text="Unlabeled Markers"
            )
            self.draw_marker_color(context, toggle_row, UNLABELED)
            row.prop(context.scene.init_prop, "unlabeled_marker_count", text="")

            row = layout.row(align=True)
            row.operator(
                AddMotiveArmatureOperator.bl_idname,
                text=AddMotiveArmatureOperator.bl_label,
                icon="OUTLINER_OB_ARMATURE",
            )

            row = layout.row(align=True)
            receiving = context.window_manager.start_status
            if receiving and not receiver.hold_recorded:
                row.label(
                    text="Receiving", icon_value=IconsLoader.get_icon("Checkmark")
                )
                row.operator(
                    PauseReceiverOperator.bl_idname,
                    text=PauseReceiverOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Pause"),
                )
            else:
                row.operator(
                    StartReceiverOperator.bl_idname,
                    text=StartReceiverOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Awaiting"),
                )
                # explain the pause only while playback is what's blocking it
                if receiving and timeline_playing():
                    box = layout.box()
                    box.label(text="Playing back the recording.", icon="INFO")
                    box.label(text="Start Receiver stops playback.")

        else:
            layout.operator(
                StartConnectionOperator.bl_idname,
                text=StartConnectionOperator.bl_label,
                icon_value=IconsLoader.get_icon("Connect"),
            )


class RecorderPanel(Panel):
    """Recording controls inside the Connection panel."""

    bl_idname = "VIEW3D_PT_recorder"
    bl_label = "Recorder"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_connection"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        """Draws Start Record or Stop, the recording options, the scene's frame range,
        and the current take."""
        layout = self.layout
        initprop = context.scene.init_prop
        wm = context.window_manager

        row = layout.row(align=True)
        if wm.connection_status:
            if wm.record_status:
                row.operator(
                    StopRecordOperator.bl_idname,
                    text=StopRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("RecordStop"),
                )
            else:
                row.operator(
                    StartRecordOperator.bl_idname,
                    text=StartRecordOperator.bl_label,
                    icon_value=IconsLoader.get_icon("Record"),
                )

            col = layout.column(align=True)
            # both checkboxes read when recording starts
            # and are locked while recording
            col.enabled = not wm.record_status
            col.prop(initprop, "resample_recording")
            col.prop(initprop, "custom_recording")

            row = layout.row(align=True)
            row.enabled = initprop.custom_recording and not wm.record_status
            row.prop(context.scene, "frame_start", text="Start")
            row.prop(context.scene, "frame_end", text="End")

            layout.label(
                text=f"Current Action Name: {ActionRepository.get_action_name()}"
            )
            row = layout.row(align=True)
            row.operator(
                NewActionOperator.bl_idname,
                text=NewActionOperator.bl_label,
            )
        else:
            row.label(text="Start the connection first")


class InfoPanel(Panel):
    """Links to OptiTrack's website and the plugin's documentation."""

    bl_idname = "VIEW3D_PT_info"
    bl_label = "Info"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_parent_id = "VIEW3D_PT_plugin_motive"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        """Draws links."""
        layout = self.layout

        row = layout.row(align=True)
        row.label(
            text="OptiTrack Documentation", icon_value=IconsLoader.get_icon("Info")
        )
        row = layout.row(align=True)
        row.operator("wm.url_open", text="Website").url = "https://optitrack.com"
        row.operator("wm.url_open", text="Documentation").url = (
            "https://docs.optitrack.com/plugins/optitrack-blender-plugin/"
            "optitrack-blender-plugin"
        )


# Object Properties
# TODO: make a general OptiTrack/Motive panel and reorganize existing items into it
# without the Motive prefix as new panel items are introduced

class AssignAssetsPanel(Panel):
    """Object Properties panel with the selected object's Motive dropdown."""

    bl_idname = "OBJECT_PT_assign_objects"
    bl_label = "Motive: Assign Assets"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_options = {"HEADER_LAYOUT_EXPAND"}

    def draw(self, context):
        """Draws the Rigid Body dropdown for meshes, empties, and cameras.
        Draws the Skeleton dropdown for armatures."""
        layout = self.layout

        row = layout.row(align=True)
        row.label(text="Assign Motive to Blender Asset:", icon="ARROW_LEFTRIGHT")

        layout.use_property_split = True

        if natnet.client:
            # uses the object the Properties editor shows
            obj = context.object
            if obj is not None:
                objprop = obj.obj_prop
                row = layout.row(align=True)
                obj_name = obj.name

                if obj.type in ["MESH", "EMPTY", "CAMERA"]:
                    row.prop(objprop, "rigid_bodies", text=obj_name)

                if obj.type == "ARMATURE":
                    row.prop(objprop, "skeletons", text=obj_name)

            else:
                row = layout.row(align=True)
                row.label(text="Select an object.")

        else:
            row = layout.row(align=True)
            row.label(text="Start the connection.")


class AssetsInUsePanel(Panel):
    """Lists every object that follows a Motive asset."""

    bl_idname = "OBJECT_PT_allocated_objects"
    bl_label = "Motive: Assets in Use"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_parent_id = "OBJECT_PT_assign_objects"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        """Only shown when objects are assigned to Motive assets."""
        return bool(RigidBodyRepository.objects) or bool(
            SkeletonRepository.get_render_skeletons()
        )

    def draw(self, context):
        """Draws one row per object containing its name, the asset's ID,
        and it's Motive name."""
        layout = self.layout
        # each rigid body can animate multiple objects
        rb_desc = natnet.assets.get("rb_desc", {})
        for m_ID, objs in RigidBodyRepository.objects.items():
            # assignments outlive an asset that was removed in Motive
            m_obj_name = rb_desc.get(m_ID, {}).get("name", "(not in Motive)")
            for obj in objs:
                b_obj_name = obj.name
                row = layout.row(align=True)
                row.alert = True
                row.label(
                    text=b_obj_name + " : " + str(m_ID) + " : " + str(m_obj_name),
                    icon="OUTLINER_DATA_MESH",
                )

        for obj, skeleton in SkeletonRepository.render_object_to_skeleton.items():
            if skeleton is None:
                continue
            # skip armatures deleted since they were assigned
            try:
                b_obj_name = obj.name
            except ReferenceError:
                continue
            skeleton = SkeletonRepository.skeletons.get(skeleton.skeleton_id, skeleton)
            row = layout.row(align=True)
            row.alert = True
            row.label(
                text=b_obj_name
                + " : "
                + str(skeleton.skeleton_id)
                + " : "
                + skeleton.skeleton_name,
                icon="OUTLINER_OB_ARMATURE",
            )
