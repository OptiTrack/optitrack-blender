# Edit -> Preferences -> Add-ons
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

# Import libraries
if "bpy" not in locals():
    import bpy  # Blender Python Module


# Register and unregister classes
def register():
    from . import (
        Modified_NatNetClient,
        app_handlers,
        icon_viewer,
        plugin_operators,
        plugin_panels,
        plugin_skeletons,
        property_definitions,
        repository,
    )

    if "bpy" not in locals():
        pass
    else:
        import importlib

        importlib.reload(plugin_panels)
        importlib.reload(plugin_operators)
        importlib.reload(plugin_skeletons)
        importlib.reload(Modified_NatNetClient)
        importlib.reload(property_definitions)
        importlib.reload(app_handlers)
        importlib.reload(icon_viewer)

    global classes
    classes = [
        plugin_panels.PluginMotive,
        property_definitions.CustomSceneProperties,
        property_definitions.CustomObjectProperties,
        plugin_panels.InitialSettings,
        plugin_panels.AssignObjects,
        plugin_panels.AllocatedObjects,
        plugin_panels.AllocatedArmatureBones,
        plugin_panels.Connection,
        plugin_panels.Recorder,
        plugin_operators.ResetOperator,
        plugin_operators.ConnectOperator,
        plugin_operators.RefreshAssetsOperator,
        plugin_operators.StartOperator,
        plugin_operators.PauseOperator,
        plugin_operators.StartRecordOperator,
        plugin_operators.StopRecordOperator,
        plugin_operators.StartEndFrameOperator,
        plugin_operators.StartFrameRecordOperator,
        plugin_operators.StopFrameRecordOperator,
        plugin_operators.newActionOperator,
        plugin_skeletons.MotiveArmatureOperator,
        plugin_panels.Info,
    ]

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.WindowManager.connection_status = bpy.props.BoolProperty(
        name="Connection Status", default=False
    )
    bpy.types.WindowManager.start_status = bpy.props.BoolProperty(
        name="Start Status", default=False
    )
    # Record Frame Range
    bpy.types.WindowManager.record1_status = bpy.props.BoolProperty(
        name="Record Status", default=False
    )
    # Record
    bpy.types.WindowManager.record2_status = bpy.props.BoolProperty(
        name="Record Status", default=False
    )

    icon_viewer.IconsLoader.registering_icons()
    bpy.types.Scene.init_prop = bpy.props.PointerProperty(
        type=property_definitions.CustomSceneProperties
    )
    bpy.types.Object.obj_prop = bpy.props.PointerProperty(
        type=property_definitions.CustomObjectProperties
    )
    bpy.app.handlers.depsgraph_update_post.append(app_handlers.object_handler)
    bpy.app.handlers.load_post.append(app_handlers.load_handler)
    bpy.app.handlers.frame_change_post.append(app_handlers.frame_handler)
    bpy.app.handlers.animation_playback_pre.append(app_handlers.playback_handler)
    bpy.app.handlers.animation_playback_post.append(app_handlers.playback_handler)
    bpy.app.handlers.undo_post.append(app_handlers.undo_handler)
    bpy.app.handlers.redo_post.append(app_handlers.undo_handler)

    repository.register()


def unregister():
    from . import app_handlers, icon_viewer, plugin_operators, repository

    # stop NatNet threads, unregister the tick timer,
    # and reset the plugin's properties when the plugin is disabled.
    conn = plugin_operators.ConnectOperator.connection_setup
    conn.stop_button_clicked(bpy.context)
    conn.reset_to_initial()
    plugin_operators.reset_plugin_properties()
    if conn.tick_timer is not None and bpy.app.timers.is_registered(
        conn.tick_timer
    ):
        bpy.app.timers.unregister(conn.tick_timer)
    conn.tick_timer = None

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    del bpy.types.WindowManager.connection_status
    del bpy.types.WindowManager.start_status
    del bpy.types.WindowManager.record1_status
    del bpy.types.WindowManager.record2_status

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

    repository.unregister()


if __name__ == "__main__":
    register()
