# The plugin's registration with Blender.
# - bl_info lists the plugin in Edit > Preferences > Add-ons
# - register adds the properties, buttons, panels, icons and event handlers
# - unregister stops the connection and the frame timer and removes them

import bpy  # Blender Python Module

# Edit -> Preferences -> Add-ons
# TODO: reformat metadata into a blender_manifest.toml
# to allow publishing the plugin on Blender's extensions platform
bl_info = {
    "name": "Motive Blender Plugin",
    "author": "OptiTrack",
    "version": (1, 1, 1),
    "blender": (4, 4, 0),
    "location": "View3D > Toolbar > Motive",
    "description": "Stream Motive asset data into Blender",
    "warning": "",
    "category": "OptiTrack",
}


# Register and unregister classes
def register():
    """Registers the plugin's properties, buttons, panels, icons, and event handlers."""
    from . import (
        app_handlers,
        icon_viewer,
        plugin_operators,
        plugin_panels,
        property_definitions,
    )
    from .repository.marker import MarkerRepository

    global classes
    classes = [
        # properties
        property_definitions.CustomMarkerProperties,
        property_definitions.CustomSceneProperties,
        property_definitions.CustomObjectProperties,
        # buttons
        plugin_operators.StartConnectionOperator,
        plugin_operators.StopConnectionOperator,
        plugin_operators.RefreshAssetsOperator,
        plugin_operators.ShowMarkersOperator,
        plugin_operators.AddMotiveArmatureOperator,
        plugin_operators.StartReceiverOperator,
        plugin_operators.PauseReceiverOperator,
        plugin_operators.StartRecordOperator,
        plugin_operators.StopRecordOperator,
        plugin_operators.NewActionOperator,
        # panels, in the order they're shown
        plugin_panels.MotivePanel,
        plugin_panels.SettingsPanel,
        plugin_panels.AdvancedSettingsPanel,
        plugin_panels.AssignAssetsPanel,
        plugin_panels.AssetsInUsePanel,
        plugin_panels.ConnectionPanel,
        plugin_panels.RecorderPanel,
        plugin_panels.InfoPanel,
    ]

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.WindowManager.connection_status = bpy.props.BoolProperty(
        name="Connection Status", default=False
    )
    bpy.types.WindowManager.start_status = bpy.props.BoolProperty(
        name="Start Status", default=False
    )
    bpy.types.WindowManager.record_status = bpy.props.BoolProperty(
        name="Record Status", default=False
    )

    icon_viewer.IconsLoader.registering_icons()
    bpy.types.Scene.init_prop = bpy.props.PointerProperty(
        type=property_definitions.CustomSceneProperties
    )
    bpy.types.Object.obj_prop = bpy.props.PointerProperty(
        type=property_definitions.CustomObjectProperties
    )
    # draws the markers in every 3D Viewport
    global marker_draw_handler
    marker_draw_handler = bpy.types.SpaceView3D.draw_handler_add(
        MarkerRepository.draw, (), "WINDOW", "POST_VIEW"
    )
    bpy.app.handlers.depsgraph_update_post.append(app_handlers.object_handler)
    bpy.app.handlers.load_post.append(app_handlers.load_handler)
    bpy.app.handlers.frame_change_post.append(app_handlers.frame_handler)
    bpy.app.handlers.animation_playback_pre.append(app_handlers.playback_handler)
    bpy.app.handlers.animation_playback_post.append(app_handlers.playback_handler)
    bpy.app.handlers.undo_post.append(app_handlers.undo_handler)
    bpy.app.handlers.redo_post.append(app_handlers.undo_handler)


def unregister():
    """Stops the connection and the frame timer,
    then removes everything register added."""
    from . import app_handlers, icon_viewer, plugin_operators
    from .receiver import receiver

    # stop NatNet threads, unregister the tick timer,
    # and reset the plugin's properties when the plugin is disabled.
    plugin_operators.stop_connection(bpy.context)
    receiver.stop_tick()
    # stops drawing the markers
    bpy.types.SpaceView3D.draw_handler_remove(marker_draw_handler, "WINDOW")

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    del bpy.types.WindowManager.connection_status
    del bpy.types.WindowManager.start_status
    del bpy.types.WindowManager.record_status

    del bpy.types.Scene.init_prop
    del bpy.types.Object.obj_prop
    icon_viewer.IconsLoader.unregistering_icons()

    if app_handlers.object_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(app_handlers.object_handler)

    bpy.app.handlers.load_post.remove(app_handlers.load_handler)
    if app_handlers.frame_handler in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(app_handlers.frame_handler)
    for handlers in (
        bpy.app.handlers.animation_playback_pre,
        bpy.app.handlers.animation_playback_post,
    ):
        if app_handlers.playback_handler in handlers:
            handlers.remove(app_handlers.playback_handler)
    for handlers in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if app_handlers.undo_handler in handlers:
            handlers.remove(app_handlers.undo_handler)


if __name__ == "__main__":
    register()
