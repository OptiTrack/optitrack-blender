# FrameReceiver applies Motive's live frames to Blender objects.
# - Queues each frame from NatNet's data thread as a Frame
# - Applies queued frames on Blender's main thread
# - Live view skips to the newest frame, recording keys every frame in order
# - Starts and pauses receiving
# - Holds recorded objects on their recording once the user moves the timeline
# - Keeps the timecode of the last frame taken from the queue, for the sidebar
# CLAUDE SESS 2026-12-17: header line above (PB-6)

from dataclasses import dataclass
from queue import Queue
from time import time
import bpy
from .blender_utils import (
    redraw_sidebar,
    show_message,
    stop_playback,
    timeline_playing,
)
from .connection import natnet
from .recorder import recorder
from .repository.action import has_recording
from .repository.rigid_body import RigidBodyRepository
from .repository.skeleton import SkeletonRepository
# CLAUDE SESS 2026-12-17: the frame's timecode type (PB-6)
from .timecode import Timecode

TICK_INTERVAL_SECONDS = 1 / 120  # 120 Hz
# how long one tick may spend keying queued frames while recording
FRAME_BUDGET_SECONDS = 0.008  # 8 ms
# how often recording moves the playhead
PLAYHEAD_INTERVAL_SECONDS = 1 / 30


@dataclass
class Frame:
    """Represents one Motive frame.
    Contains plugin-formatted rigid body and skeleton data."""

    # Motive's frame number
    number: int
    # (object, location, rotation) for each object assigned to a rigid body
    rigid_bodies: list
    # (SkeletonData, bone frames) for each skeleton in the frame
    skeletons: list
    # CLAUDE SESS 2026-12-17: Motive's timecode for the frame (PB-6)
    timecode: Timecode


class FrameReceiver:
    """Contains the function the NatNet data thread uses to queue each received frame.
    Implements the tick function running on the main thread that applies queued
    frame data to assigned objects."""

    def __init__(self):
        """Starts with an empty queue and no timer."""
        self.reset()
        # the registered tick() timer, or None when it isn't running
        self.tick_timer = None

    def reset(self):
        """Clears the queue and the receiving state. Keeps the timer."""
        self.queue = Queue()
        # contains a "tracked models changed" flag from the last frame if one appeared.
        # starts as None so the first frame requests asset descriptions
        self.models_changed = None
        # true while Motive is in Edit mode
        self.motive_edit_mode = None
        # true once the timeline moves while receiving. Recorded objects then
        # show their recording instead of live data until Start Receiver
        self.hold_recorded = False
        # when recording last moved the playhead
        self.playhead_time = time()
        # CLAUDE SESS 2026-12-17: the timecode of the last frame taken from the
        # queue, shown in the sidebar. None until the first frame
        self.timecode = None

    # NatNet data thread

    def receive_frame(self, data_dict):
        """Called by the NatNet data thread with each frame. Converts the frame
        for the assigned objects and queues it for the tick function."""
        # request new asset descriptions on the first frame
        # and whenever Motive's assets change
        if data_dict["tracked_models_changed"] != self.models_changed:
            natnet.request_data_descriptions()
        self.models_changed = data_dict["tracked_models_changed"]
        self.motive_edit_mode = data_dict["edit_mode"]

        rigid_bodies = []
        assigned = RigidBodyRepository.objects
        for m_id, rb_data in data_dict["rb_data"].items():
            objs = assigned.get(m_id)
            if objs:
                location, rotation = RigidBodyRepository.to_blender_pose(m_id, rb_data)
                rigid_bodies += [(obj, location, rotation) for obj in objs]

        skeletons = []
        for skeleton_id, bone_data in data_dict["ske_data"].items():
            # skip a skeleton whose description hasn't arrived yet
            skeleton_data = SkeletonRepository.skeletons.get(skeleton_id)
            if skeleton_data is None:
                continue
            try:
                bone_frames = skeleton_data.create_frame_data(data=bone_data)
            except KeyError:
                # the skeleton's bones changed in Motive.
                # skip it until its new description arrives
                continue
            skeletons.append((skeleton_data, bone_frames))

        # CLAUDE SESS 2026-12-17: adds the frame's timecode (PB-6)
        timecode = Timecode.from_natnet(
            data_dict["timecode"], data_dict["timecode_sub"]
        )
        self.queue.put(
            Frame(data_dict["frame_number"], rigid_bodies, skeletons, timecode)
        )

    # main thread

    def start(self, context):
        """Starts receiving, making the NatNet thread queue frames
        and prompts the tick function to start applying them."""
        natnet.set_frame_listener(self.receive_frame)
        context.window_manager.start_status = True
        # takes recorded objects back to live
        self.hold_recorded = False

        # persistent so a file load doesn't remove the timer. tick() stops itself
        if self.tick_timer is None or not bpy.app.timers.is_registered(
            self.tick_timer
        ):
            self.tick_timer = self.tick
            bpy.app.timers.register(
                self.tick_timer,
                first_interval=TICK_INTERVAL_SECONDS,
                persistent=True,
            )

    def pause(self, context):
        """Ignores new frames but keeps the connection.
        Frames already queued are still applied."""
        natnet.set_frame_listener(None)
        context.window_manager.start_status = False

    def stop_tick(self):
        """Unregisters the tick timer."""
        if self.tick_timer is not None and bpy.app.timers.is_registered(
            self.tick_timer
        ):
            bpy.app.timers.unregister(self.tick_timer)
        self.tick_timer = None

    def tick(self):
        """Applies queued frames once per tick interval.
        While recording, frames are applied in order within a work budget.
        Otherwise, older frames are dropped to keep the live view current.
        Stops when receiving has stopped and the queue is empty."""
        wm = bpy.context.window_manager
        if not wm.start_status and self.queue.empty():
            self.tick_timer = None
            return None
        if wm.record_status:
            if timeline_playing():
                stop_playback()
                show_message("Playback is paused while recording.")
            budget_end = time() + FRAME_BUDGET_SECONDS
            while not self.queue.empty() and time() < budget_end:
                self.apply_next_frame()
        else:
            # drop older frames to prevent the live view from falling behind
            while self.queue.qsize() > 1:
                self.queue.get()
            self.apply_next_frame()
        return TICK_INTERVAL_SECONDS

    def apply_next_frame(self):
        """Applies the oldest queued frame to the assigned objects
        and keys it while recording."""
        if self.queue.empty():
            return
        frame = self.queue.get()
        # CLAUDE SESS 2026-12-17: shows the frame's timecode in the sidebar, even
        # when the frame isn't keyed (resampled away or outside the frame range)
        self.timecode = frame.timecode
        redraw_sidebar()
        scene = bpy.context.scene
        recording = bpy.context.window_manager.record_status
        live_mode = not self.motive_edit_mode

        if recording:
            # None when resampling keys another Motive frame instead
            frame.number = recorder.resample(frame.number)
        if frame.number is None or not (frame.rigid_bodies or frame.skeletons):
            return

        # the scene frame to key the frame on, or None when not keying
        key_frame = None
        if recording:
            scene_frame = recorder.scene_frame(frame.number, live_mode, scene)
            if not recorder.in_range(scene_frame, scene):
                # frames outside Record Frame Range aren't applied or keyed.
                # live mode still moves the playhead
                if live_mode:
                    self.move_playhead(scene, scene_frame)
                return
            key_frame = scene_frame

        # while live view is held, recorded objects are left to the timeline
        skip_recorded = key_frame is None and self.hold_recorded
        for obj, location, rotation in frame.rigid_bodies:
            if skip_recorded and has_recording(obj):
                continue
            try:
                # CLAUDE SESS 2026-12-17: also passes the timecode to key (PB-6)
                RigidBodyRepository.render_and_insert_keyframe(
                    obj,
                    location,
                    rotation,
                    keyframe_num=key_frame,
                    timecode=frame.timecode,
                )
            except (KeyError, ReferenceError):
                # the object was deleted since the frame was queued
                pass
        for skeleton_data, bone_frames in frame.skeletons:
            try:
                SkeletonRepository.render_skeletons_and_insert_keyframe(
                    keyframe_num=key_frame,
                    target_skeleton_data=skeleton_data,
                    frame_data=bone_frames,
                    skip_recorded=skip_recorded,
                    # CLAUDE SESS 2026-12-17: the timecode to key (PB-6)
                    timecode=frame.timecode,
                )
            except (KeyError, ReferenceError):
                # an armature was deleted or Motive's assets changed
                # since the frame was queued
                pass

        if key_frame is not None:
            self.move_playhead(scene, key_frame)

    def apply_queued_frames(self):
        """Applies every frame queued so far, oldest first."""
        for _ in range(self.queue.qsize()):
            self.apply_next_frame()

    def move_playhead(self, scene, frame):
        """Moves the playhead to the frame being recorded
        at most once per playhead interval."""
        if time() - self.playhead_time >= PLAYHEAD_INTERVAL_SECONDS:
            scene.frame_set(frame)
            self.playhead_time = time()

    def hold_recorded_objects(self):
        """Holds live view for recorded objects once the user moves the
        timeline while receiving."""
        wm = bpy.context.window_manager
        # the plugin moves the timeline itself while recording
        if not wm.start_status or wm.record_status:
            return
        assigned = RigidBodyRepository.get_render_objects()
        assigned += SkeletonRepository.get_render_skeletons()
        if not self.hold_recorded and any(has_recording(obj) for obj in assigned):
            self.hold_recorded = True
            redraw_sidebar()


# frame receiver singleton
receiver = FrameReceiver()
