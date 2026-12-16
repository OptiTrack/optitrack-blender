from dataclasses import dataclass
from typing import Any, Optional

import bpy
from bpy.types import EditBone, Object
from mathutils import Matrix, Quaternion, Vector

from .action import ActionRepository, has_recording


@dataclass
class FrameData:
    location: Vector = Vector()
    quaternion_rotation: Quaternion = Quaternion()


@dataclass
class BoneData:
    bone_id: int
    bone_name: str
    t_pose_head: Vector
    parent: Optional["BoneData"] = None

    child: Optional["BoneData"] = None

    transform_matrix: Optional[Matrix] = None

    def __post_init__(self):
        if self.parent is None:
            self.t_pose_head = Vector()
        if self.parent and self.parent.child is None:
            self.parent.child = self

    def get_global_pos(self) -> Vector:
        global_pos = self.t_pose_head
        if self.parent is not None:
            global_pos = global_pos + self.parent.get_global_pos()
        return global_pos

    def get_blender_global_pos(self) -> Vector:
        return self.to_blender_pos(self.get_global_pos())

    def to_blender_pos(self, pos: Vector) -> Vector:
        return Vector((pos.x, -pos.z, pos.y))

    def to_blender_rot(self, rot: Quaternion) -> Quaternion:
        convert3 = self.transform_matrix
        return (convert3 @ rot.to_matrix() @ convert3.inverted()).to_quaternion()

    def set_transform_matrix(self, edit_bone: EditBone):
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
    skeleton_id: int
    skeleton_name: str
    bones: dict[int, BoneData]

    @classmethod
    def create_skeleton(
        cls, skeleton_id: int, skeleton_name: str, bones: dict[int, BoneData]
    ) -> "SkeletonData":
        new_skelenton_data = cls(
            skeleton_id=skeleton_id,
            skeleton_name=skeleton_name,
            bones=bones,
        )
        return new_skelenton_data

    def layout(self) -> tuple:
        """The skeleton's name and each bone's ID, name, parent and T-pose
        position: everything the transform matrices are built from."""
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
        return self.bones[bone_id]

    def create_armature(
        self,
        is_create_armature: bool = True,
    ) -> bool:
        try:
            armature = bpy.data.armatures.new(self.skeleton_name)
            armature_object = bpy.data.objects.new(self.skeleton_name, armature)
            bpy.context.collection.objects.link(armature_object)
            bpy.context.view_layer.objects.active = armature_object

            # assigns the new armature to its associated Motive skeleton
            if is_create_armature:
                armature_object.obj_prop.skeletons = str(self.skeleton_id)

            def get_bone_direction(head: Vector) -> Vector:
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
                # this is for setting up transform_matrix
                bpy.data.objects.remove(armature_object, do_unlink=True)
                bpy.data.armatures.remove(armature, do_unlink=True)

    def create_frame_data(
        self,
        data: dict[int, dict[str, Any]],
    ) -> dict[str, FrameData]:
        frames = {}
        min_key = min(data.keys())  # TODO this is because of bone_id bug
        for bone_id in data:
            pos = Vector(data[bone_id]["pos"])
            x, y, z, w = data[bone_id]["rot"]
            rot = Quaternion((w, x, y, z))

            frame_data = FrameData(location=pos, quaternion_rotation=rot)

            bone_data = self.get_bone_by_id(bone_id=bone_id - min_key + 1)

            frames[bone_data.bone_name] = frame_data
        return frames

    def render_skeleton_and_insert_keyframe(
        self,
        object: Object,
        frame_data: dict[str, FrameData],
        keyframe_num: Optional[int] = None,
    ):
        try:
            frames = frame_data
            for bone in self.bones.values():
                pose_bone = object.pose.bones[bone.bone_name]

                if pose_bone.parent is None:
                    # Root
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

        except ReferenceError:
            SkeletonRepository.remove_render_object(object)
        # ensures a malformed bone in Blender skips this armature only
        except KeyError:
            pass


class SkeletonRepository:
    skeletons: dict[int, SkeletonData] = {}

    render_object_to_skeleton: dict[Object, Optional[SkeletonData]] = {}

    @classmethod
    def append_skeleton(cls, skeleton: SkeletonData) -> None:
        # keep the stored skeleton, and its transform matrices, when Motive
        # resends the same one. Replacing it would rebuild the matrices
        # from the timer, which switches modes on a temporary armature.
        stored = cls.skeletons.get(skeleton.skeleton_id)
        if stored is not None and stored.layout() == skeleton.layout():
            return
        cls.skeletons = {**cls.skeletons, skeleton.skeleton_id: skeleton}

    @classmethod
    def set_transform_matrix(cls) -> None:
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
        try:
            skeleton_id = int(skeleton_id)
        except ValueError:
            skeleton_id = -1

        cls.render_object_to_skeleton[object] = cls.skeletons.get(skeleton_id)

    @classmethod
    def remove_render_object(cls, object: Object):
        cls.render_object_to_skeleton = {
            o: s for o, s in cls.render_object_to_skeleton.items() if o is not object
        }

    @classmethod
    def clear(cls):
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
    ):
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
                )

    @classmethod
    def get_render_skeletons(cls) -> list[Object]:
        return list(
            object
            for object, skeleton_data in cls.render_object_to_skeleton.items()
            if skeleton_data is not None
        )
