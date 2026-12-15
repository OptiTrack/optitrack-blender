import ipaddress
import struct
import sys
from queue import Queue
from threading import Lock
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
    wm.record1_status = False
    wm.record2_status = False
    # clears the dropdowns without running their update functions
    for obj in bpy.data.objects:
        obj.obj_prop.property_unset("rigid_bodies")
        obj.obj_prop.property_unset("skeletons")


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


TICK_INTERVAL_SECONDS = 1 / 120 # 120 Hz
FRAME_BUDGET_SECONDS = 0.008    # 8 ms

# how long Start Connection waits for Motive to answer.
SERVER_TIMEOUT_SECONDS = 3.0


class ConnectionSetup:
    def __init__(self):
        self.streaming_client = None
        self.indicate_model_changed = None
        self.indicate_motive_edit = None
        self.assets_motive = {}  # ( {assetType: {motive_ID: motive_name}} )
        self.assets_blender = {}  # ( {assetType: {motive_ID: blender_ID}} )
        self.rev_assets_blender = {}  # ( {blender_ID: {object, motive_ID, assetType}} )
        self.q = Queue()
        self.l = Lock()
        self.is_running = None
        self.frame_start = 0
        self.live_record = False
        self.bone_convention = "FBX"
        # the registered tick() timer, or None when it isn't running
        self.tick_timer = None
        # ratio of scene frames per Motive frame while recording with
        # Resample to Scene Frame Rate enabled, otherwise None
        self.resample_ratio = None
        # the last rotation received for each rigid body, mapped by Motive ID
        self.last_rb_rot = {}
        # true once the timeline moves while receiving. holds playback
        self.hold_recorded = False

        FRAME_PER_SEC = 30
        self.SEC_PER_FRAME = 1 / FRAME_PER_SEC
        self.current_time = time()

    def reset_to_initial(self):
        self.streaming_client = None
        self.indicate_model_changed = None
        self.indicate_motive_edit = None
        self.assets_motive = {}
        self.assets_blender = {}
        self.rev_assets_blender = {}
        self.q = Queue()
        self.l = Lock()
        self.is_running = None
        self.frame_start = 0
        self.live_record = False
        self.bone_convention = "FBX"
        self.resample_ratio = None
        self.last_rb_rot = {}
        self.hold_recorded = False

        FRAME_PER_SEC = 30
        self.SEC_PER_FRAME = 1 / FRAME_PER_SEC
        self.current_time = time()

    # def signal_model_changed(self, tracked_model_changed): # flag to keep checking if Motive .tak changed
    #     self.indicate_model_changed = tracked_model_changed

    # def signal_motive_edit(self, edit_mode): # flag for live/edit mode in Motive
    #     self.indicate_motive_edit = edit_mode

    def connect_button_clicked(self, dict, context):
        if self.streaming_client is not None:
            self.streaming_client.set_client_address(dict["clientAddress"])
            self.streaming_client.set_server_address(dict["serverAddress"])
            self.streaming_client.set_use_multicast(dict["use_multicast"])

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
                    + dict["clientAddress"]
                    + ". Check that it's this computer's IP address."
                )
            if not self.wait_for_server():
                self.streaming_client.shutdown()
                return (
                    "Motive didn't respond at Server IP "
                    + dict["serverAddress"]
                    + ". Check that Motive is running and streaming."
                )

            # send commands to Motive to change its settings
            if self.is_running:
                sz_commands = [
                    "SetProperty,,Labeled Markers,false",
                    "SetProperty,,Unlabeled Markers,false",
                    "SetProperty,,Asset Markers,false",
                    "SetProperty,,Rigid Bodies,true",
                    "SetProperty,,Skeletons,true",
                    "SetProperty,,Trained Markerset Markers,false",
                    "SetProperty,,Trained Markerset Bones,false",
                    "SetProperty,,Devices,false",
                    # "SetProperty,,Skeleton Coordinates,Global",
                    "SetProperty,,Skeleton Coordinates,Local",
                    "SetProperty,,Bone Naming Convention," + str(self.bone_convention),
                    "SetProperty,,Up Axis,Y-Axis",
                ]
                for sz_command in sz_commands:
                    return_code = self.streaming_client.send_command(sz_command)

            # Update connection state
            context.window_manager.connection_status = True

        else:
            context.window_manager.connection_status = False
            try:
                sys.exit(1)
            except SystemExit:
                print("...")
            finally:
                print("exiting")

    def start_button_clicked(self, context):
        if context.window_manager.connection_status:
            self.streaming_client.data_listener = self.receive_data_frame

            # Update start state
            context.window_manager.start_status = True
            # takes recorded objects back to live
            self.hold_recorded = False

            # start the tick that applies frames.
            # persistent so a file load doesn't remove it,
            # tick() stops itself.
            if self.tick_timer is None:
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
        if not wm.start_status or wm.record1_status or wm.record2_status:
            return
        rb_ids = set().union(*self.assets_blender.get("rigid_body", {}).values())
        assigned = [self.rev_assets_blender[b_id]["obj"] for b_id in rb_ids]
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

    def assign_rigid_body(self, b_id, m_id):
        """Assigns a Motive rigid body a new Blender object to animate."""
        rb_objects = self.assets_blender.setdefault("rigid_body", {})
        rb_objects[m_id] = rb_objects.get(m_id, frozenset()) | {b_id}

    def unassign_rigid_body(self, b_id, m_id):
        """Removes a Blender object from the set
        of objects assigned to a Motive rigid body."""
        rb_objects = self.assets_blender.get("rigid_body", {})
        # new set prevents the NatNet thread from
        # reading a set while it's being edited
        remaining = rb_objects.get(m_id, frozenset()) - {b_id}
        if remaining:
            rb_objects[m_id] = remaining
        else:
            rb_objects.pop(m_id, None)

    def get_desc_dict(self, context):
        '''Array of all rigid bodies in the .tak file.
        Keep the rigid body assignments when Motive's asset list changes.
        Assignments are keyed by Motive ID, so an asset deleted in Motive
        stops sending data, and its object picks up again if the asset
        comes back with the same ID.'''
        self.assets_motive = self.streaming_client.desc_dict

    def request_data_descriptions(self, s_client, context):
        """Requests fresh data descriptions of the scene from Motive.
        Motive's reply arrives later on the NatNet command thread,
        which stores it in the client's desc_dict."""
        s_client.send_modeldef_command()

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

    def add_ls(self, ls1, ls2):
        added = list()
        for item1, item2 in zip(ls1, ls2):
            item = item1 + item2
            added.append(item)
        return added

    def subtract_ls(self, ls1, ls2):
        subtracted = list()
        for item1, item2 in zip(ls1, ls2):
            item = item1 - item2
            subtracted.append(item)
        return subtracted

    def quat_loc_yup_zup(self, pos):
        # Motive's [X, Y, Z] -> Blender [X, -Z, Y]
        pos_copy = [0] * 3
        pos_copy[0] = pos[0]
        pos_copy[1] = -pos[2]
        pos_copy[2] = pos[1]
        return pos_copy

    def quat_rot_yup_zup(self, ori):
        # Motive's quat p -> Blender's quat p' = qpq^(-1)
        ori_quat = mathutils.Quaternion((ori[3], ori[0], ori[1], ori[2]))
        convert3 = mathutils.Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
        return (convert3 @ ori_quat.to_matrix() @ convert3.inverted()).to_quaternion()

    def sca_first_last(self, ori):
        ori = list(ori)  # comment out later
        ori.append(ori.pop(0))
        return ori

    def sign(self, num):
        return int(num / abs(num)) if num != 0 else 0

    def quat_to_euler(self, ori):
        ori = mathutils.Quaternion(ori)
        ori = ori.to_matrix()
        eul = ori.to_euler("ZYX")
        return eul

    # def quat_modification(self, q): # only resolves lower body
    #     q_new = [0, 0, 0, 0]
    #     q_new[0] = -q[2]
    #     q_new[1] = q[3]
    #     q_new[2] = q[1]
    #     q_new[3] = q[0]
    #     return q_new

    def transform(self, rot_transform, rot):
        return rot_transform @ rot

    def transform_back(self, rot_transform, rot):
        return rot_transform.inverted() @ rot

    def armature_rb_transform(self, obj):
        mat_obj = obj.matrix_local.decompose()[1].to_matrix().to_4x4()
        mat_default = mathutils.Matrix(
            ((-1, 0, 0, 0), (0, 0, -1, 0), (0, -1, 0, 0), (0, 0, 0, 1))
        )  # Blender to Motive?
        rot_transform = (mat_default.inverted() @ mat_obj).to_quaternion()
        return rot_transform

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
        rb_objects = self.assets_blender.get("rigid_body", {})
        for key1 in data_dict["rb_data"]:
            b_ids = rb_objects.get(key1)
            if b_ids:
                m_val = data_dict["rb_data"][key1]  # rb.m_id = key1

                # Z-Up with quats
                pos1 = self.quat_loc_yup_zup(m_val["pos"])
                rot1 = self.quat_rot_yup_zup(m_val["rot"])
                # keep the sign of the rigid body's previous rotation
                prev_rot = self.last_rb_rot.get(key1)
                if prev_rot is not None and rot1.dot(prev_rot) < 0:
                    rot1.negate()
                self.last_rb_rot[key1] = rot1

                # sequence -> (assetID, pos, rot, frame_num, assetType, ske_rb)
                for b_id in b_ids:
                    value = (b_id, pos1, rot1, frame_num, "rigid_body", None)
                    values.append(value)

        for skeleton_id, frame_data in data_dict["ske_data"].items():
            # skip a skeleton whose description hasn't arrived yet
            skeleton_data = SkeletonRepository.skeletons.get(skeleton_id)
            if skeleton_data is None:
                continue
            frame_data = skeleton_data.create_frame_data(data=frame_data)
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
        if wm.record1_status or wm.record2_status:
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
        self.l.acquire()
        try:

            if not self.q.empty():
                q_vals = self.q.get()

                # resample while recording if enabled
                if self.resample_ratio is not None and (
                    bpy.context.window_manager.record1_status
                    or bpy.context.window_manager.record2_status
                ):
                    q_vals = self.resample_frame(q_vals)

                current_frame = None

                for q_val in q_vals:
                    try:
                        # live mode
                        if self.indicate_motive_edit == False:
                            # no definitive keyframes
                            if bpy.context.window_manager.record2_status == True:
                                bpy.context.window_manager.record1_status = False
                                if self.live_record == False:
                                    self.frame_start = q_val[3]
                                    print("frame start: ", self.frame_start)
                                self.live_record = True
                                current_frame = q_val[3] - self.frame_start
                                print("current_frame: ", current_frame)
                                # q_val[5] -> assetType, q_val[0] -> rbID

                                if q_val[4] == "rigid_body":
                                    my_obj = self.rev_assets_blender[q_val[0]]["obj"]
                                    my_obj.location = q_val[1]
                                    my_obj.rotation_mode = "QUATERNION"
                                    my_obj.rotation_quaternion = q_val[2]

                                    ActionRepository.assign_action(my_obj)
                                    ActionRepository.object_keyframe_insert(
                                        my_obj, current_frame
                                    )

                                elif q_val[4] == "skeleton":
                                    (
                                        skeleton_id,
                                        skeleton_data,
                                        _,
                                        frame_num,
                                        _,
                                        frame_data,
                                    ) = q_val
                                    SkeletonRepository.render_skeletons_and_insert_keyframe(
                                        keyframe_num=current_frame,
                                        target_skeleton_data=skeleton_data,
                                        frame_data=frame_data,
                                    )

                            # selective keyframes
                            elif bpy.context.window_manager.record1_status == True:
                                bpy.context.window_manager.record2_status = False
                                if self.live_record == False:
                                    self.frame_start = q_val[3]
                                self.live_record = True
                                current_frame = q_val[3] - self.frame_start
                                if (
                                    bpy.context.scene.frame_start
                                    <= current_frame
                                    <= bpy.context.scene.frame_end
                                ):
                                    # my_obj = self.rev_assets_blender[self.assets_blender[q_val[0]]]['obj']
                                    if q_val[4] == "rigid_body":
                                        my_obj = self.rev_assets_blender[q_val[0]][
                                            "obj"
                                        ]
                                        my_obj.location = q_val[1]
                                        my_obj.rotation_mode = "QUATERNION"
                                        my_obj.rotation_quaternion = q_val[2]

                                        ActionRepository.assign_action(my_obj)
                                        ActionRepository.object_keyframe_insert(
                                            my_obj, current_frame
                                        )
                                    elif q_val[4] == "skeleton":
                                        (
                                            skeleton_id,
                                            skeleton_data,
                                            _,
                                            frame_num,
                                            _,
                                            frame_data,
                                        ) = q_val
                                        SkeletonRepository.render_skeletons_and_insert_keyframe(
                                            keyframe_num=current_frame,
                                            target_skeleton_data=skeleton_data,
                                            frame_data=frame_data,
                                        )

                            # no recording
                            else:
                                # my_obj = self.rev_assets_blender[self.assets_blender[q_val[0]]]['obj']
                                if q_val[4] == "rigid_body":
                                    my_obj = self.rev_assets_blender[q_val[0]]["obj"]
                                    # leave recorded objects to the timeline
                                    # while live view is being held
                                    if self.hold_recorded and has_recording(my_obj):
                                        continue
                                    my_obj.location = q_val[1]
                                    my_obj.rotation_mode = "QUATERNION"
                                    my_obj.rotation_quaternion = q_val[2]
                                elif q_val[4] == "skeleton":
                                    (
                                        skeleton_id,
                                        skeleton_data,
                                        _,
                                        _,
                                        _,
                                        frame_data,
                                    ) = q_val
                                    SkeletonRepository.render_skeletons_and_insert_keyframe(
                                        target_skeleton_data=skeleton_data,
                                        frame_data=frame_data,
                                        # skip recorded armatures while live view is held
                                        skip_recorded=self.hold_recorded,
                                    )

                        # edit mode
                        else:
                            # no definitive keyframes
                            if bpy.context.window_manager.record2_status == True:
                                bpy.context.window_manager.record1_status = False
                                if bpy.context.scene.frame_end <= q_val[3]:
                                    bpy.context.scene.frame_end = q_val[3]

                                current_frame = q_val[3]

                                # my_obj = self.rev_assets_blender[self.assets_blender[q_val[0]]]['obj']\
                                #  # new_id
                                if q_val[4] == "rigid_body":
                                    my_obj = self.rev_assets_blender[q_val[0]]["obj"]
                                    my_obj.location = q_val[1]
                                    my_obj.rotation_mode = "QUATERNION"
                                    my_obj.rotation_quaternion = q_val[2]

                                    ActionRepository.assign_action(my_obj)
                                    ActionRepository.object_keyframe_insert(
                                        my_obj, current_frame
                                    )
                                elif q_val[4] == "skeleton":
                                    (
                                        skeleton_id,
                                        skeleton_data,
                                        _,
                                        frame_num,
                                        _,
                                        frame_data,
                                    ) = q_val
                                    SkeletonRepository.render_skeletons_and_insert_keyframe(
                                        keyframe_num=current_frame,
                                        target_skeleton_data=skeleton_data,
                                        frame_data=frame_data,
                                    )

                            # selective keyframes
                            elif bpy.context.window_manager.record1_status == True:
                                bpy.context.window_manager.record2_status = False
                                if (
                                    bpy.context.scene.frame_start
                                    <= q_val[3]
                                    <= bpy.context.scene.frame_end
                                ):
                                    current_frame = q_val[3]

                                    # my_obj = self.rev_assets_blender[self.assets_blender[q_val[0]]]['obj']
                                    if q_val[4] == "rigid_body":
                                        my_obj = self.rev_assets_blender[q_val[0]][
                                            "obj"
                                        ]
                                        my_obj.location = q_val[1]
                                        my_obj.rotation_mode = "QUATERNION"
                                        my_obj.rotation_quaternion = q_val[2]

                                        ActionRepository.assign_action(my_obj)
                                        ActionRepository.object_keyframe_insert(
                                            my_obj, current_frame
                                        )
                                    elif q_val[4] == "skeleton":
                                        (
                                            skeleton_id,
                                            skeleton_data,
                                            _,
                                            frame_num,
                                            _,
                                            frame_data,
                                        ) = q_val
                                        SkeletonRepository.render_skeletons_and_insert_keyframe(
                                            keyframe_num=current_frame,
                                            target_skeleton_data=skeleton_data,
                                            frame_data=frame_data,
                                        )

                            # no recording
                            else:
                                if q_val[4] == "rigid_body":
                                    my_obj = self.rev_assets_blender[q_val[0]]["obj"]
                                    # leave recorded objects to the timeline
                                    # while live view is held
                                    if self.hold_recorded and has_recording(my_obj):
                                        continue
                                    my_obj.location = q_val[1]
                                    my_obj.rotation_mode = "QUATERNION"
                                    my_obj.rotation_quaternion = q_val[2]
                                elif q_val[4] == "skeleton":
                                    (
                                        skeleton_id,
                                        skeleton_data,
                                        _,
                                        _,
                                        _,
                                        frame_data,
                                    ) = q_val
                                    SkeletonRepository.render_skeletons_and_insert_keyframe(
                                        target_skeleton_data=skeleton_data,
                                        frame_data=frame_data,
                                        skip_recorded=self.hold_recorded,
                                    )
                    except KeyError:
                        # if object id updated in middle of the running .tak
                        pass

                if current_frame is not None and (
                    time() - self.current_time >= self.SEC_PER_FRAME
                ):
                    bpy.context.scene.frame_set(current_frame)
                    self.current_time = time()
        finally:
            self.l.release()

    def stop_receive_rigid_body_frame(self, new_id, position, rotation, frame_number):
        pass

    def stop_receive_data_frame(self, data_dict):
        pass

    def pause_button_clicked(
        self, context
    ):  # Stop the data stream, but don't update the stored info
        if self.streaming_client:
            self.streaming_client.data_listener = self.stop_receive_data_frame
            context.window_manager.start_status = False

    def stop_button_clicked(self, context):  # Stop connection
        if self.streaming_client:
            self.streaming_client.shutdown()
            self.streaming_client = None
            context.window_manager.connection_status = False


class ConnectOperator(Operator):
    bl_idname = "wm.connect_button"
    bl_description = "Establish the connection"
    bl_label = "Start Connection"

    connection_setup = None
    if connection_setup is None:
        connection_setup = ConnectionSetup()

    def execute(self, context):
        ActionRepository.set_take_idx()
        SkeletonRepository.clear()

        conn = self.connection_setup
        # Initialize streaming client
        if conn.streaming_client is None:
            optionsDict = {
                "clientAddress": bpy.context.scene.init_prop.client_address,
                "serverAddress": bpy.context.scene.init_prop.server_address,
                "use_multicast": True,
            }

            # check the ips
            try:
                ipaddress.ip_address(optionsDict["clientAddress"])
            except ValueError:
                self.report({"ERROR"}, "Client IP is not valid")
                # conn.reset_to_initial()
                return {"CANCELLED"}

            try:
                ipaddress.ip_address(optionsDict["serverAddress"])
            except ValueError:
                self.report({"ERROR"}, "Server IP is not valid")
                conn.reset_to_initial()
                return {"CANCELLED"}

            conn.streaming_client = NatNetClient()
        try:
            error = conn.connect_button_clicked(optionsDict, context)
            if error is not None:
                conn.streaming_client = None
                self.report({"ERROR"}, error)
                return {"CANCELLED"}
            conn.request_data_descriptions(conn.streaming_client, context)
            print("connected")
            from .app_handlers import object_handler

            object_handler(context.scene)
        except Exception as e:
            # stop the NatNet threads before dropping the client
            if conn.streaming_client is not None and conn.is_running:
                conn.streaming_client.shutdown()
            conn.streaming_client = None
            context.window_manager.connection_status = False
            self.report({"ERROR"}, f"Check Toggle System Console")
            print("error: ", e)
            return {"CANCELLED"}

        return {"FINISHED"}


class RefreshAssetsOperator(Operator):
    bl_idname = "wm.refresh_button"
    bl_description = "Refresh the asset list"
    bl_label = "Refresh Assets"

    def execute(self, context):
        existing_conn = ConnectOperator.connection_setup
        existing_conn.request_data_descriptions(existing_conn.streaming_client, context)

        return {"FINISHED"}


class StartOperator(Operator):
    bl_idname = "wm.start_button"
    bl_description = "Start receiving the data for every frame"
    bl_label = "Start Receiver"

    def execute(self, context):
        # Start Receiver takes over from timeline playback
        stop_playback()
        ConnectOperator.connection_setup.start_button_clicked(context)
        SkeletonRepository.set_transform_matrix()
        return {"FINISHED"}


class PauseOperator(Operator):
    bl_idname = "wm.pause_button"
    bl_description = "Stop the data coming in but don't reset the connection"
    bl_label = "Pause"

    def execute(self, context):
        if ConnectOperator.connection_setup is not None:
            ConnectOperator.connection_setup.pause_button_clicked(context)
        return {"FINISHED"}


RESAMPLE_FAILED_MESSAGE = (
    "Couldn't get Motive's frame rate. Recording without resampling."
)


class StartRecordOperator(Operator):
    bl_idname = "wm.start_record2"
    bl_description = "Start recording"
    bl_label = "Start Record"

    def execute(self, context):
        if stop_playback():
            self.report({"INFO"}, "Stopped playback to record.")
        # recorded objects follow live again after this recording
        ConnectOperator.connection_setup.hold_recorded = False
        ActionRepository.cache_fcurves(SkeletonRepository.get_render_skeletons())
        if ConnectOperator.connection_setup is not None:
            # set up Resample to Scene Frame Rate
            if not ConnectOperator.connection_setup.start_resampling(context):
                self.report({"WARNING"}, RESAMPLE_FAILED_MESSAGE)
            context.window_manager.record2_status = True
            context.window_manager.record1_status = False
        return {"FINISHED"}


class StopRecordOperator(Operator):
    bl_idname = "wm.stop_record2"
    bl_description = "Stop recording"
    bl_label = "Stop"

    def execute(self, context):
        # keys the frames that arrived before Stop was pressed
        conn = ConnectOperator.connection_setup
        for _ in range(conn.q.qsize()):
            conn.update_object_loc()
        if ConnectOperator.connection_setup is not None:
            context.window_manager.record2_status = False
            ConnectOperator.connection_setup.live_record = False
        # recalculate the handles of the keys
        ActionRepository.update_fcurves()
        return {"FINISHED"}


class StartEndFrameOperator(Operator):
    bl_idname = "wm.set_frame"
    bl_description = "Set Frames for Recording"
    bl_label = "Set Frames for Recording"

    start_frame: bpy.props.IntProperty(name="Start Frame", default=0)
    end_frame: bpy.props.IntProperty(name="End Frame", default=250)

    def execute(self, context):
        initprop = context.scene.init_prop
        bpy.context.scene.frame_start = self.start_frame
        bpy.context.scene.frame_end = self.end_frame
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


class StartFrameRecordOperator(Operator):
    bl_idname = "wm.start_record1"
    bl_description = "Start recording"
    bl_label = "Start Record"

    def execute(self, context):
        if stop_playback():
            self.report({"INFO"}, "Stopped playback to record.")
        # recorded objects follow live again after this recording
        ConnectOperator.connection_setup.hold_recorded = False
        ActionRepository.cache_fcurves(SkeletonRepository.get_render_skeletons())
        if ConnectOperator.connection_setup is not None:
            # set up Resample to Scene Frame Rate
            if not ConnectOperator.connection_setup.start_resampling(context):
                self.report({"WARNING"}, RESAMPLE_FAILED_MESSAGE)
            context.window_manager.record1_status = True
            context.window_manager.record2_status = False
        return {"FINISHED"}


class StopFrameRecordOperator(Operator):
    bl_idname = "wm.stop_record1"
    bl_description = "Stop recording"
    bl_label = "Stop"

    def execute(self, context):
        # keys the frames that arrived before Stop was pressed
        conn = ConnectOperator.connection_setup
        for _ in range(conn.q.qsize()):
            conn.update_object_loc()
        if ConnectOperator.connection_setup is not None:
            context.window_manager.record1_status = False
            ConnectOperator.connection_setup.live_record = False
        # recalculate the handles of the keys
        ActionRepository.update_fcurves()
        return {"FINISHED"}


class newActionOperator(Operator):
    bl_idname = "wm.new_action"
    bl_description = "Creates a new Action to record data onto"
    bl_label = "Create New Action"

    def execute(self, context):
        is_updated = ActionRepository.set_take_idx()
        if is_updated is False:

            def draw(self, context):
                self.layout.label(
                    text=f"You haven't recorded '{ActionRepository.get_action_name()}'. Consider recording it before creating a new action.",
                )

            bpy.context.window_manager.popup_menu(draw, title="Warning", icon="ERROR")
        return {"FINISHED"}


class ResetOperator(Operator):
    bl_idname = "object.reset_operator"
    bl_description = "Reset the connection"
    bl_label = "Stop Connection"

    def execute(self, context):
        SkeletonRepository.clear()

        if ConnectOperator.connection_setup is not None:
            existing_connection = ConnectOperator.connection_setup
            existing_connection.stop_button_clicked(context)
            existing_connection.reset_to_initial()

        existing_connection = None

        reset_plugin_properties()

        # Deselect all objects
        bpy.ops.object.select_all(action="DESELECT")
        return {"FINISHED"}
