from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import PropertyGroup
from .plugin_operators import ConnectOperator
from .repository.skeleton import SkeletonRepository


# latest dropdown items for each kind of asset ("rb_desc", "ske_desc").
_enum_items = {}


# each dropdown item gets a fixed number.
# an object assigned to a deleted asset shows a blank dropdown
# until the asset comes back.
def get_asset_enum_items(desc_key):
    """Dropdown items for one kind of Motive asset, "rb_desc" or "ske_desc"."""
    enum_items = [("None", "None", "None", 0)]

    existing_connection = ConnectOperator.connection_setup
    if existing_connection.assets_motive:
        asset_dict = existing_connection.assets_motive[desc_key]
        for id, name in asset_dict.items():
            word = str(id) + ": " + name["name"]
            # (identifier, name, description, number)
            enum_items.append((str(id), word, word, id + 1))

    # keeps the list referenced until the next call
    _enum_items[desc_key] = enum_items
    return enum_items


def get_rb_id_names(self, context):
    return get_asset_enum_items("rb_desc")


def update_rb_list(self, context):
    obj = self.id_data
    existing_conn = ConnectOperator.connection_setup

    # move the object from the rigid body it followed to the new one
    existing_conn.unassign_rigid_body(obj)
    if self.rigid_bodies != "None":
        existing_conn.assign_rigid_body(obj, int(self.rigid_bodies))


def get_skeleton_id_names(self, context):
    return get_asset_enum_items("ske_desc")


def update_skeleton_list(self, context):
    SkeletonRepository.update_render_object(
        skeleton_id=self.skeletons, object=self.id_data
    )


class CustomObjectProperties(PropertyGroup):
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


class CustomSceneProperties(PropertyGroup):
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
