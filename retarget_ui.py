# SPDX-License-Identifier: GPL-2.0-only
"""UI panels and bone-mapping list for offline OptiTrack Motive motion retargeting."""

import bpy
from bpy.types import Panel, UIList

from .icon_viewer import IconsLoader
from .retarget_properties import get_source_armature, get_target_armature


class MOTIVE_UL_BoneList(UIList):
    """Displays source-to-target bone mapping pairs for offline retargeting."""

    bl_idname = "MOTIVE_UL_BoneList"

    def draw_item(
        self, context, layout, data, item, icon, active_data, active_propname, index
    ):
        armature_source = get_source_armature()
        armature_target = get_target_armature()

        split = layout.split(factor=0.45, align=True)

        if item.is_custom and armature_source and armature_source.type == "ARMATURE":
            split.prop_search(item, "bone_name_source", armature_source.pose, "bones", text="")
        else:
            split.label(text=item.bone_name_source, icon="BONE_DATA")

        if armature_target and armature_target.type == "ARMATURE":
            split.prop_search(item, "bone_name_target", armature_target.pose, "bones", text="")
        else:
            split.prop(item, "bone_name_target", text="")


class VIEW3D_PT_motive_retarget(Panel):
    """3D Viewport N-Panel for offline FBX/BVH motion retargeting onto character rigs."""

    bl_idname = "VIEW3D_PT_motive_retarget"
    bl_label = "Retargeting"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Motive"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = False
        scene = context.scene

        arm_box = layout.box()
        arm_box.label(text="Armature Selection:")
        arm_box.prop(scene, "motive_retargeting_armature_source", icon="ARMATURE_DATA")
        arm_box.prop(scene, "motive_retargeting_armature_target", icon="ARMATURE_DATA")

        has_animated_obj = any(
            obj.animation_data and obj.animation_data.action
            for obj in bpy.data.objects
        )
        if not has_animated_obj:
            layout.label(text="No animated armature found!", icon="INFO")
            return

        if not scene.motive_retargeting_armature_source or not scene.motive_retargeting_armature_target:
            self._draw_custom_schemes(layout)
            return

        if not scene.motive_retargeting_bone_list:
            row = layout.row(align=True)
            row.scale_y = 1.2
            row.operator("motive.build_bone_list", text="Build Bone List", icon="AUTO")
            self._draw_custom_schemes(layout)
            return

        hdr_row = layout.row(align=True)
        rebuild_row = hdr_row.row(align=True)
        rebuild_row.scale_y = 1.2
        rebuild_row.operator("motive.build_bone_list", text="Rebuild Bone List", icon="FILE_REFRESH")

        clear_row = hdr_row.row(align=True)
        clear_row.scale_y = 1.2
        clear_row.alignment = "RIGHT"
        clear_row.operator("motive.clear_bone_list", text="", icon="X")

        list_row = layout.row(align=True)
        list_row.template_list(
            "MOTIVE_UL_BoneList",
            "Bone List",
            scene,
            "motive_retargeting_bone_list",
            scene,
            "motive_retargeting_bone_list_index",
            rows=6,
            maxrows=12,
        )

        edit_row = layout.row(align=True)
        edit_row.operator("motive.add_bone_list_item", text="Add Custom Entry", icon="ADD")
        edit_row.operator("motive.remove_bone_list_item", text="Remove Selected", icon="REMOVE")

        opts_box = layout.box()
        opts_box.prop(scene, "motive_retargeting_auto_scaling")
        opts_box.prop(scene, "motive_retargeting_keep_target_position")

        facing_row = opts_box.row(align=True)
        facing_row.enabled = scene.motive_retargeting_keep_target_position
        facing_row.prop(scene, "motive_retargeting_align_facing")

        pose_row = opts_box.row(align=True)
        pose_row.label(text="Use Pose:")
        pose_row.prop(scene, "motive_retargeting_use_pose", expand=True)

        action_row = layout.row(align=True)
        action_row.scale_y = 1.4
        action_row.operator(
            "motive.retarget_animation",
            text="Retarget Animation",
            icon_value=IconsLoader.get_icon("Motive") if hasattr(IconsLoader, "get_icon") else 0,
        )

        self._draw_custom_schemes(layout)

    @staticmethod
    def _draw_custom_schemes(layout):
        scheme_box = layout.box()
        scheme_box.label(text="Custom Naming Schemes:")

        btn_row = scheme_box.row(align=True)
        btn_row.scale_y = 0.95
        btn_row.operator("motive.save_custom_bones_retargeting", text="Save")
        btn_row.operator("motive.import_custom_schemes", text="Import")
        btn_row.operator("motive.export_custom_schemes", text="Export")

        reset_row = btn_row.row(align=True)
        reset_row.alignment = "RIGHT"
        reset_row.operator("motive.clear_custom_bones", text="", icon="X")
