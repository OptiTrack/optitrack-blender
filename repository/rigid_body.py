# RigidBodyRepository animates objects from Motive rigid bodies.
# - Tracks which objects follow each rigid body
# - Poses objects and keys them while recording

from bpy.types import Object
from mathutils import Matrix, Quaternion
from ..blender_utils import object_exists
from .action import ActionRepository

# converts rotations from Motive's Y-up axes to Blender's Z-up axes
Y_UP_TO_Z_UP = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def to_blender_location(pos):
    """Converts Motive's Y-up [X, Y, Z] to Blender's Z-up [X, -Z, Y]."""
    return [pos[0], -pos[2], pos[1]]


def to_blender_rotation(rot):
    """Converts Motive's Y-up (x, y, z, w) quaternion to Blender's Z-up axes."""
    quat = Quaternion((rot[3], rot[0], rot[1], rot[2]))
    return (Y_UP_TO_Z_UP @ quat.to_matrix() @ Y_UP_TO_Z_UP.inverted()).to_quaternion()


class RigidBodyRepository:
    """Records the objects that follow a rigid body for all rigid bodies.
    Poses and keys rigid bodies using NatNet-passed frame data."""

    # the objects each Motive rigid body animates {motive_ID: frozenset of objects}.
    objects: dict[int, frozenset[Object]] = {}
    # the last rotation received for each rigid body {motive_ID: Quaternion}
    last_rotations: dict[int, Quaternion] = {}

    @classmethod
    def assign(cls, obj: Object, m_id: int):
        """Adds an object to the objects a Motive rigid body animates."""
        cls.objects[m_id] = cls.objects.get(m_id, frozenset()) | {obj}

    @classmethod
    def unassign(cls, obj: Object):
        """Removes an object from the rigid body it follows."""
        for m_id, objs in list(cls.objects.items()):
            if obj in objs:
                cls.set_objects(m_id, objs - {obj})

    @classmethod
    def remove_deleted_objects(cls):
        """Removes deleted objects from the rigid bodies they followed."""
        for m_id, objs in list(cls.objects.items()):
            remaining = frozenset(obj for obj in objs if object_exists(obj))
            if remaining != objs:
                cls.set_objects(m_id, remaining)

    @classmethod
    def set_objects(cls, m_id: int, objs: frozenset):
        """Stores a rigid body's objects, dropping the rigid body when empty."""
        if objs:
            cls.objects[m_id] = objs
        else:
            cls.objects.pop(m_id, None)

    @classmethod
    def get_render_objects(cls) -> list[Object]:
        """Returns every object assigned to a rigid body."""
        return list(set().union(*cls.objects.values()))

    @classmethod
    def clear(cls):
        """Forgets every assignment and previous rotation."""
        cls.objects = {}
        cls.last_rotations = {}

    @classmethod
    def to_blender_pose(cls, m_id: int, data: dict):
        """Converts a rigid body's frame data to a Blender location and rotation.
        Keeps the sign of the rigid body's previous rotation quaternion."""
        location = to_blender_location(data["pos"])
        rotation = to_blender_rotation(data["rot"])
        prev_rotation = cls.last_rotations.get(m_id)
        if prev_rotation is not None and rotation.dot(prev_rotation) < 0:
            rotation.negate()
        cls.last_rotations[m_id] = rotation
        return location, rotation

    @classmethod
    def render_and_insert_keyframe(
        cls,
        obj: Object,
        location,
        rotation: Quaternion,
        keyframe_num=None,
        # CLAUDE SESS 2026-12-17: the timecode to key, in the docstring too (PB-6)
        timecode=None,
    ):
        """Poses an object. When keyframe_num is given, keys the pose and the
        frame's timecode."""
        obj.location = location
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = rotation
        if keyframe_num is not None:
            ActionRepository.assign_action(obj)
            ActionRepository.object_keyframe_insert(obj, keyframe_num)
            # CLAUDE SESS 2026-12-17: keys the frame's timecode (PB-6)
            ActionRepository.timecode_keyframe_insert(obj, timecode, keyframe_num)
