import re
from enum import IntEnum
from typing import Protocol

import bpy
from bpy.types import (
    Action,
    FCurve,
    Object,
    PoseBone,
)

if bpy.app.version >= (5, 0, 0):
    from bpy.types import ActionChannelbagFCurves as ActionFCurves
else:
    from bpy.types import ActionFCurves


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


class FCurveIndexEnum(IntEnum):
    QUATERNION_ROTATION_W = 0
    QUATERNION_ROTATION_X = 1
    QUATERNION_ROTATION_Y = 2
    QUATERNION_ROTATION_Z = 3

    LOCATION_X = 4
    LOCATION_Y = 5
    LOCATION_Z = 6

    def get_keyframe_value(self, pose_bone: PoseBone) -> float:
        if self >= 4:
            value = pose_bone.location[self - 4]
        else:
            value = pose_bone.rotation_quaternion[self]
        return value


class ActionRepositoryProtocol(Protocol):
    take_idx: int

    fcurves: dict[Object, dict[PoseBone, dict[FCurveIndexEnum, FCurve]]] = {}
    # a rigid body object's location and rotation F-curves
    object_fcurves: dict[Object, list[FCurve]] = {}

    @classmethod
    def get_action_name(cls) -> str:
        raise NotImplementedError()

    @classmethod
    def set_take_idx(cls) -> bool:
        raise NotImplementedError()

    @classmethod
    def cache_fcurves(cls, objects: list[Object]):
        raise NotImplementedError()

    @classmethod
    def assign_action(cls, object: Object):
        raise NotImplementedError()

    @classmethod
    def get_fcurves(cls, object: Object) -> ActionFCurves:
        raise NotImplementedError()

    @classmethod
    def keyframe_insert(
        cls,
        object: Object,
        frame_num: int,
    ):
        raise NotImplementedError()

    @classmethod
    def object_keyframe_insert(cls, object: Object, frame_num: int):
        raise NotImplementedError()

    @classmethod
    def update_fcurves(cls):
        raise NotImplementedError()


class ActionRepositoryBase(ActionRepositoryProtocol):
    @classmethod
    def get_action_name(cls) -> str:
        return f"Take{cls.take_idx}"

    @classmethod
    def set_take_idx(cls) -> bool:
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
    def cache_fcurves(cls, objects: list[Object]):

        cls.fcurves = {}
        # rigid body F-curves are cached again per recording
        cls.object_fcurves = {}
        for object in objects:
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

    @classmethod
    def keyframe_insert(
        cls,
        object: Object,
        frame_num: int,
    ):
        pose_bone_to_fcurves = cls.fcurves[object]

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
                ),

    @classmethod
    def object_keyframe_insert(cls, object: Object, frame_num: int):
        """Keys a rigid body object's location and rotation
        with FAST inserts into cached F-curves."""
        fcurves = cls.object_fcurves.get(object)
        if fcurves is None:
            cls.assign_action(object)
            channel_fcurves = cls.get_fcurves(object=object)
            fcurves = []
            for data_path, count in (("location", 3), ("rotation_quaternion", 4)):
                for index in range(count):
                    fcurve = channel_fcurves.find(data_path=data_path, index=index)
                    if fcurve is None:
                        fcurve = channel_fcurves.new(data_path=data_path, index=index)
                    fcurves.append(fcurve)
            cls.object_fcurves[object] = fcurves
        values = (*object.location, *object.rotation_quaternion)
        for fcurve, value in zip(fcurves, values):
            fcurve.keyframe_points.insert(
                frame=frame_num, value=value, options={"FAST"}
            )

    @classmethod
    def update_fcurves(cls):
        """Calls update() on fcurves once FAST inserting is done."""
        for pose_bone_to_fcurves in cls.fcurves.values():
            for fcurves in pose_bone_to_fcurves.values():
                for fcurve in fcurves.values():
                    fcurve.update()
        for fcurves in cls.object_fcurves.values():
            for fcurve in fcurves:
                fcurve.update()


class ActionRepositoryWithSlot(ActionRepositoryBase):
    take_idx: int = 1

    fcurves: dict[Object, dict[PoseBone, dict[FCurveIndexEnum, FCurve]]] = {}

    @classmethod
    def get_fcurves(cls, object: Object) -> ActionFCurves:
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
        action = bpy.data.actions.get(action_name)
        if not action:
            action = bpy.data.actions.new(name=action_name)
            action.use_fake_user = True
        return action

    @classmethod
    def assign_action(cls, object: Object):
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


class ActionRepositoryWithoutSlot(ActionRepositoryBase):
    take_idx: int = 1

    fcurves: dict[Object, dict[PoseBone, dict[FCurveIndexEnum, FCurve]]] = {}

    @classmethod
    def get_fcurves(cls, object: Object) -> ActionFCurves:
        return object.animation_data.action.fcurves

    @classmethod
    def assign_action(cls, object: Object):
        action_name = f"{object.name}.{ActionRepository.get_action_name()}"
        if not object.animation_data:
            object.animation_data_create()
        if (
            not object.animation_data.action
            or object.animation_data.action.name != action_name
        ):
            action = bpy.data.actions.get(action_name)
            if action is None:
                action = bpy.data.actions.new(action_name)
                action.use_fake_user = True
            object.animation_data.action = action


if bpy.app.version >= (4, 4, 0):
    # ActionSlot is available after blender v4.4.0
    ActionRepository: ActionRepositoryProtocol = ActionRepositoryWithSlot
else:
    ActionRepository: ActionRepositoryProtocol = ActionRepositoryWithoutSlot
