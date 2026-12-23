# MarkerRepository shows Motive's markers in the 3D Viewports.
# - Keeps the markers of the latest frame, including the hidden ones
# - Gives each asset's markers their own color
# - Draws them itself instead of adding Blender objects, so they can't be selected
#   and aren't in the Outliner, recordings, or renders

from random import uniform
import bmesh
import bpy
import gpu
from bpy.types import Scene
from gpu_extras.batch import batch_for_shader
from mathutils import Color
from ..blender_utils import redraw_sidebar, redraw_viewports
from .rigid_body import to_blender_location

# used in place of an asset name for the unlabeled markers
UNLABELED = "Unlabeled"

# meters. The same marker size as the Omniverse plugin
MARKER_RADIUS = 0.007
# red, as in the Omniverse plugin. Each asset gets a random color instead
UNLABELED_COLOR = Color((1.0, 0.0, 0.0))


class MarkerRepository:
    """Keeps the latest frame's markers and draws the ones shown in the scene. Which
    assets are shown and their colors are saved in scene.init_prop.marker_assets."""

    # the latest frame's markers in Motive's axes {asset name: positions}
    markers: dict[str, list] = {}
    # the sphere drawn for every marker, made the first time one is drawn
    sphere = None

    @classmethod
    def get_shown_assets(cls, scene: Scene) -> list:
        """Returns the settings of each asset whose markers are shown."""
        return [asset for asset in scene.init_prop.marker_assets if asset.show]

    @classmethod
    def toggle(cls, scene: Scene, asset_name: str):
        """Shows or hides an asset's markers."""
        assets = scene.init_prop.marker_assets
        asset = assets.get(asset_name)
        if asset is None:
            color = UNLABELED_COLOR
            if asset_name != UNLABELED:
                color = cls.pick_color(scene)
            asset = assets.add()
            asset.name = asset_name
            asset.color = color
        asset.show = not asset.show
        redraw_sidebar()

    @classmethod
    def pick_color(cls, scene: Scene) -> Color:
        """Returns a random bright color
        that stands out from the scene's other markers."""
        colors = [UNLABELED_COLOR]
        # copied with Color() because Blender converts a property's color wrong
        colors += [Color(asset.color) for asset in scene.init_prop.marker_assets]
        hues = sorted(color.from_scene_linear_to_srgb().h for color in colors)
        # hues wrap around, so the last gap ends at the first hue
        gaps = [
            (end - start, start) for start, end in zip(hues, hues[1:] + [hues[0] + 1])
        ]
        width, start = max(gaps)
        color = Color()
        color.hsv = ((start + width * uniform(0.25, 0.75)) % 1, 0.8, 1.0)
        return color.from_srgb_to_scene_linear()

    @classmethod
    def clear(cls):
        """Forgets the latest frame's markers."""
        cls.markers = {}
        redraw_viewports()

    @classmethod
    def update(cls, scene: Scene, marker_sets: dict, unlabeled_markers: list):
        """Stores the latest frame's markers."""
        cls.markers = {**marker_sets, UNLABELED: unlabeled_markers}
        if cls.get_shown_assets(scene):
            redraw_viewports()

    @classmethod
    def get_positions(cls, scene: Scene, asset_name: str) -> list:
        """Returns the latest positions of an asset's markers in Blender's axes."""
        positions = cls.markers.get(asset_name, [])
        if asset_name == UNLABELED:
            positions = positions[: scene.init_prop.unlabeled_marker_count]
        return [to_blender_location(pos) for pos in positions]

    @classmethod
    def draw(cls):
        """Draws each asset's markers in one flat color."""
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        if cls.sphere is None:
            sphere = bmesh.new()
            bmesh.ops.create_icosphere(sphere, subdivisions=3, radius=MARKER_RADIUS)
            corners = [vert.co[:] for face in sphere.faces for vert in face.verts]
            cls.sphere = batch_for_shader(shader, "TRIS", {"pos": corners})
            sphere.free()

        # objects in front of a marker still hide it
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(True)
        scene = bpy.context.scene
        for asset in cls.get_shown_assets(scene):
            # the viewport takes the color as it's displayed
            rgb = Color(asset.color).from_scene_linear_to_srgb()
            shader.uniform_float("color", (*rgb, 1.0))
            for position in cls.get_positions(scene, asset.name):
                with gpu.matrix.push_pop():
                    gpu.matrix.translate(position)
                    cls.sphere.draw(shader)
        gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set("NONE")
