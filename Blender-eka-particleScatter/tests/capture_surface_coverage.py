import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_smoke_test import load_addon


def material(name, color):
    result = bpy.data.materials.new(name)
    result.diffuse_color = (*color, 1)
    result.use_nodes = True
    result.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    result.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.65
    return result


def aim(obj, position):
    obj.rotation_euler = (Vector(position) - obj.location).to_track_quat("-Z", "Y").to_euler()


def main():
    if "--output" not in sys.argv:
        raise RuntimeError("Pass --output followed by a destination directory")
    output = Path(sys.argv[sys.argv.index("--output") + 1])
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon = load_addon()
    addon.register()
    scene = bpy.context.scene
    surface_material = material("Slate Surface", (0.09, 0.16, 0.23))
    scatter_material = material("Golden Scatter", (0.95, 0.42, 0.055))
    bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.065, radius2=0.012, depth=0.28)
    source = bpy.context.object
    source.name = "Scatter Marker"
    for vertex in source.data.vertices:
        vertex.co.z += 0.14
    source.data.materials.append(scatter_material)
    source.location = (0, 0, -30)

    targets = []
    creators = (
        ("Plane", bpy.ops.mesh.primitive_plane_add, {}, (-3, -2.5, 0), (1.8, 1.8, 1)),
        ("Filled Circle", bpy.ops.mesh.primitive_circle_add,
         {"vertices": 64, "fill_type": "NGON"}, (3, -2.5, 0), (1.8, 1.8, 1)),
        ("Sphere", bpy.ops.mesh.primitive_uv_sphere_add,
         {"segments": 32, "ring_count": 16}, (-3, 2.5, 0), (1.5, 1.5, 1.5)),
        ("Cube", bpy.ops.mesh.primitive_cube_add, {}, (3, 2.5, 0), (1.4, 1.4, 1.4)),
    )
    for name, create, options, location, scale in creators:
        create(**options)
        target = bpy.context.object
        target.name = name
        target.location = location
        target.scale = scale
        target.data.materials.append(surface_material)
        settings = target.easy_mesh_scatter
        settings.source_object = source
        settings.density = 65
        settings.seed = 42
        settings.scale_min = 0.8
        settings.scale_max = 1.2
        settings.use_slope_filter = False
        settings.use_mask = False
        assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
        assert bpy.ops.easy_scatter.add_slot() == {"FINISHED"}
        second = target.easy_mesh_scatter_slots[target.easy_mesh_scatter_active_slot]
        second.target_object = None
        second.source_object = source
        second.density = 35
        second.seed = 73
        second.scale_min = 0.55
        second.scale_max = 0.85
        second.use_slope_filter = False
        second.use_mask = False
        assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
        targets.append(target)

    world = bpy.data.worlds.new("Preview World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.13, 0.16, 0.22, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.65
    scene.world = world
    for location, energy, size in (((-5, -4, 10), 2000, 8), ((5, 4, -8), 1800, 7)):
        bpy.ops.object.light_add(type="AREA", location=location)
        light = bpy.context.object
        light.data.energy = energy
        light.data.shape = "DISK"
        light.data.size = size
        aim(light, (0, 0, 0))
    bpy.ops.object.camera_add(location=(0, -13, 16))
    camera = bpy.context.object
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 14
    aim(camera, (0, 0, 0))
    scene.camera = camera
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.eevee.taa_render_samples = 32
    scene.render.resolution_x = 1400
    scene.render.resolution_y = 1100
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    labels = []
    for target in targets:
        label_y = 5.2 if target.location.y > 0 else -4.8
        bpy.ops.object.text_add(location=(target.location.x, label_y, 0))
        label = bpy.context.object
        label.rotation_euler = camera.rotation_euler
        label.name = f"{target.name} Label"
        label.data.body = target.name
        label.data.align_x = "CENTER"
        label.data.size = 0.38
        label.data.materials.append(scatter_material)
        labels.append(label)

    scene.render.filepath = str(output / "surface-coverage.png")
    bpy.ops.render.render(write_still=True)
    for obj in targets[:2] + labels:
        obj.hide_render = True
    camera.location = (0, -8, -12)
    aim(camera, (0, 2.5, 0))
    camera.data.ortho_scale = 10
    scene.render.resolution_y = 900
    scene.render.filepath = str(output / "surface-coverage-underside.png")
    bpy.ops.render.render(write_still=True)
    camera.location = (0, -13, 16)
    aim(camera, (0, 0, 0))
    camera.data.ortho_scale = 14
    scene.render.resolution_y = 1100
    for obj in targets[:2] + labels:
        obj.hide_render = False
    scene.render.filepath = str(output / "surface-coverage.png")
    bpy.ops.object.select_all(action="DESELECT")
    targets[0].select_set(True)
    bpy.context.view_layer.objects.active = targets[0]
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "surface-coverage.blend"))
    print(f"SURFACE_PREVIEWS_SAVED {output}")


if __name__ == "__main__":
    main()
