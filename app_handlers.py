import bpy
from bpy.app.handlers import persistent

from .plugin_operators import (
    ConnectOperator,
    redraw_sidebar,
    reset_plugin_properties,
)
from .repository.action import ActionRepository
from .repository.skeleton import SkeletonRepository


@persistent
def object_handler(scene):
    """Handles changes to the Blender scene."""
    if bpy.context.window_manager.connection_status:
        conn = ConnectOperator.connection_setup
        # remove deleted objects from the assets they followed
        conn.remove_deleted_objects()

        # links every object the first time it's seen
        for obj in bpy.data.objects:
            if obj.session_uid not in conn.seen_objects:
                conn.link_from_dropdowns(obj)


@persistent
def frame_handler(scene):
    """Holds live view for recorded objects when the user moves the timeline
    so the stream and the recording don't fight"""
    if bpy.context.window_manager.connection_status:
        ConnectOperator.connection_setup.hold_recorded_objects()


@persistent
def undo_handler(scene, *args):
    """Rebuilds the links from the dropdowns
    so assigned objects keep following Motive."""
    if not bpy.context.window_manager.connection_status:
        return
    ConnectOperator.connection_setup.sync_links()
    # a recording keys into F-curves of the replaced objects, so cache them again
    if bpy.context.window_manager.record_status:
        ActionRepository.cache_fcurves(SkeletonRepository.get_render_skeletons())


@persistent
def playback_handler(*args):
    """Update the Motive panels when playback starts or stops"""
    redraw_sidebar()


@persistent
def load_handler(dummy):  # every time a new file is loaded or created in Blender
    existing_connection = ConnectOperator.connection_setup
    if existing_connection.streaming_client is not None:
        existing_connection.streaming_client.shutdown()
        existing_connection.reset_to_initial()

        reset_plugin_properties()
