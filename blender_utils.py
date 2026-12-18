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
    """Redraws the 3D Viewports' sidebars, where the Motive panels are."""
    # CLAUDE SESS 2026-12-17: redraws only the sidebar, not the whole
    # viewport, because the live timecode redraws it on every frame
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "UI":
                        region.tag_redraw()


# CLAUDE SESS 2026-12-17: new, so Recorded Timecode can redraw when playback starts
# and during playback (PB-6)
def redraw_object_properties():
    """Redraws the Properties editors that show the Object tab."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "PROPERTIES" and area.spaces.active.context == "OBJECT":
                area.tag_redraw()


def show_message(text):
    """Shows a short popup message for code that runs outside an operator."""
    window = bpy.context.window_manager.windows[0]

    def draw(menu, context):
        """Draws the message in the popup."""
        menu.layout.label(text=text)

    with bpy.context.temp_override(window=window, screen=window.screen):
        bpy.context.window_manager.popup_menu(draw, title="Motive", icon="INFO")
