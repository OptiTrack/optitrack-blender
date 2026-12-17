# Recorder decides which scene frame each Motive frame is keyed on.
# - Live mode in Motive keys from 0, edit mode keys on Motive's frame numbers
# - Record Frame Range keys only frames inside the scene's frame range
# - Resample to Scene Frame Rate keys at the Blender scene's frame rate
# - Recalculates the new keys' handles when recording stops

from .repository.action import ActionRepository


class Recorder:
    """Works out the scene frame to key each Motive frame on while recording.
    - Live mode keys from 0 at the first recorded frame,
      edit mode keys on Motive's frame numbers.
    - In edit mode, Record extends the scene's end frame to the newest frame.
    - Record Frame Range keys only frames inside the scene's frame range.
    - Resample to Scene Frame Rate keys at the scene's frame rate instead of
      Motive's."""

    def __init__(self):
        """Starts with no recording."""
        self.reset()

    def reset(self):
        """Clears the recording's settings."""
        # true while recording with Record Frame Range
        self.record_range = False
        # scene frames per Motive frame with Resample to Scene Frame Rate on,
        # otherwise None
        self.resample_ratio = None
        # the Motive frame that live mode keys as 0,
        # or None before the recording's first frame
        self.first_frame = None

    def start(self, scene, record_range, motive_fps):
        """Sets up a new recording.
        motive_fps is Motive's frame rate when resampling, otherwise None."""
        self.reset()
        self.record_range = record_range
        if motive_fps:
            render = scene.render
            self.resample_ratio = render.fps / render.fps_base / motive_fps

    def stop(self):
        """Ends the recording and recalculates the new keys' handles."""
        self.first_frame = None
        ActionRepository.update_fcurves()

    def resample(self, motive_frame):
        """Returns the scene frame to key this Motive frame on.
        Without resampling, returns the Motive frame's own number.
        With resampling, each scene frame is keyed from the Motive frame nearest to it.
        This returns that scene frame for the nearest Motive frame.
        Returns None for other frames during resampling, which are skipped."""
        if self.resample_ratio is None:
            return motive_frame
        exact = motive_frame * self.resample_ratio
        scene_frame = round(exact)
        # for equally close Motive frames, the later one wins
        if abs(exact - scene_frame) <= self.resample_ratio / 2 + 1e-6:
            return scene_frame
        return None

    def scene_frame(self, frame, live_mode, scene):
        """The scene frame to key a Motive frame on."""
        if live_mode:
            if self.first_frame is None:
                self.first_frame = frame
            return frame - self.first_frame
        # edit mode Record extends the scene to the newest frame
        if not self.record_range and scene.frame_end <= frame:
            scene.frame_end = frame
        return frame

    def in_range(self, frame, scene):
        """False for frames outside the scene's frame range
        while recording with Record Frame Range."""
        return not self.record_range or scene.frame_start <= frame <= scene.frame_end


# recorder singleton
recorder = Recorder()
