# Blender event handlers that keep the plugin synced with the scene.
# - object_handler: handles changes to the scene
# - frame_handler: holds live view when the timeline is in use
# - undo_handler: relinks objects after undo and redo
# - playback_handler: redraws the Motive panels when playback starts or stops
# - timecode_handler: redraws the active object's Recorded Timecode on every played
#   frame when enabled
# - load_handler: stops the connection when a file is opened or created

import bpy
from bpy.app.handlers import persistent
from .blender_utils import redraw_object_properties, redraw_sidebar
from .connection import natnet
from .plugin_operators import stop_connection
from .property_definitions import link_new_objects, relink_all_objects
from .receiver import receiver
from .repository.action import ActionRepository, has_recorded_timecode
from .repository.rigid_body import RigidBodyRepository
from .repository.skeleton import SkeletonRepository


@persistent
def object_handler(scene):
    """Handles changes to the Blender scene.
    Forgets deleted objects and links new ones"""
    if bpy.context.window_manager.connection_status:
        # remove deleted objects from the assets they followed
        RigidBodyRepository.remove_deleted_objects()
        SkeletonRepository.remove_deleted_objects()
        # links new and duplicated objects
        link_new_objects()


@persistent
def frame_handler(scene):
    """Holds live view for recorded objects when the user moves the timeline."""
    if bpy.context.window_manager.connection_status:
        receiver.hold_recorded_objects()


@persistent
def undo_handler(scene, *args):
    """Relinks objects after undo and redo commands."""
    if not bpy.context.window_manager.connection_status:
        return
    relink_all_objects()
    # clear the cached F-curves belonging to the replaced objects
    if bpy.context.window_manager.record_status:
        ActionRepository.clear_fcurve_cache()


@persistent
def playback_handler(*args):
    """Update the Motive panels when playback starts or stops."""
    redraw_sidebar()
    redraw_object_properties()


@persistent
def timecode_handler(scene):
    """Redraws the active object's Recorded Timecode
    on every frame change when enabled."""
    if scene.init_prop.redraw_recorded_timecode and has_recorded_timecode(
        bpy.context.view_layer.objects.active
    ):
        redraw_object_properties()


@persistent
def load_handler(dummy):
    """Stops the connection when a new file is loaded or created."""
    if natnet.client is not None:
        stop_connection(
            bpy.context,
            # the old file's objects are gone, so queued frames aren't keyed
            key_queued_frames=False
            )
