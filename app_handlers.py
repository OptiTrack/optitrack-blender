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
    if bpy.context.window_manager.connection_status:
        # remove deleted objects from the rigid bodies they followed
        ConnectOperator.connection_setup.remove_deleted_objects()

        # Bind each armature object the first time it's seen
        # to the skeleton in its dropdown
        for obj in bpy.data.objects:
            if (
                obj.type == "ARMATURE"
                and obj not in SkeletonRepository.render_object_to_skeleton
            ):
                SkeletonRepository.update_render_object(obj.obj_prop.skeletons, obj)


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
    conn = ConnectOperator.connection_setup
    SkeletonRepository.render_object_to_skeleton = {}
    # binds armatures to their skeletons
    object_handler(scene)
    rb_objects = {}
    # rebuilds in-memory rigid body objects from the existing scene objects
    for obj in bpy.data.objects:
        m_id = obj.obj_prop.rigid_bodies
        if m_id.isdigit():
            m_id = int(m_id)
            rb_objects[m_id] = rb_objects.get(m_id, frozenset()) | {obj}
    conn.rigid_body_objects = rb_objects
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
