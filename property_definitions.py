# Establishes the plugin's properties and links objects to assets from them.
# - Saves persistent scene settings including Server/Client IPs, Record Frame Range,
#   and Resample to Scene Frame Rate.
# - Marker settings: which markers are shown, their colors, and Stream Markers
# - Object dropdowns: Rigid Body and Skeleton, listing Motive's assets
# - Links new and duplicated objects, and relinks all objects after undo
# - Resets the dropdowns and connection flags when the connection stops

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatVectorProperty,
    IntProperty,
    StringProperty,
)
from bpy.types import PropertyGroup
from .blender_utils import redraw_viewports
from .connection import natnet
from .repository.rigid_body import RigidBodyRepository
from .repository.skeleton import SkeletonRepository

# latest dropdown items for each kind of asset ("rb_desc", "ske_desc").
_enum_items = {}

# session_uids of the objects already linked from their dropdowns
_linked_object_uids = set()


def get_asset_enum_items(desc_key):
    """Dropdown items for one kind of Motive asset. Each item gets a fixed number.
    Objects assigned to deleted assets show a blank dropdown until the asset returns."""
    enum_items = [("None", "None", "None", 0)]

    if natnet.assets:
        asset_dict = natnet.assets[desc_key]
        for id, name in asset_dict.items():
            word = str(id) + ": " + name["name"]
            # (identifier, name, description, number)
            enum_items.append((str(id), word, word, id + 1))

    # keeps the list referenced until the next call
    _enum_items[desc_key] = enum_items
    return enum_items


def get_rb_id_names(self, context):
    """Items for the Rigid Body dropdown."""
    return get_asset_enum_items("rb_desc")


def update_rb_list(self, context):
    """Moves the object to the rigid body selected in its dropdown."""
    obj = self.id_data
    # move the object from the rigid body it followed to the new one
    RigidBodyRepository.unassign(obj)
    if self.rigid_bodies != "None":
        RigidBodyRepository.assign(obj, int(self.rigid_bodies))


def get_skeleton_id_names(self, context):
    """Items for the Skeleton dropdown."""
    return get_asset_enum_items("ske_desc")


def update_skeleton_list(self, context):
    """Assigns the armature to the skeleton picked in its dropdown."""
    SkeletonRepository.update_render_object(
        skeleton_id=self.skeletons, object=self.id_data
    )


# TODO: rename to something more associateable with the plugin than object.obj_prop
# to improve legibility.
class CustomObjectProperties(PropertyGroup):
    """Each object's Motive dropdowns (object.obj_prop)."""

    rigid_bodies: EnumProperty(
        name="Rigid Body",
        description="Assign objects in scene to rigid body IDs",
        items=get_rb_id_names,
        update=update_rb_list,
        options={"SKIP_SAVE"},
    )

    skeletons: EnumProperty(
        name="Skeleton",
        description="Assign objects in scene to skeleton IDs",
        items=get_skeleton_id_names,
        update=update_skeleton_list,
        options={"SKIP_SAVE"},
    )


def update_markers(self, context):
    """Redraws the markers when their color or the unlabeled marker count changes."""
    redraw_viewports()


def update_stream_markers(self, context):
    """Turns asset marker streaming on or off in Motive.
    Turning it off also turns off every marker toggle in the plugin."""
    if context.window_manager.connection_status:
        natnet.stream_markers(self.stream_markers)
    if not self.stream_markers:
        for asset in self.marker_assets:
            asset.show = False
        redraw_viewports()


class CustomMarkerProperties(PropertyGroup):
    """An asset's marker settings (scene.init_prop.marker_assets).
    Its name is the asset's name, or UNLABELED for the unlabeled markers."""

    show: BoolProperty(name="Show Markers", default=False)

    color: FloatVectorProperty(
        name="Marker Color",
        description="The color these markers are shown in",
        subtype="COLOR",
        min=0,
        max=1,
        update=update_markers,
    )


# TODO: change these to Add-on preferences so they carry across all projects
# in user settings. Rename to something more associateable with the plugin
# than scene.init_prop to improve legibility.
class CustomSceneProperties(PropertyGroup):
    """The scene's Motive settings (scene.init_prop)."""

    server_address: StringProperty(
        name="Server IP", description="IP of NatNet", default="127.0.0.1"
    )

    client_address: StringProperty(
        name="Client IP", description="IP of Blender", default="127.0.0.1"
    )

    custom_recording: BoolProperty(
        name="Record Frame Range",
        description="Only key frames inside the scene's start and end frames",
        default=False,
    )

    # record on the scene's clock. off by default.
    resample_recording: BoolProperty(
        name="Resample to Scene Frame Rate",
        description=(
            "When disabled, every Motive frame becomes its own frame. "
            "When enabled, recording generates keys at the scene's frame rate "
            "so recordings play back at real speed."
        ),
        default=False,
    )

    # CLAUDE SESS 2026-12-22: which markers the user wants to see
    unlabeled_marker_count: IntProperty(
        name="Unlabeled Marker Count",
        description="The most unlabeled markers to show at once",
        default=10,
        min=1,
        max=1000,
        update=update_markers,
    )

    marker_assets: CollectionProperty(type=CustomMarkerProperties)

    # CLAUDE SESS 2026-12-22: Settings > Advanced. on by default, so markers can be
    # shown right away even when Motive is paused and sends no new frames
    stream_markers: BoolProperty(
        name="Stream Markers",
        description=(
            "Receive asset markers from Motive. Disable to reduce the data markers "
            "use in each frame, which helps in scenes with a lot of assets"
        ),
        default=True,
        update=update_stream_markers,
    )


def link_new_objects():
    """Links objects not linked yet to the Motive asset selected in their dropdowns."""
    for obj in bpy.data.objects:
        if obj.session_uid not in _linked_object_uids:
            _linked_object_uids.add(obj.session_uid)
            m_id = obj.obj_prop.rigid_bodies
            if m_id.isdigit():
                RigidBodyRepository.assign(obj, int(m_id))
            if obj.type == "ARMATURE":
                SkeletonRepository.update_render_object(obj.obj_prop.skeletons, obj)


def relink_all_objects():
    """Links every object to the Motive asset selected in their dropdowns."""
    rigid_body_objects = {}
    SkeletonRepository.render_object_to_skeleton = {}
    for obj in bpy.data.objects:
        m_id = obj.obj_prop.rigid_bodies
        if m_id.isdigit():
            m_id = int(m_id)
            objs = rigid_body_objects.get(m_id, frozenset())
            rigid_body_objects[m_id] = objs | {obj}
        if obj.type == "ARMATURE":
            SkeletonRepository.update_render_object(obj.obj_prop.skeletons, obj)
    # replaced in one step, because the NatNet thread reads it
    RigidBodyRepository.objects = rigid_body_objects


def reset_plugin_properties():
    """Resets the plugin's own properties when the connection stops.
    Keeps the user's settings in the Motive sidebar."""
    wm = bpy.context.window_manager
    wm.connection_status = False
    wm.start_status = False
    # true while recording
    wm.record_status = False
    # clears the dropdowns without running their update functions
    for obj in bpy.data.objects:
        obj.obj_prop.property_unset("rigid_bodies")
        obj.obj_prop.property_unset("skeletons")
    _linked_object_uids.clear()
