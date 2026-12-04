# SPDX-License-Identifier: GPL-2.0-only
"""Small Blender viewport, selection, and EditBone alignment utilities."""

import bpy


def set_active(obj):
    """Unhides, selects, and sets the given object active in the current ViewLayer."""
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def tag_redraw_areas(area_types=None):
    """Tags matching Blender UI areas for redraw."""
    wm = getattr(bpy.data, "window_managers", None)
    if not wm:
        return
    for window_manager in wm:
        for window in window_manager.windows:
            for area in window.screen.areas:
                if area_types is None or area.type in area_types:
                    area.tag_redraw()


def align_edit_bone_to_matrix(edit_bone, head, rotation_mat3, length=0.1):
    """Positions and orients a Blender EditBone directly from a 3x3 rotation matrix."""
    safe_len = max(float(length), 1e-4)
    y_axis = rotation_mat3.col[1].normalized()
    z_axis = rotation_mat3.col[2].normalized()

    edit_bone.head = head.copy()
    edit_bone.tail = head + y_axis * safe_len
    edit_bone.align_roll(z_axis)
