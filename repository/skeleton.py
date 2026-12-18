# SkeletonRepository animates armatures from Motive skeletons.
# - Converts and stores Motive's skeleton descriptions as SkeletonData and BoneData
# - Tracks which armatures follow each skeleton
# - Builds armatures for Add Motive Armature
# - Poses armatures and keys them while recording

from dataclasses import dataclass
from typing import Any, Optional
import bpy
from bpy.types import EditBone, Object
from mathutils import Matrix, Quaternion, Vector
from ..blender_utils import object_exists
# CLAUDE SESS 2026-12-17: for the timecode parameters (PB-6)
from ..timecode import Timecode
from .action import ActionRepository, has_recording


@dataclass
class FrameData:
    """Represents one bone's position and rotation in a frame.
    Defined in Motive's axes."""

    location: Vector = Vector()
    quaternion_rotation: Quaternion = Quaternion()


@dataclass
class BoneData:
    """Represents one bone of a Motive skeleton."""

    bone_id: int
    bone_name: str
    # this bone's T-pose offset from its parent
    t_pose_head: Vector
    parent: Optional["BoneData"] = None
    child: Optional["BoneData"] = None
    # converts Motive's rotations for this bone into the Blender bone's local axes.
    # built from the bone's orientation in the armature.
    transform_matrix: Optional[Matrix] = None

    def __post_init__(self):
        """Finishes setting up a bone once its fields are set."""
        if self.parent is None:
            # this is the root bone, it sits at the origin
            self.t_pose_head = Vector()
        elif self.parent.child is None:
            # the first child listed for a parent becomes that parent's child
            self.parent.child = self

    def get_global_pos(self) -> Vector:
        """The bone's T-pose position found by adding up its parents' offsets.
        Defined in Motive's axes."""
        global_pos = self.t_pose_head
        if self.parent is not None:
            global_pos = global_pos + self.parent.get_global_pos()
        return global_pos

    def get_blender_global_pos(self) -> Vector:
        """The bone's T-pose position in Blender's axes."""
        return self.to_blender_pos(self.get_global_pos())

    def to_blender_pos(self, pos: Vector) -> Vector:
        """Converts a position from Motive's Y-up axes to Blender's Z-up axes."""
        return Vector((pos.x, -pos.z, pos.y))

    def to_blender_rot(self, rot: Quaternion) -> Quaternion:
        """Converts a Motive bone rotation to the Blender bone's axes."""
        convert3 = self.transform_matrix
        return (convert3 @ rot.to_matrix() @ convert3.inverted()).to_quaternion()

    def set_transform_matrix(self, edit_bone: EditBone):
        """Builds the matrix that converts Motive's rotations
        for this bone into its Blender bone's local axes."""
        self.transform_matrix = (
            Matrix(
                (
                    (1, 0, 0),
                    (0, 0, 1),
                    (0, -1, 0),
                )
            )
            @ edit_bone.matrix.to_3x3()
        )
        self.transform_matrix.transpose()


@dataclass
class SkeletonData:
    """Represents a complete Motive skeleton."""

    skeleton_id: int
    skeleton_name: str
    bones: dict[int, BoneData]

    @classmethod
    def create_skeleton(
        cls, skeleton_id: int, skeleton_name: str, bones: dict[int, BoneData]
    ) -> "SkeletonData":
        """Builds a SkeletonData object."""
        new_skelenton_data = cls(
            skeleton_id=skeleton_id,
            skeleton_name=skeleton_name,
            bones=bones,
        )
        return new_skelenton_data

    def layout(self) -> tuple:
        """Returns the skeleton's name and each bone's ID,
        name, parent, and T-pose position."""
        return (
            self.skeleton_name,
            tuple(
                (
                    bone_id,
                    bone.bone_name,
                    bone.parent.bone_id if bone.parent is not None else None,
                    tuple(bone.t_pose_head),
                )
                for bone_id, bone in sorted(self.bones.items())
            ),
        )

    def get_bone_by_id(self, bone_id: int) -> BoneData:
        """Returns the bone with this ID."""
        return self.bones[bone_id]

    # TODO: split this into 2 separate build skeleton and assign skeleton
    # functions to make live retargeting easier
    def create_armature(
        self,
        is_create_armature: bool = True,
    ) -> bool:
        """Builds a matching armature and assigns it to this skeleton.
        With is_create_armature=False, it only sets up the bones' conversion matrices,
        then deletes the armature. Returns True."""
        try:
            armature = bpy.data.armatures.new(self.skeleton_name)
            armature_object = bpy.data.objects.new(self.skeleton_name, armature)
            bpy.context.collection.objects.link(armature_object)
            bpy.context.view_layer.objects.active = armature_object

            # assigns the new armature to its associated Motive skeleton
            if is_create_armature:
                armature_object.obj_prop.skeletons = str(self.skeleton_id)

            def get_bone_direction(head: Vector) -> Vector:
                """Direction for an end bone from where it is relative to the hip.
                Forward along -Y for feet, sideways for hands, up for the head."""
                heap_head = self.bones[0].child.get_blender_global_pos()
                offset = head - heap_head

                if offset.z < -0.2:
                    # Foot
                    direction = Vector((0, -1, 0))
                elif offset.x > 0.2:
                    # Left Hand
                    direction = Vector((1, 0, 0))
                elif offset.x < -0.2:
                    # Right Hand
                    direction = Vector((-1, 0, 0))
                else:
                    # Head
                    direction = Vector((0, 0, 1))
                return direction

            for bone in self.bones.values():
                bpy.ops.object.mode_set(mode="EDIT")

                edit_bone = armature_object.data.edit_bones.new(bone.bone_name)

                if bone.parent is not None:
                    edit_bone_parent = armature_object.data.edit_bones.get(
                        bone.parent.bone_name
                    )
                    edit_bone.parent = edit_bone_parent

                    if bone.parent.child is bone:
                        edit_bone_parent.tail = bone.get_blender_global_pos()
                        bone.parent.set_transform_matrix(edit_bone=edit_bone_parent)

                edit_bone.roll = 0
                edit_bone.head = (
                    bone.get_blender_global_pos()
                    if bone.parent is not None
                    else Vector()
                )

                if bone.child is None:
                    direction = get_bone_direction(edit_bone.head)

                    bone_length = edit_bone.parent.length

                    edit_bone.tail = direction * bone_length + edit_bone.head

                    bone.set_transform_matrix(edit_bone=edit_bone)

                edit_bone.use_local_location = True
                edit_bone.use_inherit_rotation = True
            return True
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")

            if not is_create_armature:
                # sets up transform_matrix
                bpy.data.objects.remove(armature_object, do_unlink=True)
                bpy.data.armatures.remove(armature, do_unlink=True)

    def create_frame_data(
        self,
        data: dict[int, dict[str, Any]],
    ) -> dict[str, FrameData]:
        """Matches a frame's bone poses to the bones' names."""
        frames = {}
        for bone_id in data:
            pos = Vector(data[bone_id]["pos"])
            x, y, z, w = data[bone_id]["rot"]
            rot = Quaternion((w, x, y, z))

            frame_data = FrameData(location=pos, quaternion_rotation=rot)

            # NatNet packs the skeleton ID into the high 16 bits of each bone's ID.
            # this decodes the low 16 bits to find the bone's ID.
            bone_data = self.get_bone_by_id(bone_id=bone_id & 0xFFFF)

            frames[bone_data.bone_name] = frame_data
        return frames

    def render_skeleton_and_insert_keyframe(
        self,
        object: Object,
        frame_data: dict[str, FrameData],
        keyframe_num: Optional[int] = None,
        # CLAUDE SESS 2026-12-17: the timecode to key, in the docstring too (PB-6)
        timecode: Optional[Timecode] = None,
    ):
        """Poses an armature from a frame. When keyframe_num is given, keys the pose
        and the frame's timecode.
        A deleted armature is unassigned, and one with a missing bone is skipped."""
        try:
            frames = frame_data
            for bone in self.bones.values():
                pose_bone = object.pose.bones[bone.bone_name]

                if pose_bone.parent is None:
                    # root
                    child_bone = bone.child
                    child_pose_bone = object.pose.bones[child_bone.bone_name]

                    frame_pos = frames[child_bone.bone_name].location.copy()
                    frame_pos.y -= child_bone.get_global_pos().y
                    child_pose_bone.location = child_bone.transform_matrix @ frame_pos
                else:
                    frame_rot = frames[bone.bone_name].quaternion_rotation
                    pose_bone.rotation_mode = "QUATERNION"
                    # keep the sign of the bone's previous rotation.
                    rot = bone.to_blender_rot(frame_rot)
                    if rot.dot(pose_bone.rotation_quaternion) < 0:
                        rot.negate()
                    pose_bone.rotation_quaternion = rot

            if keyframe_num is not None:
                ActionRepository.assign_action(object=object)
                ActionRepository.keyframe_insert(
                    object=object,
                    frame_num=keyframe_num,
                )
                # CLAUDE SESS 2026-12-17: keys the frame's timecode (PB-6)
                ActionRepository.timecode_keyframe_insert(
                    object, timecode, keyframe_num
                )

        except ReferenceError:
            SkeletonRepository.remove_render_object(object)
        # ensures a malformed bone in Blender skips this armature only
        except KeyError:
            pass


class SkeletonRepository:
    """Tracks every Motive skeleton and which armatures follow each one.
    Also responsible for posing and keying them."""

    skeletons: dict[int, SkeletonData] = {}

    render_object_to_skeleton: dict[Object, Optional[SkeletonData]] = {}

    @classmethod
    def append_skeleton(cls, skeleton: SkeletonData) -> None:
        """Stores a skeleton Motive described.
        An identical resend keeps the stored skeleton and its matrices."""
        # keeps the stored skeleton and its matrices when Motive resends the same one.
        stored = cls.skeletons.get(skeleton.skeleton_id)
        if stored is not None and stored.layout() == skeleton.layout():
            return
        cls.skeletons = {**cls.skeletons, skeleton.skeleton_id: skeleton}

    @classmethod
    def set_transform_matrix(cls) -> None:
        """Sets up the conversion matrices of every skeleton
        that doesn't have them yet."""
        # restore the user's active object after armature creation
        active_object = bpy.context.view_layer.objects.active
        for skeleton in cls.skeletons.values():
            if skeleton.bones[0].transform_matrix is None:
                skeleton.create_armature(is_create_armature=False)
        bpy.context.view_layer.objects.active = active_object

    @classmethod
    def create_armatures(cls, skeleton_ids) -> int:
        """Creates armatures for each skeleton
        in Motive's current asset list."""
        num_armatures = 0
        for skeleton in cls.skeletons.values():
            if skeleton.skeleton_id in skeleton_ids:
                num_armatures += skeleton.create_armature()
        return num_armatures

    @classmethod
    def update_render_object(cls, skeleton_id: str, object: Object):
        """Assigns an armature to a skeleton by ID.
        None or an unknown ID leaves it following nothing."""
        try:
            skeleton_id = int(skeleton_id)
        except ValueError:
            skeleton_id = -1

        cls.render_object_to_skeleton[object] = cls.skeletons.get(skeleton_id)

    @classmethod
    def remove_render_object(cls, object: Object):
        """Unassigns an armature."""
        cls.render_object_to_skeleton = {
            o: s for o, s in cls.render_object_to_skeleton.items() if o is not object
        }

    @classmethod
    def remove_deleted_objects(cls):
        """Forgets armatures that were deleted."""
        armatures = cls.render_object_to_skeleton
        if not all(object_exists(obj) for obj in armatures):
            cls.render_object_to_skeleton = {
                obj: skeleton
                for obj, skeleton in armatures.items()
                if object_exists(obj)
            }

    @classmethod
    def clear(cls):
        """Forgets every skeleton and assignment.
        Sets the armatures' dropdowns back to None."""
        cls.skeletons = {}

        for object in cls.render_object_to_skeleton:
            try:
                object.obj_prop.skeletons = "None"
            except ReferenceError:
                # only a deleted object's error is skipped
                continue

        cls.render_object_to_skeleton = {}

    @classmethod
    def render_skeletons_and_insert_keyframe(
        cls,
        target_skeleton_data: SkeletonData,
        frame_data: dict[str, FrameData],
        keyframe_num: Optional[int] = None,
        skip_recorded: bool = False,
        # CLAUDE SESS 2026-12-17: the timecode to key (PB-6)
        timecode: Optional[Timecode] = None,
    ):
        """Poses every armature assigned to a skeleton from a frame.
        Keys them while recording. Creates skeleton's matrices when it's first drawn."""
        # sets up the matrices of a skeleton that arrived/changed after Start Receiver
        if target_skeleton_data.bones[0].transform_matrix is None:
            cls.set_transform_matrix()
        for object, skeleton_data in cls.render_object_to_skeleton.items():
            # leave recorded armatures to the timeline while live view is held
            if skip_recorded and has_recording(object):
                continue
            if (
                skeleton_data is not None
                and skeleton_data.skeleton_id == target_skeleton_data.skeleton_id
            ):
                target_skeleton_data.render_skeleton_and_insert_keyframe(
                    object=object,
                    keyframe_num=keyframe_num,
                    frame_data=frame_data,
                    # CLAUDE SESS 2026-12-17: passes the timecode on (PB-6)
                    timecode=timecode,
                )

    @classmethod
    def get_render_skeletons(cls) -> list[Object]:
        """Returns every armature assigned to a skeleton."""
        return list(
            object
            for object, skeleton_data in cls.render_object_to_skeleton.items()
            if skeleton_data is not None
        )
