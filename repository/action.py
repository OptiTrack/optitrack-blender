# ActionRepository manages takes and keys recordings into them.
# - Names takes
# - Gets/creates a take's action
# - Sets up each object's slot and F-curves, cached the first time it's keyed
# - FAST-inserts keys, and recalculates the keyed F-curves' handles when
#   recording stops
# - Keys each recorded frame's Motive timecode on the object
# CLAUDE SESS 2026-12-17: header line above (PB-6)

import re
from enum import IntEnum
# CLAUDE SESS 2026-12-17: for has_recorded_timecode (PB-6)
from typing import Optional
import bpy
from bpy.types import (
    Action,
    FCurve,
    Object,
    PoseBone,
)
# CLAUDE SESS 2026-12-17: the frame's timecode type (PB-6)
from ..timecode import Timecode

if bpy.app.version >= (5, 0, 0):
    from bpy.types import ActionChannelbagFCurves as ActionFCurves
else:
    from bpy.types import ActionFCurves

# CLAUDE SESS 2026-12-17: the data path of CustomObjectProperties.timecode
TIMECODE_DATA_PATH = "obj_prop.timecode"


def has_recording(object: Object) -> bool:
    """True when the object has an action, so the timeline animates it."""
    try:
        return (
            object.animation_data is not None
            and object.animation_data.action is not None
        )
    except ReferenceError:
        # the object was deleted
        return False


# CLAUDE SESS 2026-12-17: new for PB-6. Also checks the action, because the
# timecode property keeps its last value after the animation is removed
def has_recorded_timecode(object: Optional[Object]) -> bool:
    """True when the object is animated by a recording with Motive's timecode."""
    return (
        object is not None
        and has_recording(object)
        and object.obj_prop.is_property_set("timecode")
    )


class FCurveIndexEnum(IntEnum):
    """The channel keyed by each of a bone's F-curves.
    Rotation W, X, Y, Z, location X, Y, Z."""

    QUATERNION_ROTATION_W = 0
    QUATERNION_ROTATION_X = 1
    QUATERNION_ROTATION_Y = 2
    QUATERNION_ROTATION_Z = 3

    LOCATION_X = 4
    LOCATION_Y = 5
    LOCATION_Z = 6

    def get_keyframe_value(self, pose_bone: PoseBone) -> float:
        """The bone's current value for this channel."""
        if self >= 4:
            value = pose_bone.location[self - 4]
        else:
            value = pose_bone.rotation_quaternion[self]
        return value


class ActionRepository:
    """Keys recordings into the current take's action through cached F-curves."""

    take_idx: int = 1

    # an armature's bone F-curves
    fcurves: dict[Object, dict[PoseBone, dict[FCurveIndexEnum, FCurve]]] = {}
    # a rigid body object's location and rotation F-curves
    object_fcurves: dict[Object, list[FCurve]] = {}
    # CLAUDE SESS 2026-12-17: an object's timecode F-curves (PB-6)
    timecode_fcurves: dict[Object, list[FCurve]] = {}

    @classmethod
    def get_action_name(cls) -> str:
        """Gets the current take's action name."""
        # formats name as Take<N>
        return f"Take{cls.take_idx}"

    @classmethod
    def set_take_idx(cls) -> bool:
        """Moves to the next free take number if the current take has been recorded.
        Returns False, keeping the number, if it hasn't."""
        cur_action = bpy.data.actions.get(cls.get_action_name())
        if cur_action is None:
            return False

        actions = list(bpy.data.actions)
        filtered_action_idxes = [
            int(action.name[4:])
            for action in actions
            if re.match(r"^Take[0-9]+$", action.name) is not None
        ]

        take_idx = 1 if not filtered_action_idxes else max(filtered_action_idxes) + 1
        cls.take_idx = take_idx
        return True

    @classmethod
    def clear_fcurve_cache(cls):
        """Forgets all cached F-curves so new ones are found the first
        time an object is keyed. Called when recording starts and after undo."""
        cls.fcurves = {}
        cls.object_fcurves = {}
        # CLAUDE SESS 2026-12-17: clears the timecode F-curves too
        cls.timecode_fcurves = {}

    @classmethod
    def cache_skeleton_fcurves(cls, object: Object) -> dict:
        """Finds or creates every F-curve an armature needs for the current take
        and stores references to them."""
        cls.assign_action(object)

        fcurves = cls.get_fcurves(object=object)

        pose_bone_to_fcurves: dict[PoseBone, dict[FCurveIndexEnum, FCurve]] = {}
        for pose_bone in object.pose.bones:
            pose_bone_fcurves: dict[FCurveIndexEnum, FCurve] = {}
            # escape the bone name to ensure valid data paths are made
            bone_name = bpy.utils.escape_identifier(pose_bone.name)
            if pose_bone.parent is not None and pose_bone.parent.parent is None:
                data_path = f'pose.bones["{bone_name}"].location'
                for fcurve_index_enum in [
                    FCurveIndexEnum.LOCATION_X,
                    FCurveIndexEnum.LOCATION_Y,
                    FCurveIndexEnum.LOCATION_Z,
                ]:
                    index = fcurve_index_enum - FCurveIndexEnum.LOCATION_X
                    fcurve = fcurves.find(
                        data_path=data_path,
                        index=index,
                    )
                    if fcurve is None:
                        fcurve = fcurves.new(
                            data_path=data_path,
                            index=index,
                        )
                    pose_bone_fcurves[fcurve_index_enum] = fcurve
            data_path = f'pose.bones["{bone_name}"].rotation_quaternion'
            for fcurve_index_enum in [
                FCurveIndexEnum.QUATERNION_ROTATION_W,
                FCurveIndexEnum.QUATERNION_ROTATION_X,
                FCurveIndexEnum.QUATERNION_ROTATION_Y,
                FCurveIndexEnum.QUATERNION_ROTATION_Z,
            ]:
                index = fcurve_index_enum
                fcurve = fcurves.find(
                    data_path=data_path,
                    index=index,
                )
                if fcurve is None:
                    fcurve = fcurves.new(
                        data_path=data_path,
                        index=index,
                    )
                pose_bone_fcurves[fcurve_index_enum] = fcurve
            pose_bone_to_fcurves[pose_bone] = pose_bone_fcurves
        cls.fcurves[object] = pose_bone_to_fcurves
        return pose_bone_to_fcurves

    @classmethod
    def keyframe_insert(
        cls,
        object: Object,
        frame_num: int,
    ):
        """Keys an armature's current pose.
        Rotation plus root bone location on every bone below the root."""
        pose_bone_to_fcurves = cls.fcurves.get(object)
        if pose_bone_to_fcurves is None:
            # caches the armature the first time it's keyed
            pose_bone_to_fcurves = cls.cache_skeleton_fcurves(object)

        for pose_bone in (
            pose_bone for pose_bone in object.pose.bones if pose_bone.parent is not None
        ):
            fcurves = pose_bone_to_fcurves[pose_bone]
            if pose_bone.parent.parent is None:
                fcurve_indexes = (
                    FCurveIndexEnum.QUATERNION_ROTATION_W,
                    FCurveIndexEnum.QUATERNION_ROTATION_X,
                    FCurveIndexEnum.QUATERNION_ROTATION_Y,
                    FCurveIndexEnum.QUATERNION_ROTATION_Z,
                    FCurveIndexEnum.LOCATION_X,
                    FCurveIndexEnum.LOCATION_Y,
                    FCurveIndexEnum.LOCATION_Z,
                )
            else:
                fcurve_indexes = (
                    FCurveIndexEnum.QUATERNION_ROTATION_W,
                    FCurveIndexEnum.QUATERNION_ROTATION_X,
                    FCurveIndexEnum.QUATERNION_ROTATION_Y,
                    FCurveIndexEnum.QUATERNION_ROTATION_Z,
                )
            for fcurve_index in fcurve_indexes:
                fcurve = fcurves[fcurve_index]
                value = fcurve_index.get_keyframe_value(pose_bone)
                fcurve.keyframe_points.insert(
                    frame=frame_num,
                    value=value,
                    options={"FAST"},
                )

    @classmethod
    def object_keyframe_insert(cls, object: Object, frame_num: int):
        """Keys a rigid body object's location and rotation
        with FAST inserts into cached F-curves."""
        fcurves = cls.object_fcurves.get(object)
        if fcurves is None:
            # CLAUDE SESS 2026-12-17: finds the F-curves with
            # find_or_create_fcurves, which timecode keying shares
            fcurves = cls.find_or_create_fcurves(object, "location", 3)
            fcurves += cls.find_or_create_fcurves(object, "rotation_quaternion", 4)
            cls.object_fcurves[object] = fcurves
        values = (*object.location, *object.rotation_quaternion)
        for fcurve, value in zip(fcurves, values):
            fcurve.keyframe_points.insert(
                frame=frame_num, value=value, options={"FAST"}
            )

    # CLAUDE SESS 2026-12-17: new for PB-6
    @classmethod
    def timecode_keyframe_insert(
        cls, object: Object, timecode: Timecode, frame_num: int
    ):
        """Keys a recorded frame's timecode on the object with FAST inserts into
        cached F-curves. The keys are constant, so a gap in the recording shows
        the last timecode instead of blending one."""
        fcurves = cls.timecode_fcurves.get(object)
        if fcurves is None:
            fcurves = cls.find_or_create_fcurves(object, TIMECODE_DATA_PATH, 5)
            cls.timecode_fcurves[object] = fcurves
        for fcurve, value in zip(fcurves, timecode):
            key = fcurve.keyframe_points.insert(
                frame=frame_num, value=value, options={"FAST"}
            )
            key.interpolation = "CONSTANT"

    @classmethod
    def update_fcurves(cls):
        """Calls update() on fcurves once FAST inserting is done."""
        for pose_bone_to_fcurves in cls.fcurves.values():
            for fcurves in pose_bone_to_fcurves.values():
                for fcurve in fcurves.values():
                    fcurve.update()
        # CLAUDE SESS 2026-12-17: includes the timecode F-curves
        for fcurves in (
            *cls.object_fcurves.values(),
            *cls.timecode_fcurves.values(),
        ):
            for fcurve in fcurves:
                fcurve.update()

    # CLAUDE SESS 2026-12-17: new, shared by rigid body and timecode keying
    @classmethod
    def find_or_create_fcurves(
        cls, object: Object, data_path: str, count: int
    ) -> list[FCurve]:
        """Finds or creates the F-curves for indexes 0 to count - 1 of one of the
        object's properties, in its slot of the current take's action."""
        cls.assign_action(object)
        channel_fcurves = cls.get_fcurves(object=object)
        fcurves = []
        for index in range(count):
            fcurve = channel_fcurves.find(data_path=data_path, index=index)
            if fcurve is None:
                fcurve = channel_fcurves.new(data_path=data_path, index=index)
            fcurves.append(fcurve)
        return fcurves

    @classmethod
    def get_fcurves(cls, object: Object) -> ActionFCurves:
        """The F-curves of the object's slot in its action. Creates the action's layer
        and strip if needed."""
        action = object.animation_data.action
        action_slot = object.animation_data.action_slot

        if not action.layers:
            action.layers.new("Layer")
        layer = action.layers[0]

        if not layer.strips:
            layer.strips.new(type="KEYFRAME")
        strip = layer.strips[0]

        channelbag = strip.channelbag(action_slot, ensure=True)

        return channelbag.fcurves

    @classmethod
    def get_action(cls, action_name: str) -> Action:
        """Finds an action by name, or creates it with a fake user so it's kept when
        unused."""
        action = bpy.data.actions.get(action_name)
        if not action:
            action = bpy.data.actions.new(name=action_name)
            action.use_fake_user = True
        return action

    @classmethod
    def assign_action(cls, object: Object):
        """Gives the object the current take's action, and a slot named after the
        object."""
        action_name = cls.get_action_name()
        if not object.animation_data:
            object.animation_data_create()
        if (
            object.animation_data.action is None
            or object.animation_data.action.name != action_name
        ):
            object.animation_data.action = cls.get_action(
                action_name=action_name,
            )
        if object.animation_data.action_slot is None:
            # get action_slot
            action_slot = object.animation_data.action.slots.get(object.name)
            if action_slot is None:
                action_slot = object.animation_data.action.slots.new(
                    id_type="OBJECT", name=object.name
                )

            object.animation_data.action_slot = action_slot
