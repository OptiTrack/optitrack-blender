import ipaddress
import struct
import traceback
from queue import Queue
from time import sleep, time

import bpy
import mathutils
from bpy.types import Operator

from .Modified_NatNetClient import NatNetClient
from .repository.action import ActionRepository, has_recording
from .repository.skeleton import SkeletonRepository


def reset_plugin_properties():
    """Reset the plugin's own properties when the connection stops.
    Keeps user settings in the Motive menu."""
    wm = bpy.context.window_manager
    wm.connection_status = False
    wm.start_status = False
    # true while recording
    wm.record_status = False
    # clears the dropdowns without running their update functions
    for obj in bpy.data.objects:
        obj.obj_prop.property_unset("rigid_bodies")
        obj.obj_prop.property_unset("skeletons")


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
    """Stops timeline playback, leaving the playhead where it is."""
    for window in bpy.context.window_manager.windows:
        if window.screen.is_animation_playing:
            with bpy.context.temp_override(window=window, screen=window.screen):
                bpy.ops.screen.animation_cancel(restore_frame=False)
            return True
    return False


def redraw_sidebar():
    """Redraws the 3D Viewports, including the Motive sidebar panels."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def show_message(text):
    """Shows a short popup message, for code that runs outside an operator."""
    window = bpy.context.window_manager.windows[0]

    def draw(menu, context):
        menu.layout.label(text=text)

    with bpy.context.temp_override(window=window, screen=window.screen):
        bpy.context.window_manager.popup_menu(draw, title="Motive", icon="INFO")


TICK_INTERVAL_SECONDS = 1 / 120  # 120 Hz
FRAME_BUDGET_SECONDS = 0.008  # 8 ms

# how long Start Connection waits for Motive to answer.
SERVER_TIMEOUT_SECONDS = 3.0


class ConnectionSetup:
    def __init__(self):
        self.reset_to_initial()
        # the registered tick() timer, or None when it isn't running
        self.tick_timer = None

    def reset_to_initial(self):
        self.streaming_client = None
        self.indicate_model_changed = None
        self.indicate_motive_edit = None
        # the objects each Motive rigid body animates
        # mapped by {motive_ID: frozenset of Blender objects}
        self.rigid_body_objects = {}
        self.q = Queue()
        self.is_running = None
        self.frame_start = 0
        self.live_record = False
        # true while recording with Record Frame Range
        self.record_range = False
        self.bone_convention = "FBX"
        # Resample to Scene Frame Rate enabled, otherwise None
        self.resample_ratio = None
        # the last rotation received for each rigid body, mapped by Motive ID
        self.last_rb_rot = {}
        # true once the timeline moves while receiving.
        # pressing Start Receiver sets this to False to swap.
        self.hold_recorded = False
        # session_uids of the objects object_handler has
        # linked from their dropdowns
        self.seen_objects = set()

        FRAME_PER_SEC = 30
        self.SEC_PER_FRAME = 1 / FRAME_PER_SEC
        self.current_time = time()

    @property
    def assets_motive(self):
        """Motive's asset descriptions, as the NatNet client last received them.
        ( {"rb_desc": {motive_ID: {"name": ...}}, "ske_desc": {...}} )"""
        if self.streaming_client is None:
            return {}
        return self.streaming_client.desc_dict

    def connect_button_clicked(self, options, context):
        self.streaming_client.set_client_address(options["clientAddress"])
        self.streaming_client.set_server_address(options["serverAddress"])
        self.streaming_client.set_use_multicast(options["use_multicast"])

        # return an error message when the sockets didn't open
        # or when Motive didn't answer the connect request.
        try:
            self.is_running = self.streaming_client.run()
        except OSError:
            # A Client IP that isn't this computer's raises OSError
            # while the multicast socket is set up.
            self.is_running = False
        if not self.is_running:
            return (
                "Couldn't open a connection on Client IP "
                + options["clientAddress"]
                + ". Check that it's this computer's IP address."
            )
        if not self.wait_for_server():
            self.streaming_client.shutdown()
            return (
                "Motive didn't respond at Server IP "
                + options["serverAddress"]
                + ". Check that Motive is running and streaming."
            )

        # send commands to Motive to change its settings
        sz_commands = [
            "SetProperty,,Labeled Markers,false",
            "SetProperty,,Unlabeled Markers,false",
            "SetProperty,,Asset Markers,false",
            "SetProperty,,Rigid Bodies,true",
            "SetProperty,,Skeletons,true",
            "SetProperty,,Trained Markerset Markers,false",
            "SetProperty,,Trained Markerset Bones,false",
            "SetProperty,,Devices,false",
            "SetProperty,,Skeleton Coordinates,Local",
            "SetProperty,,Bone Naming Convention," + str(self.bone_convention),
            "SetProperty,,Up Axis,Y-Axis",
        ]
        for sz_command in sz_commands:
            self.streaming_client.send_command(sz_command)

        # Update connection state
        context.window_manager.connection_status = True

    def start_button_clicked(self, context):
        if context.window_manager.connection_status:
            self.streaming_client.data_listener = self.receive_data_frame

            # Update start state
            context.window_manager.start_status = True
            # takes recorded objects back to live
            self.hold_recorded = False

            # link objects whose dropdowns and links disagree
            self.sync_links()

            # start the tick that applies frames.
            # persistent so a file load doesn't remove it,
            # tick() stops itself.
            if self.tick_timer is None or not bpy.app.timers.is_registered(
                self.tick_timer
            ):
                self.tick_timer = self.tick
                bpy.app.timers.register(
                    self.tick_timer,
                    first_interval=TICK_INTERVAL_SECONDS,
                    persistent=True,
                )

    def hold_recorded_objects(self):
        """Holds live view for recorded objects once the user moves the
        timeline while receiving to swap live data and recording animations."""
        wm = bpy.context.window_manager
        # the plugin moves the timeline itself while recording
        if not wm.start_status or wm.record_status:
            return
        assigned = list(set().union(*self.rigid_body_objects.values()))
        assigned += SkeletonRepository.get_render_skeletons()
        if not self.hold_recorded and any(has_recording(obj) for obj in assigned):
            self.hold_recorded = True
            redraw_sidebar()

    def wait_for_server(self):
        """Wait for Motive's answer to a connect request."""
        deadline = time() + SERVER_TIMEOUT_SECONDS
        # connected() turns True once Motive's server info arrives.
        while not self.streaming_client.connected() and time() < deadline:
            sleep(0.01)
        return self.streaming_client.connected()

    def assign_rigid_body(self, obj, m_id):
        """Adds a Blender object to the objects a Motive rigid body animates.
        Creates new sets to replace old ones for thread safety."""
        objs = self.rigid_body_objects.get(m_id, frozenset())
        self.rigid_body_objects[m_id] = objs | {obj}

    def unassign_rigid_body(self, obj):
        """Removes a Blender object from the rigid body it follows."""
        for m_id, objs in list(self.rigid_body_objects.items()):
            if obj in objs:
                self.set_rigid_body_objects(m_id, objs - {obj})

    def remove_deleted_objects(self):
        """Removes deleted objects from the rigid bodies and skeletons
        they followed."""
        for m_id, objs in list(self.rigid_body_objects.items()):
            remaining = frozenset(obj for obj in objs if object_exists(obj))
            if remaining != objs:
                self.set_rigid_body_objects(m_id, remaining)
        armatures = SkeletonRepository.render_object_to_skeleton
        if not all(object_exists(obj) for obj in armatures):
            SkeletonRepository.render_object_to_skeleton = {
                obj: skeleton
                for obj, skeleton in armatures.items()
                if object_exists(obj)
            }

    def link_from_dropdowns(self, obj):
        """Links a newly seen object to the Motive assets its dropdowns show"""
        self.seen_objects.add(obj.session_uid)
        m_id = obj.obj_prop.rigid_bodies
        if m_id.isdigit():
            self.assign_rigid_body(obj, int(m_id))
        if obj.type == "ARMATURE":
            SkeletonRepository.update_render_object(obj.obj_prop.skeletons, obj)

    def sync_links(self):
        """Links every object to the Motive assets its dropdowns show.
        A dropdown whose asset is missing from Motive's list reads as "",
        and its object keeps the link it has."""
        self.remove_deleted_objects()
        # the rigid body each object follows now
        current = {
            obj: m_id for m_id, objs in self.rigid_body_objects.items() for obj in objs
        }
        rb_objects = {}
        armatures = SkeletonRepository.render_object_to_skeleton
        for obj in bpy.data.objects:
            self.seen_objects.add(obj.session_uid)
            m_id = obj.obj_prop.rigid_bodies
            if m_id.isdigit():
                m_id = int(m_id)
            elif m_id == "None":
                m_id = None
            else:
                m_id = current.get(obj)
            if m_id is not None:
                rb_objects[m_id] = rb_objects.get(m_id, frozenset()) | {obj}
            skeleton_id = obj.obj_prop.skeletons if obj.type == "ARMATURE" else ""
            if skeleton_id or (obj.type == "ARMATURE" and obj not in armatures):
                SkeletonRepository.update_render_object(skeleton_id, obj)
        # replaced in one step for the NatNet thread
        self.rigid_body_objects = rb_objects

    def set_rigid_body_objects(self, m_id, objs):
        """Stores a rigid body's objects, dropping the rigid body when empty."""
        if objs:
            self.rigid_body_objects[m_id] = objs
        else:
            self.rigid_body_objects.pop(m_id, None)

    def request_data_descriptions(self):
        """Requests fresh data descriptions of the scene from Motive.
        Motive's reply arrives later on the NatNet command thread,
        which stores it in the client's desc_dict."""
        self.streaming_client.send_modeldef_command()

    def request_frame_rate(self):
        """Asks Motive for its frame rate. Motive answers with a 4-byte float.
        Returns None if no answer arrives within a second."""
        client = self.streaming_client
        client.command_response = None
        client.send_command("FrameRate")
        deadline = time() + 1.0
        while client.command_response is None and time() < deadline:
            sleep(0.01)
        if client.command_response is None:
            return None
        (frame_rate,) = struct.unpack("<f", client.command_response)
        return frame_rate

    def start_resampling(self, context):
        """With Resample to Scene Frame Rate on, compute how many
        scene frames each Motive frame spans. Returns False if Motive's
        frame rate couldn't be read."""
        self.resample_ratio = None
        if not context.scene.init_prop.resample_recording:
            return True
        motive_fps = self.request_frame_rate()
        if not motive_fps:
            return False
        render = context.scene.render
        self.resample_ratio = render.fps / render.fps_base / motive_fps
        return True

    def resample_frame(self, q_vals):
        """Resample recorded Motive frames to the scene's frame rate.
        Each scene frame is keyed from its nearest Motive frame,
        intermediate Motive frames are dropped."""
        resampled = []
        for q_val in q_vals:
            exact = q_val[3] * self.resample_ratio
            scene_frame = round(exact)
            # for equally close Motive frames, the later one wins.
            if abs(exact - scene_frame) <= self.resample_ratio / 2 + 1e-6:
                resampled.append(q_val[:3] + (scene_frame,) + q_val[4:])
        return resampled

    def quat_loc_yup_zup(self, pos):
        """Translates Motive's [X, Y, Z] to Blender [X, -Z, Y]"""
        pos_copy = [0] * 3
        pos_copy[0] = pos[0]
        pos_copy[1] = -pos[2]
        pos_copy[2] = pos[1]
        return pos_copy

    def quat_rot_yup_zup(self, ori):
        """Translates Motive's quat p to Blender's quat p' = qpq^(-1)"""
        ori_quat = mathutils.Quaternion((ori[3], ori[0], ori[1], ori[2]))
        convert3 = mathutils.Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
        return (convert3 @ ori_quat.to_matrix() @ convert3.inverted()).to_quaternion()

    def receive_data_frame(self, data_dict):
        # when the models changed flag changes, request new asset descriptions.
        # the flag starts as None, so the first frame also requests them.
        if data_dict["tracked_models_changed"] != self.indicate_model_changed:
            self.streaming_client.send_modeldef_command()
        self.indicate_model_changed = data_dict["tracked_models_changed"]
        self.indicate_motive_edit = data_dict["edit_mode"]
        frame_num = data_dict["frame_number"]

        values = []

        # one entry per object assigned to the rigid body
        rb_objects = self.rigid_body_objects
        for key1 in data_dict["rb_data"]:
            objs = rb_objects.get(key1)
            if objs:
                m_val = data_dict["rb_data"][key1]  # rb.m_id = key1

                # Z-Up with quats
                pos1 = self.quat_loc_yup_zup(m_val["pos"])
                rot1 = self.quat_rot_yup_zup(m_val["rot"])
                # keep the sign of the rigid body's previous rotation
                prev_rot = self.last_rb_rot.get(key1)
                if prev_rot is not None and rot1.dot(prev_rot) < 0:
                    rot1.negate()
                self.last_rb_rot[key1] = rot1

                # one tuple per object
                # (object, pos, rot, frame_num, assetType, frame_data).
                # frame_data is None for rigid bodies
                for obj in objs:
                    values.append((obj, pos1, rot1, frame_num, "rigid_body", None))

        for skeleton_id, frame_data in data_dict["ske_data"].items():
            # skip a skeleton whose description hasn't arrived yet
            skeleton_data = SkeletonRepository.skeletons.get(skeleton_id)
            if skeleton_data is None:
                continue
            try:
                frame_data = skeleton_data.create_frame_data(data=frame_data)
            except KeyError:
                # the skeleton's bones changed in Motive. skip it until
                # its new description arrives
                continue
            values.append(
                (skeleton_id, skeleton_data, None, frame_num, "skeleton", frame_data)
            )

        # hand the frame to tick() and return
        self.q.put(values)

    def tick(self):
        """Applies queued frames once per tick interval.
        While recording, frames are processed in order within a work budget.
        Otherwise, older frames are dropped to keep the live view current.
        Stops when receiving has stopped and the queue is empty."""
        wm = bpy.context.window_manager
        if not wm.start_status and self.q.empty():
            self.tick_timer = None
            return None
        if wm.record_status:
            if timeline_playing():
                stop_playback()
                show_message("Playback is paused while recording.")
            # process frames in order, limiting work to budget
            budget_end = time() + FRAME_BUDGET_SECONDS
            while not self.q.empty() and time() < budget_end:
                self.update_object_loc()
        else:
            # drop older frames to prevent the live view from falling behind.
            while self.q.qsize() > 1:
                self.q.get()
            self.update_object_loc()
        return TICK_INTERVAL_SECONDS

    def update_object_loc(self):
        """Applies the oldest queued frame to the assigned objects
        and keys it while recording. Each frame determines which scene frame
        to key, then poses every rigid body and skeleton the same way:
        - Live mode keys from 0 at the first recorded frame,
          edit mode keys on Motive's frame numbers.
        - In edit mode, Record sets the scene's end frame to the newest frame.
        - Record Frame Range keys only frames inside the scene's frame range.
        Objects deleted after their frame was queued are skipped."""
        if self.q.empty():
            return
        q_vals = self.q.get()
        scene = bpy.context.scene
        recording = bpy.context.window_manager.record_status
        live_mode = not self.indicate_motive_edit

        # resample while recording if enabled
        if self.resample_ratio is not None and recording:
            q_vals = self.resample_frame(q_vals)

        current_frame = None
        for q_val in q_vals:
            # the frame to key this asset on, or None when not keying
            key_frame = None
            if recording:
                if live_mode:
                    # live mode keys from 0 at the first recorded frame
                    if not self.live_record:
                        self.frame_start = q_val[3]
                        self.live_record = True
                    frame = q_val[3] - self.frame_start
                else:
                    # edit mode keys on Motive's frame numbers
                    frame = q_val[3]
                    # Record extends the scene to the newest frame
                    if not self.record_range and scene.frame_end <= frame:
                        scene.frame_end = frame
                in_range = scene.frame_start <= frame <= scene.frame_end
                if self.record_range and not in_range:
                    # live mode still moves the playhead outside the range
                    if live_mode:
                        current_frame = frame
                    continue
                key_frame = current_frame = frame

            try:
                if q_val[4] == "rigid_body":
                    obj, pos, rot = q_val[:3]
                    # leave recorded objects to the timeline
                    # while live view is held
                    held = key_frame is None and self.hold_recorded
                    if held and has_recording(obj):
                        continue
                    obj.location = pos
                    obj.rotation_mode = "QUATERNION"
                    obj.rotation_quaternion = rot
                    if key_frame is not None:
                        ActionRepository.assign_action(obj)
                        ActionRepository.object_keyframe_insert(obj, key_frame)
                elif q_val[4] == "skeleton":
                    _, skeleton_data, _, _, _, frame_data = q_val
                    SkeletonRepository.render_skeletons_and_insert_keyframe(
                        keyframe_num=key_frame,
                        target_skeleton_data=skeleton_data,
                        frame_data=frame_data,
                        # skip recorded armatures while live view is held
                        skip_recorded=key_frame is None and self.hold_recorded,
                    )
            except (KeyError, ReferenceError):
                # the object was deleted, or Motive's assets changed,
                # since the frame was queued
                pass

        if current_frame is not None and (
            time() - self.current_time >= self.SEC_PER_FRAME
        ):
            scene.frame_set(current_frame)
            self.current_time = time()

    def pause_button_clicked(
        self, context
    ):  # Stop the data stream, but don't update the stored info
        if self.streaming_client:
            self.streaming_client.data_listener = None
            context.window_manager.start_status = False

    def stop_recording(self, context):
        """Keys the frames that arrived before recording stopped,
        then recalculates the keys' handles."""
        for _ in range(self.q.qsize()):
            self.update_object_loc()
        context.window_manager.record_status = False
        self.live_record = False
        ActionRepository.update_fcurves()

    def stop_button_clicked(self, context):  # Stop connection
        if context.window_manager.record_status:
            self.stop_recording(context)
        if self.streaming_client:
            self.streaming_client.shutdown()
            self.streaming_client = None
            context.window_manager.connection_status = False


class ConnectOperator(Operator):
    bl_idname = "wm.connect_button"
    bl_description = "Establish the connection"
    bl_label = "Start Connection"

    connection_setup = ConnectionSetup()

    @classmethod
    def poll(cls, context):
        return not context.window_manager.connection_status

    def execute(self, context):
        ActionRepository.set_take_idx()
        SkeletonRepository.clear()

        conn = self.connection_setup
        # the options are built on every connect
        options = {
            "clientAddress": context.scene.init_prop.client_address,
            "serverAddress": context.scene.init_prop.server_address,
            "use_multicast": True,
        }

        # check the ips
        try:
            ipaddress.ip_address(options["clientAddress"])
        except ValueError:
            self.report({"ERROR"}, "Client IP is not valid")
            return {"CANCELLED"}

        try:
            ipaddress.ip_address(options["serverAddress"])
        except ValueError:
            self.report({"ERROR"}, "Server IP is not valid")
            return {"CANCELLED"}

        conn.streaming_client = NatNetClient()
        try:
            error = conn.connect_button_clicked(options, context)
            if error is not None:
                conn.streaming_client = None
                self.report({"ERROR"}, error)
                return {"CANCELLED"}
            conn.request_data_descriptions()
            from .app_handlers import object_handler

            object_handler(context.scene)
        except Exception as e:
            # stop the NatNet threads before dropping the client
            if conn.streaming_client is not None and conn.is_running:
                conn.streaming_client.shutdown()
            conn.streaming_client = None
            context.window_manager.connection_status = False
            # reports the error and prints the traceback to the system console
            traceback.print_exc()
            self.report({"ERROR"}, f"Couldn't connect to Motive: {e}")
            return {"CANCELLED"}

        return {"FINISHED"}


class ConnectedOperator:
    """Mixin for operators that only run while connected to Motive."""

    @classmethod
    def poll(cls, context):
        # only runs while connected
        return context.window_manager.connection_status


class RefreshAssetsOperator(ConnectedOperator, Operator):
    bl_idname = "wm.refresh_button"
    bl_description = "Refresh the asset list"
    bl_label = "Refresh Assets"

    def execute(self, context):
        ConnectOperator.connection_setup.request_data_descriptions()
        return {"FINISHED"}


class StartOperator(ConnectedOperator, Operator):
    bl_idname = "wm.start_button"
    bl_description = "Start receiving the data for every frame"
    bl_label = "Start Receiver"

    def execute(self, context):
        # Start Receiver takes over from timeline playback
        stop_playback()
        ConnectOperator.connection_setup.start_button_clicked(context)
        SkeletonRepository.set_transform_matrix()
        return {"FINISHED"}


class PauseOperator(ConnectedOperator, Operator):
    bl_idname = "wm.pause_button"
    bl_description = "Stop the data coming in but don't reset the connection"
    bl_label = "Pause"

    def execute(self, context):
        ConnectOperator.connection_setup.pause_button_clicked(context)
        return {"FINISHED"}


class MotiveArmatureOperator(ConnectedOperator, Operator):
    bl_idname = "wm.add_armature"
    bl_description = "Add Human Meta-Rig with Motive's Skeleton Data"
    bl_label = "Add Motive Armature"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        # only creates armatures for skeletons in Motive's current asset list.
        assets = ConnectOperator.connection_setup.assets_motive
        SkeletonRepository.create_armatures(assets.get("ske_desc", {}))
        return {"FINISHED"}


RESAMPLE_FAILED_MESSAGE = (
    "Couldn't get Motive's frame rate. Recording without resampling."
)


class StartRecordOperator(Operator):
    bl_idname = "wm.start_record"
    bl_description = (
        "Start recording. With Record Frame Range on, only frames inside "
        "the scene's frame range are keyed"
    )
    bl_label = "Start Record"

    @classmethod
    def poll(cls, context):
        # only runs while connected and not recording
        wm = context.window_manager
        return wm.connection_status and not wm.record_status

    def execute(self, context):
        conn = ConnectOperator.connection_setup
        if stop_playback():
            self.report({"INFO"}, "Stopped playback to record.")
        # recorded objects follow live again after this recording
        conn.hold_recorded = False
        ActionRepository.cache_fcurves(SkeletonRepository.get_render_skeletons())
        # set up Resample to Scene Frame Rate
        if not conn.start_resampling(context):
            self.report({"WARNING"}, RESAMPLE_FAILED_MESSAGE)
        conn.record_range = context.scene.init_prop.custom_recording
        context.window_manager.record_status = True
        return {"FINISHED"}


class StopRecordOperator(Operator):
    bl_idname = "wm.stop_record"
    bl_description = "Stop recording"
    bl_label = "Stop"

    @classmethod
    def poll(cls, context):
        # only runs while recording
        return context.window_manager.record_status

    def execute(self, context):
        ConnectOperator.connection_setup.stop_recording(context)
        return {"FINISHED"}


class newActionOperator(Operator):
    bl_idname = "wm.new_action"
    bl_description = "Creates a new Action to record data onto"
    bl_label = "Create New Action"

    @classmethod
    def poll(cls, context):
        # greyed out while recording.
        # a new action mid-take would split the recording between two actions.
        return not context.window_manager.record_status

    def execute(self, context):
        is_updated = ActionRepository.set_take_idx()
        if is_updated is False:

            def draw(self, context):
                name = ActionRepository.get_action_name()
                self.layout.label(
                    text=f"You haven't recorded '{name}'. "
                    "Consider recording it before creating a new action.",
                )

            bpy.context.window_manager.popup_menu(draw, title="Warning", icon="ERROR")
        return {"FINISHED"}


class ResetOperator(Operator):
    bl_idname = "object.reset_operator"
    bl_description = "Reset the connection"
    bl_label = "Stop Connection"

    def execute(self, context):
        existing_connection = ConnectOperator.connection_setup
        existing_connection.stop_button_clicked(context)
        SkeletonRepository.clear()
        existing_connection.reset_to_initial()

        reset_plugin_properties()
        return {"FINISHED"}
