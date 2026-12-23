# Small Blender helpers shared across the plugin.

import bpy


def object_exists(obj):
    """False once a Blender object has been deleted."""
    try:
        obj.name
    except ReferenceError:
        return False
    return True


def timeline_playing():
    """True when the timeline is playing in any window."""
    return any(
        window.screen.is_animation_playing
        for window in bpy.context.window_manager.windows
    )


def stop_playback():
    """Stops timeline playback, leaving the playhead where it is.
    Returns True if playback was running."""
    for window in bpy.context.window_manager.windows:
        if window.screen.is_animation_playing:
            with bpy.context.temp_override(window=window, screen=window.screen):
                bpy.ops.screen.animation_cancel(restore_frame=False)
            return True
    return False


def redraw_sidebar():
    """Redraws the 3D Viewports, including the Motive sidebar panels."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def redraw_viewports():
    """Redraws the scene in the 3D Viewports, without their sidebars."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "WINDOW":
                        region.tag_redraw()


def show_message(text):
    """Shows a short popup message for code that runs outside an operator."""
    window = bpy.context.window_manager.windows[0]

    def draw(menu, context):
        """Draws the message in the popup."""
        menu.layout.label(text=text)

    with bpy.context.temp_override(window=window, screen=window.screen):
        bpy.context.window_manager.popup_menu(draw, title="Motive", icon="INFO")
