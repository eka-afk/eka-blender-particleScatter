import sys
from pathlib import Path

import bpy
sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_smoke_test import load_addon


def instance_positions(target):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    return [
        instance.matrix_world.translation.copy()
        for instance in depsgraph.object_instances
        if instance.is_instance and instance.parent.original == target
    ]


def setup_scatter(addon, target, source):
    bpy.context.view_layer.objects.active = target
    settings = target.easy_mesh_scatter
    settings.source_object = source
    settings.density = 80.0
    settings.seed = 42
    settings.scale_min = settings.scale_max = 1.0
    settings.rotation_min = settings.rotation_max = (0.0, 0.0, 0.0)
    assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
    return settings


def check_coverage(target, positions):
    inverse = target.matrix_world.inverted()
    local = [inverse @ position for position in positions]
    assert len(local) >= 20, (target.name, len(local))
    if target.name in {"Plane"}:
        for axis in range(2):
            assert min(point[axis] for point in local) < -0.8, (target.name, axis, "min")
            assert max(point[axis] for point in local) > 0.8, (target.name, axis, "max")
    assert all(
        any(point.x * x > 0.3 and point.y * y > 0.3 for point in local)
        for x in (-1, 1) for y in (-1, 1)
    ), target.name
    if target.name == "Sphere":
        assert min(point.z for point in local) < -0.8, "Missing sphere underside"
        assert max(point.z for point in local) > 0.8, "Missing sphere top"
    if target.name == "Cube":
        for axis in range(3):
            for sign in (-1, 1):
                assert any(abs(point[axis] - sign) < 1e-4 for point in local), (
                    "Missing cube face", axis, sign
                )
    print(f"SURFACE_COVERAGE_PASS object={target.name} count={len(local)}")


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon = load_addon()
    addon.register()
    bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.05, radius2=0, depth=0.2)
    source = bpy.context.object
    for vertex in source.data.vertices:
        vertex.co.z += 0.1
    source.name = "Coverage Source"
    source.location = (0, 0, -20)
    creators = (
        ("Plane", bpy.ops.mesh.primitive_plane_add, {}),
        ("Circle", bpy.ops.mesh.primitive_circle_add, {"vertices": 64, "fill_type": "NGON"}),
        ("Sphere", bpy.ops.mesh.primitive_uv_sphere_add, {"segments": 32, "ring_count": 16}),
        ("Cube", bpy.ops.mesh.primitive_cube_add, {}),
    )
    for name, create, options in creators:
        create(**options)
        target = bpy.context.object
        target.name = name
        target.scale = (5, 3, 2)
        target.location = (2, -3, 1)
        settings = setup_scatter(addon, target, source)
        check_coverage(target, instance_positions(target))
        assert bpy.ops.easy_scatter.add_slot() == {"FINISHED"}
        second = target.easy_mesh_scatter_slots[target.easy_mesh_scatter_active_slot]
        second.target_object = None
        second.source_object = source
        second.density = 40.0
        second.seed = 73
        second.scale_min = second.scale_max = 0.7
        second.minimum_distance = 0.0
        second.use_mask = False
        second.use_slope_filter = False
        second.use_point_limit = False
        assert bpy.ops.easy_scatter.add_or_update() == {"FINISHED"}
        positions = instance_positions(target)
        assert len(positions) >= 100, (target.name, "two slots", len(positions))
        check_coverage(target, positions)
        assert positions == instance_positions(target), "Seed must be repeatable"
        bpy.ops.mesh.primitive_plane_add()
        host = bpy.context.object
        host.name = "External Scatter Host"
        host.location = (-4, 2, -1)
        host.scale = (3, 2, 4)
        host_settings = setup_scatter(addon, host, source)
        host_settings.target_object = target
        host_settings.use_point_limit = True
        host_settings.point_limit = 200
        # Avoid a dependency on the target's own scatter output.
        target.modifiers.clear()
        positions = instance_positions(host)
        assert len(positions) > 0, (target.name, "external host", len(positions))
        bpy.data.objects.remove(host, do_unlink=True)
        bpy.data.objects.remove(target, do_unlink=True)
    addon.unregister()


if __name__ == "__main__":
    main()
