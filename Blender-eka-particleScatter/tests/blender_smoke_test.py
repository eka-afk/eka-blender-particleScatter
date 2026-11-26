import importlib.util
import math
from pathlib import Path
import sys
import tempfile

import bpy


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ADDON_PATH = PROJECT_ROOT / "easy_mesh_scatter" / "__init__.py"


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "easy_mesh_scatter_test",
        ADDON_PATH,
        submodule_search_locations=[str(ADDON_PATH.parent)],
    )
    addon = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = addon
    spec.loader.exec_module(addon)
    return addon


def create_mesh_object(name, vertices, faces, collection):
    mesh = bpy.data.meshes.new(f"{name} Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def modifier_input(addon, modifier, name):
    socket = addon._interface_input(modifier.node_group, name)
    if getattr(modifier, "properties", None) is not None:
        return getattr(modifier.properties.inputs, socket.identifier).value
    return modifier[socket.identifier]


def evaluated_vertex_count(target):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = target.evaluated_get(depsgraph)
    evaluated_mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        return len(evaluated_mesh.vertices)
    finally:
        evaluated.to_mesh_clear()


def evaluated_minimum_z(target):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = target.evaluated_get(depsgraph)
    evaluated_mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        return min(vertex.co.z for vertex in evaluated_mesh.vertices)
    finally:
        evaluated.to_mesh_clear()


def evaluated_instance_count(target):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    return sum(
        1 for instance in depsgraph.object_instances
        if instance.is_instance and instance.parent.original == target
    )


def evaluated_height(target):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = target.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        heights = [(target.matrix_world @ vertex.co).z for vertex in mesh.vertices]
        return max(heights) - min(heights)
    finally:
        evaluated.to_mesh_clear()


def render_source_pixels():
    with tempfile.TemporaryDirectory(prefix="eka-scatter-render-") as directory:
        bpy.context.scene.render.filepath = str(Path(directory) / "render.png")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(bpy.context.scene.render.filepath)
        try:
            pixels = list(image.pixels)
            red = sum(pixels[i] > 0.5 and pixels[i + 1] < 0.1 for i in range(0, len(pixels), 4))
            green = sum(pixels[i + 1] > 0.5 and pixels[i] < 0.1 for i in range(0, len(pixels), 4))
            return red, green
        finally:
            bpy.data.images.remove(image)


def check_slot_persistence(addon, target, source, second_source):
    names = (target.name, source.name, second_source.name)
    first_modifier = addon._find_scatter_modifier(target, target.easy_mesh_scatter_slots[0])
    first_modifier.show_viewport = False
    first_modifier.show_render = False
    first_modifier.name = "Renamed First Slot"
    target.easy_mesh_scatter_active_slot = 1
    with tempfile.TemporaryDirectory(prefix="eka-scatter-save-") as directory:
        filepath = str(Path(directory) / "slots.blend")
        bpy.ops.wm.save_as_mainfile(filepath=filepath)
        bpy.ops.wm.open_mainfile(filepath=filepath)
    target, source, second_source = (bpy.data.objects[name] for name in names)
    assert target.easy_mesh_scatter_active_slot == 1
    first_slot, second_slot = target.easy_mesh_scatter_slots
    assert first_slot.source_object == source
    assert second_slot.source_object == second_source
    assert first_slot.target_object != second_slot.target_object
    first_modifier = addon._find_scatter_modifier(target, first_slot)
    second_modifier = addon._find_scatter_modifier(target, second_slot)
    assert first_modifier is not None and second_modifier is not None, (
        [slot.slot_id for slot in target.easy_mesh_scatter_slots],
        [(modifier.name, modifier.get("easy_mesh_scatter_slot"), modifier.node_group.get(addon.NODE_GROUP_TAG))
         for modifier in target.modifiers],
    )
    assert not first_modifier.show_viewport and not first_modifier.show_render
    assert second_modifier.show_viewport and second_modifier.show_render
    first_modifier.show_viewport = True
    first_modifier.show_render = True
    print("SLOT_SAVE_RELOAD_TEST_PASS")
    return target, source, second_source


def check_slot_rendering(addon, target, source, second_source, first_slot, second_slot):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.render.resolution_x = 128
    scene.render.resolution_y = 96
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"
    scene.world = None
    camera_data = bpy.data.cameras.new("Slot Test Camera")
    camera = bpy.data.objects.new("Slot Test Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0.0, -20.0, 3.0)
    camera.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = 14.0
    scene.camera = camera
    for obj, color in ((source, (1.0, 0.0, 0.0, 1.0)), (second_source, (0.0, 1.0, 0.0, 1.0))):
        material = bpy.data.materials.new(f"{obj.name} Render Test")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        emission = nodes.new("ShaderNodeEmission")
        emission.inputs["Color"].default_value = color
        output = nodes.new("ShaderNodeOutputMaterial")
        material.node_tree.links.new(emission.outputs[0], output.inputs["Surface"])
        obj.data.materials.clear()
        obj.data.materials.append(material)
        obj.scale = (10.0, 1.0, 1.0)
        obj.hide_render = True
    for slot in (first_slot, second_slot):
        slot.rotation_min = (0.0, 0.0, 0.0)
        slot.rotation_max = (0.0, 0.0, 0.0)
        slot.scale_min = 1.0
        slot.scale_max = 1.0
        slot.viewport_percentage = 0.0
        slot.realize_instances = False
    first_modifier = addon._find_scatter_modifier(target, first_slot)
    second_modifier = addon._find_scatter_modifier(target, second_slot)
    assert evaluated_instance_count(target) == 0
    for engine in ("CYCLES", "BLENDER_EEVEE_NEXT"):
        scene.render.engine = engine
        both = render_source_pixels()
        assert both[0] > 0 and both[1] > 0, (engine, both)
        first_modifier.show_render = False
        second_only = render_source_pixels()
        assert second_only[0] == 0 and second_only[1] > 0, (engine, second_only)
        first_modifier.show_render = True
        second_modifier.show_render = False
        first_only = render_source_pixels()
        assert first_only[0] > 0 and first_only[1] == 0, (engine, first_only)
        second_modifier.show_render = True
        print(f"SLOT_RENDER_TEST_PASS engine={engine} both={both} first={first_only} second={second_only}")
    for slot in (first_slot, second_slot):
        slot.viewport_percentage = 100.0


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon = load_addon()
    addon.register()
    assert addon._depsgraph_reference_changed in bpy.app.handlers.depsgraph_update_post
    assert addon._file_reference_changed in bpy.app.handlers.load_post
    assert addon._file_reference_changed in bpy.app.handlers.save_post

    initial_object_count = len(bpy.data.objects)

    scene_collection = bpy.context.scene.collection
    target = create_mesh_object(
        "Scatter Target",
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)),
        ((0, 1, 2, 3),),
        scene_collection,
    )
    source = create_mesh_object(
        "Grass Source",
        ((-0.05, 0.0, 0.0), (0.05, 0.0, 0.0), (0.0, 0.0, 0.5)),
        ((0, 1, 2),),
        scene_collection,
    )
    assert len(bpy.data.objects) == initial_object_count + 2
    addon._depsgraph_reference_changed(bpy.context.scene, bpy.context.evaluated_depsgraph_get())

    target.select_set(True)
    source.select_set(False)
    bpy.context.view_layer.objects.active = target

    settings = target.easy_mesh_scatter
    assert bpy.ops.easy_scatter.refresh_references() == {"FINISHED"}
    settings.source_object = source
    settings.density = 50.0
    settings.seed = 17
    settings.scale_min = 0.6
    settings.scale_max = 1.4
    settings.rotation_min = (-0.1, -0.2, 0.0)
    settings.rotation_max = (0.1, 0.2, math.tau)

    legacy_group = bpy.data.node_groups.new("Legacy eka-particleScatter", "GeometryNodeTree")
    addon._build_node_group(legacy_group)
    legacy_group[addon.NODE_GROUP_TAG] = 1
    legacy_modifier = target.modifiers.new(addon.MODIFIER_NAME, "NODES")
    legacy_modifier.node_group = legacy_group
    settings.density = 51.0
    assert "Upgrade Scatter" in settings.sync_error

    first_slot = addon._ensure_first_slot(target)
    assert first_slot.name == "Scatter Slot 1"
    assert (
        addon._find_scatter_modifier(target, first_slot) == legacy_modifier
    ), (
        first_slot.slot_id,
        legacy_modifier.get("easy_mesh_scatter_slot"),
        first_slot.modifier_name,
        legacy_modifier.name,
    )
    assert len(target.easy_mesh_scatter_slots) == 1
    assert first_slot.source_object == source
    settings = first_slot

    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    modifier = addon._find_scatter_modifier(target, first_slot)
    assert modifier is not None
    assert modifier == legacy_modifier
    assert modifier.node_group.get(addon.NODE_GROUP_TAG) == addon.NODE_GROUP_VERSION
    assert len([item for item in target.modifiers if addon._is_scatter_node_group(item.node_group)]) == 1
    assert first_slot.sync_error == ""
    assert modifier.show_viewport and modifier.show_render
    assert modifier.show_in_editmode
    assert modifier_input(addon, modifier, "Instance Object") == source
    assert modifier_input(addon, modifier, "Density") == 51.0
    assert modifier_input(addon, modifier, "Viewport Scale") == 1.0
    assert modifier_input(addon, modifier, "Minimum Distance") == 0.0
    assert modifier_input(addon, modifier, "Surface Offset") == 0.0
    assert modifier_input(addon, modifier, "Seed") == 17
    assert bpy.ops.easy_scatter.next_seed() == {"FINISHED"}
    assert settings.seed == 18
    assert modifier_input(addon, modifier, "Seed") == 18

    expected_node_types = {
        "GeometryNodeCollectionInfo",
        "GeometryNodeDeleteGeometry",
        "GeometryNodeDistributePointsOnFaces",
        "GeometryNodeInputIndex",
        "GeometryNodeInputNamedAttribute",
        "GeometryNodeInputNormal",
        "GeometryNodeInstanceOnPoints",
        "GeometryNodeIsViewport",
        "GeometryNodeObjectInfo",
        "GeometryNodeRealizeInstances",
        "GeometryNodeRotateInstances",
        "GeometryNodeSetMaterial",
        "GeometryNodeSetPosition",
        "GeometryNodeStoreNamedAttribute",
    }
    actual_node_types = {node.bl_idname for node in modifier.node_group.nodes}
    assert expected_node_types <= actual_node_types

    settings.density = 75.0
    settings.seed = 29
    assert modifier_input(addon, modifier, "Density") == 75.0
    assert modifier_input(addon, modifier, "Seed") == 29

    settings.use_mask = True
    settings.realize_instances = True
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    mask = target.vertex_groups.get(settings.mask_name)
    assert mask is not None
    assert target.mode == "OBJECT"
    assert bpy.ops.easy_scatter.toggle_mask_paint() == {"FINISHED"}
    assert target.mode == "WEIGHT_PAINT"
    assert bpy.ops.easy_scatter.toggle_mask_paint() == {"FINISHED"}
    assert target.mode == "OBJECT"

    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    assert target.mode == "EDIT"
    bpy.ops.mesh.select_all(action="SELECT")
    assert bpy.ops.easy_scatter.assign_mask_weight(weight=0.0) == {"FINISHED"}
    assert target.mode == "EDIT"
    assert any(
        area.spaces.active.overlay.show_weight
        for area in bpy.context.screen.areas
        if area.type == "VIEW_3D"
    )
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    assert target.mode == "OBJECT"
    blue_mask_count = evaluated_vertex_count(target)
    assert blue_mask_count == 4, blue_mask_count

    settings.mask_edit_weight = 0.5
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    bpy.ops.mesh.select_all(action="SELECT")
    assert bpy.ops.easy_scatter.assign_mask_weight() == {"FINISHED"}
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    mid_mask_count = evaluated_vertex_count(target)

    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    bpy.ops.mesh.select_all(action="SELECT")
    assert bpy.ops.easy_scatter.assign_mask_weight(weight=1.0) == {"FINISHED"}
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    red_mask_count = evaluated_vertex_count(target)
    assert blue_mask_count < mid_mask_count < red_mask_count, (
        blue_mask_count,
        mid_mask_count,
        red_mask_count,
    )
    assert all(abs(mask.weight(index) - 1.0) < 1e-6 for index in range(4))

    settings.viewport_percentage = 0.0
    viewport_zero_count = evaluated_vertex_count(target)
    assert viewport_zero_count == 4, viewport_zero_count
    settings.viewport_percentage = 100.0

    settings.minimum_distance = 0.4
    spaced_count = evaluated_vertex_count(target)
    assert 4 < spaced_count < red_mask_count, (spaced_count, red_mask_count)
    settings.minimum_distance = 0.0

    settings.keep_surface = False
    settings.surface_offset = 1.0
    assert evaluated_minimum_z(target) > 0.75
    settings.surface_offset = -1.0
    assert evaluated_minimum_z(target) < -0.75
    settings.surface_offset = 0.0
    settings.keep_surface = True

    referenced_surface = create_mesh_object(
        "Referenced Scatter Surface",
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)),
        ((0, 1, 2, 3),),
        scene_collection,
    )
    referenced_surface.location = (5.0, 0.0, 2.0)
    existing_density_mask = referenced_surface.vertex_groups.new(name="Existing Density Mask")
    settings.target_object = referenced_surface
    assert settings.keep_surface is False
    assert settings.mask_name == existing_density_mask.name
    settings.use_mask = False
    assert modifier_input(addon, modifier, "Target Object") == referenced_surface
    assert modifier_input(addon, modifier, "Use Target Object") is True
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    referenced_evaluated = target.evaluated_get(depsgraph)
    referenced_mesh = referenced_evaluated.to_mesh(
        preserve_all_data_layers=True,
        depsgraph=depsgraph,
    )
    try:
        assert len(referenced_mesh.vertices) > 0
        assert min(vertex.co.x for vertex in referenced_mesh.vertices) > 3.5
        assert max(vertex.co.x for vertex in referenced_mesh.vertices) < 6.5
        assert min(vertex.co.z for vertex in referenced_mesh.vertices) > 1.5
    finally:
        referenced_evaluated.to_mesh_clear()

    settings.use_mask = True
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    assert referenced_surface.vertex_groups.get(settings.mask_name) == existing_density_mask
    assert bpy.ops.easy_scatter.toggle_mask_paint() == {"FINISHED"}
    assert referenced_surface.mode == "WEIGHT_PAINT"
    assert bpy.context.object == referenced_surface
    assert referenced_surface.easy_mesh_scatter.mask_name == existing_density_mask.name
    assert bpy.ops.easy_scatter.toggle_mask_paint() == {"FINISHED"}
    assert referenced_surface.mode == "OBJECT"
    assert bpy.context.object == target
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    assert referenced_surface.mode == "EDIT"
    assert bpy.context.object == referenced_surface
    bpy.ops.mesh.select_all(action="SELECT")
    assert bpy.ops.easy_scatter.assign_mask_weight(weight=0.25) == {"FINISHED"}
    assert bpy.ops.easy_scatter.toggle_mask_edit() == {"FINISHED"}
    assert referenced_surface.mode == "OBJECT"
    assert bpy.context.object == target
    assert all(
        abs(existing_density_mask.weight(index) - 0.25) < 1e-6
        for index in range(4)
    )

    settings.use_point_limit = True
    settings.point_limit = 7
    settings.preview_mask = True
    assert settings.estimated_points == 300
    assert settings.estimated_surface_area == 4.0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated_with_preview = target.evaluated_get(depsgraph)
    preview_mesh = evaluated_with_preview.to_mesh(
        preserve_all_data_layers=True,
        depsgraph=depsgraph,
    )
    try:
        assert len(preview_mesh.vertices) == 25, len(preview_mesh.vertices)
        assert addon.PREVIEW_ATTRIBUTE_NAME in preview_mesh.attributes
        assert addon.PREVIEW_MATERIAL_NAME in preview_mesh.materials
        assert modifier_input(addon, modifier, "Use Point Limit") is True
        assert modifier_input(addon, modifier, "Point Limit") == 7
        assert modifier_input(addon, modifier, "Preview Density Mask") is True
    finally:
        evaluated_with_preview.to_mesh_clear()

    settings.preview_mask = False
    settings.use_point_limit = False
    settings.use_slope_filter = True
    settings.max_slope = math.radians(45.0)
    referenced_surface.rotation_euler.y = math.pi / 2.0
    depsgraph.update()
    assert evaluated_vertex_count(target) == 0
    referenced_surface.rotation_euler.y = 0.0
    depsgraph.update()
    assert evaluated_vertex_count(target) > 0
    settings.use_slope_filter = False
    settings.max_slope = math.pi / 2.0
    settings.use_mask = False

    settings.source_object = referenced_surface
    try:
        bpy.ops.easy_scatter.add_or_update()
    except RuntimeError as error:
        assert "target surface cannot scatter themselves" in str(error)
    else:
        raise AssertionError("A target surface must not be used as its own source")
    settings.source_object = source
    settings.target_object = None
    settings.use_mask = False
    settings.keep_surface = True

    source_collection = bpy.data.collections.new("Scatter Sources")
    scene_collection.children.link(source_collection)
    second_source = create_mesh_object(
        "Second Grass Source",
        ((-0.04, 0.0, 0.0), (0.04, 0.0, 0.0), (0.0, 0.0, 0.35)),
        ((0, 1, 2),),
        source_collection,
    )
    assert second_source.name in source_collection.objects
    settings.source_type = "COLLECTION"
    settings.source_collection = source_collection
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    assert len([item for item in target.modifiers if addon._is_scatter_node_group(item.node_group)]) == 1
    assert modifier_input(addon, modifier, "Use Collection") is True
    assert modifier_input(addon, modifier, "Instance Collection") == source_collection

    project_objects_before_slot = {obj.name for obj in bpy.data.objects}
    assert bpy.ops.easy_scatter.add_slot() == {"FINISHED"}
    assert {obj.name for obj in bpy.data.objects} == project_objects_before_slot
    assert len(target.easy_mesh_scatter_slots) == 2
    migrated_slot = target.easy_mesh_scatter_slots[0]
    assert addon._find_scatter_modifier(target, migrated_slot) == modifier
    active_slot = addon._active_slot_settings(target)
    active_modifier = addon._find_scatter_modifier(target, active_slot)
    assert active_modifier is not None
    assert migrated_slot.source_collection == source_collection
    assert addon._find_scatter_modifier(target) is None
    slot = addon._active_slot_settings(target)
    slot.name = "Secondary Scatter"
    slot.source_type = "OBJECT"
    slot.source_object = source
    slot.density = 25.0
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    assert len([item for item in target.modifiers if addon._is_scatter_node_group(item.node_group)]) == 2
    slot_modifier = addon._find_scatter_modifier(target, slot)
    assert slot_modifier is not None
    assert modifier_input(addon, slot_modifier, "Density") == 25.0
    assert modifier_input(addon, slot_modifier, "Instance Object") == source
    assert bpy.ops.easy_scatter.remove_slot() == {"FINISHED"}
    assert len(target.easy_mesh_scatter_slots) == 1
    assert project_objects_before_slot == {obj.name for obj in bpy.data.objects}
    assert len([item for item in target.modifiers if addon._is_scatter_node_group(item.node_group)]) == 1

    assert bpy.ops.easy_scatter.remove() == {"FINISHED"}
    assert addon._find_scatter_modifier(target) is None
    assert bpy.ops.easy_scatter.remove_slot() == {"FINISHED"}

    for index, slot_source in enumerate((source, second_source)):
        if index == 1:
            assert bpy.ops.easy_scatter.add_slot() == {"FINISHED"}
        active_slot = addon._active_slot_settings(target)
        active_slot.target_object = referenced_surface
        active_slot.source_type = "OBJECT"
        active_slot.source_object = slot_source
        active_slot.use_mask = False
        active_slot.preview_mask = False
        active_slot.density = 50.0
        active_slot.use_point_limit = True
        active_slot.point_limit = 7
        active_slot.realize_instances = True
        active_slot.keep_surface = False
        assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}

    first_slot, second_slot = target.easy_mesh_scatter_slots
    first_modifier = addon._find_scatter_modifier(target, first_slot)
    second_modifier = addon._find_scatter_modifier(target, second_slot)
    assert first_modifier != second_modifier
    other_surface = create_mesh_object(
        "Second Slot Surface",
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)),
        ((0, 1, 2, 3),),
        scene_collection,
    )
    other_surface.location = (-5.0, 0.0, 3.0)
    second_slot.target_object = other_surface
    assert modifier_input(addon, first_modifier, "Instance Object") == source
    assert modifier_input(addon, second_modifier, "Instance Object") == second_source
    assert modifier_input(addon, first_modifier, "Target Object") == referenced_surface
    assert modifier_input(addon, second_modifier, "Target Object") == other_surface
    assert evaluated_vertex_count(target) == 42
    target.easy_mesh_scatter_active_slot = 0
    first_slot.density = 0.0
    assert evaluated_vertex_count(target) == 21
    assert modifier_input(addon, second_modifier, "Density") == 50.0
    first_slot.density = 50.0
    target.easy_mesh_scatter_active_slot = 1
    second_slot.density = 0.0
    assert evaluated_vertex_count(target) == 21
    second_slot.density = 50.0

    # Sampling the host must ignore earlier realized scatter geometry.
    first_slot.target_object = None
    second_slot.target_object = None
    first_slot.use_point_limit = False
    second_slot.use_point_limit = False
    first_slot.density = 10.0
    second_slot.density = 10.0
    both_count = evaluated_vertex_count(target)
    first_slot.density = 0.0
    second_only_count = evaluated_vertex_count(target)
    first_slot.density = 10.0
    second_slot.density = 0.0
    first_only_count = evaluated_vertex_count(target)
    second_slot.density = 10.0
    assert both_count == first_only_count + second_only_count
    assert first_only_count > 0 and second_only_count > 0
    first_slot.keep_surface = True
    assert evaluated_vertex_count(target) == both_count + 4
    first_slot.keep_surface = False
    first_slot.use_point_limit = True
    second_slot.use_point_limit = True
    first_slot.density = 50.0
    second_slot.density = 50.0
    assert evaluated_vertex_count(target) == 42

    second_modifier.show_viewport = False
    assert evaluated_vertex_count(target) == 21
    second_modifier.show_viewport = True
    first_modifier.show_viewport = False
    assert evaluated_vertex_count(target) == 21
    first_modifier.show_viewport = True
    assert evaluated_vertex_count(target) == 42

    first_slot.target_object = referenced_surface
    second_slot.density = 0.0
    first_slot.rotation_min = (0.0, 0.0, 0.0)
    first_slot.rotation_max = (0.0, 0.0, 0.0)
    source.scale = (1.0, 1.0, 3.0)
    for multiplier in (1.0, 2.0, 0.5):
        first_slot.scale_min = multiplier
        first_slot.scale_max = multiplier
        height = evaluated_height(target)
        assert abs(height - 1.5 * multiplier) < 1e-5, (multiplier, height)
    target.scale = (2.0, 1.0, 3.0)
    height = evaluated_height(target)
    assert abs(height - 0.75) < 1e-5, ("scaled host", height)
    target.scale = (1.0, 1.0, 1.0)
    source.scale = (1.0, 1.0, 1.0)
    second_source.scale = (1.0, 1.0, 2.0)
    second_source.location = (10.0, 2.0, 7.0)
    second_source.rotation_euler = (0.4, 0.2, 0.6)
    first_slot.source_type = "COLLECTION"
    first_slot.source_collection = source_collection
    for multiplier in (1.0, 2.0, 0.5):
        first_slot.scale_min = multiplier
        first_slot.scale_max = multiplier
        height = evaluated_height(target)
        assert abs(height - 0.7 * multiplier) < 1e-5, ("collection", multiplier, height)
    second_source.scale = (1.0, 1.0, 1.0)
    second_source.location = (0.0, 0.0, 0.0)
    second_source.rotation_euler = (0.0, 0.0, 0.0)
    first_slot.source_type = "OBJECT"
    first_slot.target_object = None
    first_slot.scale_min = 0.6
    first_slot.scale_max = 1.4
    second_slot.density = 50.0

    target.easy_mesh_scatter_active_slot = 0
    first_modifier.show_viewport = False
    first_modifier.show_render = False
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    assert not first_modifier.show_viewport and not first_modifier.show_render
    assert second_modifier.show_viewport and second_modifier.show_render
    first_modifier.show_viewport = True
    first_modifier.show_render = True
    target.easy_mesh_scatter_active_slot = 1

    first_slot.realize_instances = False
    second_slot.realize_instances = False
    assert evaluated_instance_count(target) == 14
    second_modifier.show_viewport = False
    assert evaluated_instance_count(target) == 7
    assert evaluated_vertex_count(target) == 0
    second_modifier.show_viewport = True
    assert evaluated_instance_count(target) == 14
    first_slot.density = 0.0
    assert evaluated_instance_count(target) == 7
    first_slot.density = 50.0
    second_slot.density = 0.0
    assert evaluated_instance_count(target) == 7
    second_slot.density = 50.0
    first_slot.target_object = referenced_surface
    second_slot.target_object = other_surface
    target, source, second_source = check_slot_persistence(addon, target, source, second_source)
    scene_collection = bpy.context.scene.collection
    first_slot, second_slot = target.easy_mesh_scatter_slots
    check_slot_rendering(addon, target, source, second_source, first_slot, second_slot)
    first_slot.realize_instances = True
    second_slot.realize_instances = True
    assert bpy.ops.easy_scatter.remove_slot() == {"FINISHED"}
    assert evaluated_vertex_count(target) == 21
    assert bpy.ops.easy_scatter.remove_slot() == {"FINISHED"}
    assert evaluated_vertex_count(target) == 4

    failure_target = create_mesh_object(
        "Failure Target",
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)),
        ((0, 1, 2, 3),),
        scene_collection,
    )
    target.select_set(False)
    failure_target.select_set(True)
    bpy.context.view_layer.objects.active = failure_target
    failure_target.easy_mesh_scatter.source_object = source
    original_ensure_node_group = addon._ensure_node_group

    def fail_node_group_creation():
        raise RuntimeError("synthetic graph failure")

    addon._ensure_node_group = fail_node_group_creation
    try:
        try:
            result = bpy.ops.easy_scatter.add_or_update()
        except RuntimeError as error:
            assert "synthetic graph failure" in str(error)
        else:
            assert result == {"CANCELLED"}
    finally:
        addon._ensure_node_group = original_ensure_node_group
    assert addon._find_scatter_modifier(failure_target) is None
    assert "synthetic graph failure" in addon._active_slot_settings(failure_target).sync_error

    addon.unregister()
    assert not hasattr(bpy.types.Object, "easy_mesh_scatter")
    assert addon._depsgraph_reference_changed not in bpy.app.handlers.depsgraph_update_post
    assert addon._file_reference_changed not in bpy.app.handlers.load_post
    assert addon._file_reference_changed not in bpy.app.handlers.save_post

    print(
        "EASY_MESH_SCATTER_SMOKE_TEST_PASS "
        f"blue={blue_mask_count} mid={mid_mask_count} red={red_mask_count} "
        f"spaced={spaced_count}"
    )


if __name__ == "__main__":
    main()