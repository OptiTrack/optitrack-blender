# Implements the plugin's buttons (operators).

import traceback
import bpy
from bpy.types import Operator
from .blender_utils import stop_playback
from .connection import natnet
from .property_definitions import link_new_objects, reset_plugin_properties
from .receiver import receiver
from .recorder import recorder
from .repository.action import ActionRepository
from .repository.marker import UNLABELED, MarkerRepository
from .repository.rigid_body import RigidBodyRepository
from .repository.skeleton import SkeletonRepository


def finish_recording(context):
    """Keys frames that arrived before recording stopped then ends the recording."""
    receiver.apply_queued_frames()
    context.window_manager.record_status = False
    recorder.stop()


def stop_connection(context, key_queued_frames=True):
    """Stops recording and the NatNet connection and resets the plugin.
    key_queued_frames=False skips keying the frames still queued."""
    if key_queued_frames and context.window_manager.record_status:
        finish_recording(context)
    natnet.disconnect()
    receiver.reset()
    recorder.reset()
    RigidBodyRepository.clear()
    SkeletonRepository.clear()
    MarkerRepository.clear()
    reset_plugin_properties()


class ConnectedOperator:
    """Mixin for operators that only run while connected to Motive."""

    @classmethod
    def poll(cls, context):
        """Only while connected to Motive."""
        return context.window_manager.connection_status


# Connection panel


class StartConnectionOperator(Operator):
    """Start Connection button establishes a NatNet connection."""

    bl_idname = "wm.connect_button"
    bl_description = "Establish the connection"
    bl_label = "Start Connection"

    @classmethod
    def poll(cls, context):
        """Only while disconnected."""
        return not context.window_manager.connection_status

    def execute(self, context):
        """Connects to Motive with the Settings panel's IPs, requests Motive's assets,
        and links objects whose dropdowns already show an asset. Reports an error and
        stays disconnected if connecting fails."""
        ActionRepository.set_take_idx()
        SkeletonRepository.clear()

        settings = context.scene.init_prop
        try:
            error = natnet.connect(settings.client_address, settings.server_address)
            if error is not None:
                self.report({"ERROR"}, error)
                return {"CANCELLED"}
            context.window_manager.connection_status = True
            natnet.stream_markers(settings.stream_markers)
            natnet.request_data_descriptions()
            # links objects whose dropdowns already show a Motive asset
            link_new_objects()
        except Exception as e:
            natnet.disconnect()
            context.window_manager.connection_status = False
            # reports the error and prints the traceback to the system console
            traceback.print_exc()
            self.report({"ERROR"}, f"Couldn't connect to Motive: {e}")
            return {"CANCELLED"}

        return {"FINISHED"}


class StopConnectionOperator(Operator):
    """Stop Connection button disconnects from Motive and resets the plugin."""

    bl_idname = "object.reset_operator"
    bl_description = "Reset the connection"
    bl_label = "Stop Connection"

    def execute(self, context):
        stop_connection(context)
        return {"FINISHED"}


class RefreshAssetsOperator(ConnectedOperator, Operator):
    """Refresh Assets button pulls the latest asset descriptions
    to refresh the asset list."""

    bl_idname = "wm.refresh_button"
    bl_description = "Refresh the asset list"
    bl_label = "Refresh Assets"

    def execute(self, context):
        """Requests Motive's asset descriptions.
        The reply updates the asset list and the dropdowns."""
        natnet.request_data_descriptions()
        return {"FINISHED"}


class ShowMarkersOperator(ConnectedOperator, Operator):
    """Marker toggle shows or hides one asset's markers, or the unlabeled markers."""

    bl_idname = "wm.show_markers"
    bl_label = "Show Markers"
    bl_options = {"REGISTER", "UNDO"}

    asset_name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        """Only while connected to Motive and streaming markers."""
        if not context.scene.init_prop.stream_markers:
            cls.poll_message_set("Stream Markers is off in Settings > Advanced")
            return False
        return super().poll(context)

    @classmethod
    def description(cls, context, properties):
        """The tooltip, naming the markers the button toggles."""
        if properties.asset_name == UNLABELED:
            return (
                "Show or hide markers that don't belong to an asset. Unlabeled Markers "
                "must be on in Motive's streaming settings"
            )
        return f"Show or hide the markers of {properties.asset_name}"

    def execute(self, context):
        """Toggles the markers."""
        MarkerRepository.toggle(context.scene, self.asset_name)
        return {"FINISHED"}


class AddMotiveArmatureOperator(ConnectedOperator, Operator):
    """Add Motive Armature button builds an armature for each Motive skeleton
    and assigns it to that skeleton."""

    bl_idname = "wm.add_armature"
    bl_description = "Add an armature for each Motive skeleton"
    bl_label = "Add Motive Armature"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        """Creates an armature for each skeleton in Motive's current asset list."""
        SkeletonRepository.create_armatures(natnet.assets.get("ske_desc", {}))
        return {"FINISHED"}


class StartReceiverOperator(ConnectedOperator, Operator):
    """Start Receiver button starts applying Motive's live data."""

    bl_idname = "wm.start_button"
    bl_description = "Start receiving the data for every frame"
    bl_label = "Start Receiver"

    def execute(self, context):
        """Stops timeline playback, starts receiving frames,
        and sets up the skeletons' conversion matrices."""
        # Start Receiver takes over from timeline playback
        stop_playback()
        receiver.start(context)
        SkeletonRepository.set_transform_matrix()
        return {"FINISHED"}


class PauseReceiverOperator(ConnectedOperator, Operator):
    """Pause button stops applying new frames but keeps the connection."""

    bl_idname = "wm.pause_button"
    bl_description = "Stop the data coming in but don't reset the connection"
    bl_label = "Pause"

    def execute(self, context):
        """Ignores new frames until Start Receiver."""
        receiver.pause(context)
        return {"FINISHED"}


# Recorder panel

RESAMPLE_FAILED_MESSAGE = (
    "Couldn't get Motive's frame rate. Recording without resampling."
)


class StartRecordOperator(Operator):
    """Start Record button keys the frames received from now on."""

    bl_idname = "wm.start_record"
    bl_description = (
        "Start recording. With Record Frame Range on, only frames inside "
        "the scene's frame range are keyed"
    )
    bl_label = "Start Record"

    @classmethod
    def poll(cls, context):
        """Only while connected and not recording."""
        wm = context.window_manager
        return wm.connection_status and not wm.record_status

    def execute(self, context):
        """Stops playback, takes recorded objects back to live, clears the F-curve
        cache, and starts recording with the Recorder panel's settings.
        Asks Motive for its frame rate when resampling."""
        if stop_playback():
            self.report({"INFO"}, "Stopped playback to record.")
        # recorded objects follow live data again during this recording
        receiver.hold_recorded = False
        # clear F-curve cache to prepare for new ones
        ActionRepository.clear_fcurve_cache()

        settings = context.scene.init_prop
        motive_fps = None
        if settings.resample_recording:
            motive_fps = natnet.request_frame_rate()
            if not motive_fps:
                self.report({"WARNING"}, RESAMPLE_FAILED_MESSAGE)
        recorder.start(context.scene, settings.custom_recording, motive_fps)
        context.window_manager.record_status = True
        return {"FINISHED"}


class StopRecordOperator(Operator):
    """Stop button keys the frames still queued and ends the recording."""

    bl_idname = "wm.stop_record"
    bl_description = "Stop recording"
    bl_label = "Stop"

    @classmethod
    def poll(cls, context):
        """Only while recording."""
        return context.window_manager.record_status

    def execute(self, context):
        """Keys the queued frames and ends the recording."""
        finish_recording(context)
        return {"FINISHED"}


class NewActionOperator(Operator):
    """Create New Action button prompts the next recording to go into a new take."""

    bl_idname = "wm.new_action"
    bl_description = "Creates a new Action to record data onto"
    bl_label = "Create New Action"

    @classmethod
    def poll(cls, context):
        """Does not run while recording."""
        return not context.window_manager.record_status

    def execute(self, context):
        """Moves to the next take number.
        Warns instead if the current take hasn't been recorded yet."""
        is_updated = ActionRepository.set_take_idx()
        if is_updated is False:

            def draw(self, context):
                """Draws the warning in the popup."""
                name = ActionRepository.get_action_name()
                self.layout.label(
                    text=f"You haven't recorded '{name}'. "
                    "Consider recording it before creating a new action.",
                )

            bpy.context.window_manager.popup_menu(draw, title="Warning", icon="ERROR")
        return {"FINISHED"}
