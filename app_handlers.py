import bpy
from bpy.app.handlers import persistent

from .plugin_operators import ConnectOperator, reset_plugin_properties
from .property_definitions import CustomObjectProperties
from .repository.skeleton import SkeletonRepository


@persistent
def object_handler(scene):
    if bpy.context.window_manager.connection_status == True:
        existing_conn = ConnectOperator.connection_setup
        # print("inside handler: ", existing_conn.assets_motive)
        # if bpy.context.window_manager.operators:
        #     last_operator = bpy.context.window_manager.operators[-1].bl_idname
        #     if last_operator == "OBJECT_OT_delete" or last_operator == "OUTLINER_OT_delete": # check if any object is deleted with the scene update
        deleted_ids = []
        for key in existing_conn.rev_assets_blender:
            if (
                str(existing_conn.rev_assets_blender[key]["obj"])
                == "<bpy_struct, Object invalid>"
            ):
                deleted_ids.append(
                    (
                        key,
                        existing_conn.rev_assets_blender[key]["m_ID"],
                        existing_conn.rev_assets_blender[key]["asset_type"],
                    )
                )

        if deleted_ids:
            for (
                id
            ) in deleted_ids:
                # remove the deleted object from its rigid body
                if id[1] != "None":
                    existing_conn.unassign_rigid_body(id[0], id[1])
                del existing_conn.rev_assets_blender[id[0]]
                print("Object deleted, ID: ", id)

        for (
            obj
        ) in bpy.data.objects:  # update the dictionary every time the scene updates
            uid = obj.id_data.session_uid  # session-wide identifier for the data block
            if obj.type == "MESH":
                asset_type = "rigid_body"
            elif obj.type == "ARMATURE":
                asset_type = "skeleton"
            else:
                asset_type = obj.type
            # print("inside object_handler: ", existing_connection.assets_motive)
            # print("asset: ", obj.name, " ", obj.type, " ", asset)
            if uid not in existing_conn.rev_assets_blender:
                existing_conn.rev_assets_blender[uid] = {
                    "obj": obj,
                    "m_ID": "None",
                    "asset_type": asset_type,
                }
            else:
                existing_conn.rev_assets_blender[uid]["obj"] = obj
            if not hasattr(obj, "obj_prop"):
                obj.obj_prop = bpy.props.PointerProperty(type=CustomObjectProperties)
            obj.obj_prop.obj_name = (
                obj.name
            )  # assign object's name as one of the custom properties

            # Bind each armature object the first time it's seen
            # to the skeleton in its dropdown
            if (
                asset_type == "skeleton"
                and obj not in SkeletonRepository.render_object_to_skeleton
            ):
                SkeletonRepository.update_render_object(obj.obj_prop.skeletons, obj)


@persistent
def load_handler(dummy):  # every time a new file is loaded or created in Blender
    print("handler loaded")
    if ConnectOperator.connection_setup is not None:
        existing_connection = ConnectOperator.connection_setup
        if existing_connection.streaming_client is not None:
            existing_connection.streaming_client.shutdown()
            existing_connection.reset_to_initial()

            reset_plugin_properties()

            bpy.ops.object.select_all(action="DESELECT")
