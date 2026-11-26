import math
import uuid

import bmesh
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty
from bpy.props import CollectionProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup, UIList


MODIFIER_NAME = "eka-particleScatter"
NODE_GROUP_NAME = "eka-particleScatter"
NODE_GROUP_TAG = "easy_mesh_scatter_node_group"
NODE_GROUP_VERSION = 10
GENERATED_ATTRIBUTE_NAME = "eka-particleScatter-generated"
DEFAULT_MASK_NAME = "Scatter Mask"
PREVIEW_ATTRIBUTE_NAME = "eka-particleScatter-density-preview"
PREVIEW_MATERIAL_NAME = "eka-particleScatter Density Preview"
PREVIEW_MATERIAL_TAG = "easy_mesh_scatter_preview_material"
_reference_counts = None


def _available_blend_data(context=None):
    if context is not None:
        try:
            candidate = context.blend_data
            if hasattr(candidate, "objects") and hasattr(candidate, "collections"):
                return candidate
        except (AttributeError, RuntimeError):
            pass

    try:
        candidate = bpy.data
        if hasattr(candidate, "objects") and hasattr(candidate, "collections"):
            return candidate
    except (AttributeError, RuntimeError):
        pass
    return None


def _active_socket(sockets, *names):
    candidates = [socket for socket in sockets if socket.name in names]
    for socket in candidates:
        if socket.enabled and not socket.hide:
            return socket
    if candidates:
        return candidates[0]
    raise RuntimeError(f"Could not find node socket: {', '.join(names)}")


def _new_node(nodes, node_type, label, location):
    node = nodes.new(node_type)
    node.label = label
    node.name = label
    node.location = location
    return node


def _new_interface_socket(
    node_group,
    name,
    in_out,
    socket_type,
    *,
    default=None,
    minimum=None,
    maximum=None,
    subtype=None,
    description="",
):
    socket = node_group.interface.new_socket(
        name=name,
        in_out=in_out,
        socket_type=socket_type,
    )
    if default is not None and hasattr(socket, "default_value"):
        socket.default_value = default
    if minimum is not None and hasattr(socket, "min_value"):
        socket.min_value = minimum
    if maximum is not None and hasattr(socket, "max_value"):
        socket.max_value = maximum
    if subtype is not None and hasattr(socket, "subtype"):
        socket.subtype = subtype
    if description:
        socket.description = description
    if in_out == "INPUT" and socket_type != "NodeSocketGeometry":
        if hasattr(socket, "force_non_field"):
            socket.force_non_field = True
    return socket


def _build_node_group(node_group):
    node_group.nodes.clear()
    node_group.interface.clear()
    node_group.description = "Render-ready surface scattering with a vertex-group mask"
    if hasattr(node_group, "is_modifier"):
        node_group.is_modifier = True

    _new_interface_socket(node_group, "Geometry", "INPUT", "NodeSocketGeometry")
    _new_interface_socket(node_group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    _new_interface_socket(node_group, "Scatter Slot ID", "INPUT", "NodeSocketString", default="")
    _new_interface_socket(node_group, "Target Object", "INPUT", "NodeSocketObject")
    _new_interface_socket(node_group, "Use Target Object", "INPUT", "NodeSocketBool", default=False)
    _new_interface_socket(
        node_group,
        "Density Preview Material",
        "INPUT",
        "NodeSocketMaterial",
    )
    _new_interface_socket(
        node_group,
        "Preview Density Mask",
        "INPUT",
        "NodeSocketBool",
        default=False,
    )
    _new_interface_socket(node_group, "Instance Object", "INPUT", "NodeSocketObject")
    _new_interface_socket(node_group, "Instance Collection", "INPUT", "NodeSocketCollection")
    _new_interface_socket(node_group, "Use Collection", "INPUT", "NodeSocketBool", default=False)
    _new_interface_socket(
        node_group,
        "Density",
        "INPUT",
        "NodeSocketFloat",
        default=10.0,
        minimum=0.0,
        maximum=1000000.0,
        description="Average number of points per square meter",
    )
    _new_interface_socket(
        node_group,
        "Viewport Scale",
        "INPUT",
        "NodeSocketFloat",
        default=1.0,
        minimum=0.0,
        maximum=1.0,
        subtype="FACTOR",
        description="Fraction of render density shown in the viewport",
    )
    _new_interface_socket(
        node_group,
        "Minimum Distance",
        "INPUT",
        "NodeSocketFloat",
        default=0.0,
        minimum=0.0,
        maximum=1000.0,
        subtype="DISTANCE",
        description="Minimum spacing between scattered points; zero allows natural clumping",
    )
    _new_interface_socket(
        node_group,
        "Seed",
        "INPUT",
        "NodeSocketInt",
        default=0,
        minimum=0,
        maximum=1000000,
    )
    _new_interface_socket(
        node_group,
        "Scale Min",
        "INPUT",
        "NodeSocketFloat",
        default=0.8,
        minimum=0.001,
        maximum=1000.0,
    )
    _new_interface_socket(
        node_group,
        "Scale Max",
        "INPUT",
        "NodeSocketFloat",
        default=1.2,
        minimum=0.001,
        maximum=1000.0,
    )
    _new_interface_socket(
        node_group,
        "Rotation Min",
        "INPUT",
        "NodeSocketVector",
        default=(0.0, 0.0, 0.0),
        minimum=-math.tau,
        maximum=math.tau,
        subtype="EULER",
    )
    _new_interface_socket(
        node_group,
        "Rotation Max",
        "INPUT",
        "NodeSocketVector",
        default=(0.0, 0.0, math.tau),
        minimum=-math.tau,
        maximum=math.tau,
        subtype="EULER",
    )
    _new_interface_socket(
        node_group,
        "Surface Offset",
        "INPUT",
        "NodeSocketFloat",
        default=0.0,
        minimum=-1000.0,
        maximum=1000.0,
        subtype="DISTANCE",
        description="Move points along the target surface normal",
    )
    _new_interface_socket(node_group, "Use Mask", "INPUT", "NodeSocketBool", default=False)
    _new_interface_socket(
        node_group,
        "Mask Name",
        "INPUT",
        "NodeSocketString",
        default=DEFAULT_MASK_NAME,
    )
    _new_interface_socket(node_group, "Invert Mask", "INPUT", "NodeSocketBool", default=False)
    _new_interface_socket(
        node_group,
        "Use Slope Filter",
        "INPUT",
        "NodeSocketBool",
        default=False,
    )
    _new_interface_socket(
        node_group,
        "Maximum Slope",
        "INPUT",
        "NodeSocketFloat",
        default=math.pi / 2.0,
        minimum=0.0,
        maximum=math.pi / 2.0,
        subtype="ANGLE",
        description="Maximum angle from upward-facing for scattered faces",
    )
    _new_interface_socket(
        node_group,
        "Use Point Limit",
        "INPUT",
        "NodeSocketBool",
        default=False,
    )
    _new_interface_socket(
        node_group,
        "Point Limit",
        "INPUT",
        "NodeSocketInt",
        default=100000,
        minimum=0,
        maximum=10000000,
        description="Maximum number of scatter points kept after distribution",
    )
    _new_interface_socket(node_group, "Keep Surface", "INPUT", "NodeSocketBool", default=True)
    _new_interface_socket(node_group, "Keep Host Surface", "INPUT", "NodeSocketBool", default=True)
    _new_interface_socket(node_group, "Keep Host Surface Render", "INPUT", "NodeSocketBool", default=True)
    _new_interface_socket(node_group, "Realize Instances", "INPUT", "NodeSocketBool", default=False)

    nodes = node_group.nodes
    links = node_group.links

    group_input = _new_node(nodes, "NodeGroupInput", "Scatter Controls", (-1100, 120))
    group_output = _new_node(nodes, "NodeGroupOutput", "Scatter Output", (1180, 120))
    group_output.is_active_output = True

    components = _new_node(nodes, "GeometryNodeSeparateComponents", "Incoming Components", (-1640, 240))
    links.new(
        _active_socket(group_input.outputs, "Geometry"),
        _active_socket(components.inputs, "Geometry"),
    )
    generated = _new_node(nodes, "GeometryNodeInputNamedAttribute", "Previous Scatter Tag", (-1640, -80))
    generated.data_type = "BOOLEAN"
    _active_socket(generated.inputs, "Name").default_value = GENERATED_ATTRIBUTE_NAME
    separate = _new_node(nodes, "GeometryNodeSeparateGeometry", "Host and Previous Scatter", (-1380, 240))
    separate.domain = "POINT"
    links.new(
        _active_socket(components.outputs, "Mesh"),
        _active_socket(separate.inputs, "Geometry"),
    )
    links.new(
        _active_socket(generated.outputs, "Attribute"),
        _active_socket(separate.inputs, "Selection"),
    )

    target_info = _new_node(nodes, "GeometryNodeObjectInfo", "Target Surface", (-1100, 300))
    if hasattr(target_info, "transform_space"):
        target_info.transform_space = "RELATIVE"
    links.new(
        _active_socket(group_input.outputs, "Target Object"),
        _active_socket(target_info.inputs, "Object"),
    )
    _active_socket(target_info.inputs, "As Instance").default_value = False

    target_switch = _new_node(nodes, "GeometryNodeSwitch", "Choose Target Surface", (-780, 240))
    target_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Use Target Object"),
        _active_socket(target_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(separate.outputs, "Inverted"),
        _active_socket(target_switch.inputs, "False"),
    )
    links.new(
        _active_socket(target_info.outputs, "Geometry"),
        _active_socket(target_switch.inputs, "True"),
    )

    object_info = _new_node(nodes, "GeometryNodeObjectInfo", "Object Source", (-1100, 520))
    if hasattr(object_info, "transform_space"):
        object_info.transform_space = "ORIGINAL"
    links.new(
        _active_socket(group_input.outputs, "Instance Object"),
        _active_socket(object_info.inputs, "Object"),
    )
    _active_socket(object_info.inputs, "As Instance").default_value = True

    object_scale = _new_node(nodes, "GeometryNodeScaleInstances", "Source Object Scale", (-880, 520))
    links.new(
        _active_socket(object_info.outputs, "Geometry"),
        _active_socket(object_scale.inputs, "Instances"),
    )
    links.new(
        _active_socket(object_info.outputs, "Scale"),
        _active_socket(object_scale.inputs, "Scale"),
    )

    collection_info = _new_node(nodes, "GeometryNodeCollectionInfo", "Collection Source", (-1100, 760))
    if hasattr(collection_info, "transform_space"):
        collection_info.transform_space = "ORIGINAL"
    links.new(
        _active_socket(group_input.outputs, "Instance Collection"),
        _active_socket(collection_info.inputs, "Collection"),
    )
    _active_socket(collection_info.inputs, "Separate Children").default_value = True
    _active_socket(collection_info.inputs, "Reset Children").default_value = False

    child_position = _new_node(nodes, "GeometryNodeInputPosition", "Child Position", (-1500, 980))
    negate_position = _new_node(nodes, "ShaderNodeVectorMath", "Reset Child Position", (-1300, 980))
    negate_position.operation = "SCALE"
    _active_socket(negate_position.inputs, "Scale").default_value = -1.0
    links.new(
        _active_socket(child_position.outputs, "Position"),
        _active_socket(negate_position.inputs, "Vector"),
    )
    centered_children = _new_node(
        nodes, "GeometryNodeTranslateInstances", "Center Collection Children", (-880, 980)
    )
    _active_socket(centered_children.inputs, "Local Space").default_value = False
    links.new(
        _active_socket(collection_info.outputs, "Instances"),
        _active_socket(centered_children.inputs, "Instances"),
    )
    links.new(
        _active_socket(negate_position.outputs, "Vector"),
        _active_socket(centered_children.inputs, "Translation"),
    )
    child_rotation = _new_node(
        nodes, "GeometryNodeInputInstanceRotation", "Child Rotation", (-1500, 1200)
    )
    invert_rotation = _new_node(nodes, "FunctionNodeInvertRotation", "Reset Child Rotation", (-1300, 1200))
    links.new(
        _active_socket(child_rotation.outputs, "Rotation"),
        _active_socket(invert_rotation.inputs, "Rotation"),
    )
    scaled_children = _new_node(
        nodes, "GeometryNodeRotateInstances", "Keep Collection Child Scale", (-660, 980)
    )
    _active_socket(scaled_children.inputs, "Local Space").default_value = False
    links.new(
        _active_socket(centered_children.outputs, "Instances"),
        _active_socket(scaled_children.inputs, "Instances"),
    )
    links.new(
        _active_socket(invert_rotation.outputs, "Rotation"),
        _active_socket(scaled_children.inputs, "Rotation"),
    )

    source_switch = _new_node(nodes, "GeometryNodeSwitch", "Choose Source", (-700, 600))
    source_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Use Collection"),
        _active_socket(source_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(object_scale.outputs, "Instances"),
        _active_socket(source_switch.inputs, "False"),
    )
    links.new(
        _active_socket(scaled_children.outputs, "Instances"),
        _active_socket(source_switch.inputs, "True"),
    )

    named_mask = _new_node(nodes, "GeometryNodeInputNamedAttribute", "Read Painted Mask", (-1100, -460))
    named_mask.data_type = "FLOAT"
    links.new(
        _active_socket(group_input.outputs, "Mask Name"),
        _active_socket(named_mask.inputs, "Name"),
    )

    invert_math = _new_node(nodes, "ShaderNodeMath", "Invert Mask", (-840, -480))
    invert_math.operation = "SUBTRACT"
    _active_socket(invert_math.inputs, "Value").default_value = 1.0
    links.new(
        _active_socket(named_mask.outputs, "Attribute"),
        invert_math.inputs[1],
    )

    invert_switch = _new_node(nodes, "GeometryNodeSwitch", "Mask Direction", (-580, -400))
    invert_switch.input_type = "FLOAT"
    links.new(
        _active_socket(group_input.outputs, "Invert Mask"),
        _active_socket(invert_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(named_mask.outputs, "Attribute"),
        _active_socket(invert_switch.inputs, "False"),
    )
    links.new(
        _active_socket(invert_math.outputs, "Value"),
        _active_socket(invert_switch.inputs, "True"),
    )

    mask_switch = _new_node(nodes, "GeometryNodeSwitch", "Enable Mask", (-320, -300))
    mask_switch.input_type = "FLOAT"
    _active_socket(mask_switch.inputs, "False").default_value = 1.0
    links.new(
        _active_socket(group_input.outputs, "Use Mask"),
        _active_socket(mask_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(invert_switch.outputs, "Output"),
        _active_socket(mask_switch.inputs, "True"),
    )

    target_normal = _new_node(nodes, "GeometryNodeInputNormal", "Target Normal", (-1100, -760))
    normal_up_dot = _new_node(nodes, "ShaderNodeVectorMath", "Normal Up Dot", (-840, -760))
    normal_up_dot.operation = "DOT_PRODUCT"
    normal_up_dot.inputs[1].default_value = (0.0, 0.0, 1.0)
    links.new(
        _active_socket(target_normal.outputs, "Normal"),
        normal_up_dot.inputs[0],
    )

    slope_cosine = _new_node(nodes, "ShaderNodeMath", "Slope Cosine", (-840, -620))
    slope_cosine.operation = "COSINE"
    links.new(
        _active_socket(group_input.outputs, "Maximum Slope"),
        slope_cosine.inputs[0],
    )

    slope_allowed = _new_node(nodes, "ShaderNodeMath", "Allowed by Slope", (-580, -700))
    slope_allowed.operation = "GREATER_THAN"
    links.new(
        _active_socket(normal_up_dot.outputs, "Value"),
        slope_allowed.inputs[0],
    )
    links.new(
        _active_socket(slope_cosine.outputs, "Value"),
        slope_allowed.inputs[1],
    )

    slope_selection = _new_node(nodes, "GeometryNodeSwitch", "Enable Slope Filter", (-320, -700))
    slope_selection.input_type = "BOOLEAN"
    _active_socket(slope_selection.inputs, "False").default_value = True
    links.new(
        _active_socket(group_input.outputs, "Use Slope Filter"),
        _active_socket(slope_selection.inputs, "Switch"),
    )
    links.new(
        _active_socket(slope_allowed.outputs, "Value"),
        _active_socket(slope_selection.inputs, "True"),
    )

    preview_attribute = _new_node(
        nodes,
        "GeometryNodeStoreNamedAttribute",
        "Store Density Preview",
        (-40, -920),
    )
    preview_attribute.data_type = "FLOAT"
    preview_attribute.domain = "POINT"
    _active_socket(preview_attribute.inputs, "Name").default_value = PREVIEW_ATTRIBUTE_NAME
    links.new(
        _active_socket(target_switch.outputs, "Output"),
        _active_socket(preview_attribute.inputs, "Geometry"),
    )
    links.new(
        _active_socket(mask_switch.outputs, "Output"),
        _active_socket(preview_attribute.inputs, "Value"),
    )

    preview_offset = _new_node(nodes, "ShaderNodeVectorMath", "Preview Surface Offset", (200, -920))
    preview_offset.operation = "SCALE"
    links.new(
        _active_socket(target_normal.outputs, "Normal"),
        preview_offset.inputs[0],
    )
    _active_socket(preview_offset.inputs, "Scale").default_value = 0.002

    preview_position = _new_node(nodes, "GeometryNodeSetPosition", "Offset Preview Surface", (420, -920))
    links.new(
        _active_socket(preview_attribute.outputs, "Geometry"),
        _active_socket(preview_position.inputs, "Geometry"),
    )
    links.new(
        _active_socket(preview_offset.outputs, "Vector"),
        _active_socket(preview_position.inputs, "Offset"),
    )

    preview_material = _new_node(nodes, "GeometryNodeSetMaterial", "Color Density Preview", (660, -920))
    links.new(
        _active_socket(preview_position.outputs, "Geometry"),
        _active_socket(preview_material.inputs, "Geometry"),
    )
    links.new(
        _active_socket(group_input.outputs, "Density Preview Material"),
        _active_socket(preview_material.inputs, "Material"),
    )

    preview_switch = _new_node(nodes, "GeometryNodeSwitch", "Enable Density Preview", (900, -920))
    preview_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Preview Density Mask"),
        _active_socket(preview_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(preview_material.outputs, "Geometry"),
        _active_socket(preview_switch.inputs, "True"),
    )

    viewport_density = _new_node(nodes, "ShaderNodeMath", "Viewport Density", (-320, 80))
    viewport_density.operation = "MULTIPLY"
    links.new(
        _active_socket(group_input.outputs, "Density"),
        viewport_density.inputs[0],
    )
    links.new(
        _active_socket(group_input.outputs, "Viewport Scale"),
        viewport_density.inputs[1],
    )

    is_viewport = _new_node(nodes, "GeometryNodeIsViewport", "Viewport Evaluation", (-320, 220))
    density_switch = _new_node(nodes, "GeometryNodeSwitch", "Viewport or Render Density", (-40, 120))
    density_switch.input_type = "FLOAT"
    links.new(
        _active_socket(is_viewport.outputs, "Is Viewport"),
        _active_socket(density_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(group_input.outputs, "Density"),
        _active_socket(density_switch.inputs, "False"),
    )
    links.new(
        _active_socket(viewport_density.outputs, "Value"),
        _active_socket(density_switch.inputs, "True"),
    )

    distribute = _new_node(nodes, "GeometryNodeDistributePointsOnFaces", "Scatter Points", (180, 120))
    distribute.distribute_method = "POISSON"
    links.new(
        _active_socket(target_switch.outputs, "Output"),
        _active_socket(distribute.inputs, "Mesh"),
    )
    links.new(
        _active_socket(group_input.outputs, "Minimum Distance"),
        _active_socket(distribute.inputs, "Distance Min"),
    )
    links.new(
        _active_socket(slope_selection.outputs, "Output"),
        _active_socket(distribute.inputs, "Selection"),
    )
    links.new(
        _active_socket(density_switch.outputs, "Output"),
        _active_socket(distribute.inputs, "Density Max"),
    )
    links.new(
        _active_socket(mask_switch.outputs, "Output"),
        _active_socket(distribute.inputs, "Density Factor", "Density"),
    )
    links.new(
        _active_socket(group_input.outputs, "Seed"),
        _active_socket(distribute.inputs, "Seed"),
    )

    random_scale = _new_node(nodes, "FunctionNodeRandomValue", "Random Uniform Scale", (-300, 700))
    random_scale.data_type = "FLOAT"
    links.new(
        _active_socket(group_input.outputs, "Scale Min"),
        _active_socket(random_scale.inputs, "Min"),
    )
    links.new(
        _active_socket(group_input.outputs, "Scale Max"),
        _active_socket(random_scale.inputs, "Max"),
    )
    links.new(
        _active_socket(group_input.outputs, "Seed"),
        _active_socket(random_scale.inputs, "Seed"),
    )

    combine_scale = _new_node(nodes, "ShaderNodeCombineXYZ", "Uniform XYZ Scale", (-20, 700))
    for axis in ("X", "Y", "Z"):
        links.new(
            _active_socket(random_scale.outputs, "Value"),
            _active_socket(combine_scale.inputs, axis),
        )

    normal_offset = _new_node(nodes, "ShaderNodeVectorMath", "Normal Surface Offset", (180, -180))
    normal_offset.operation = "SCALE"
    links.new(
        _active_socket(distribute.outputs, "Normal"),
        _active_socket(normal_offset.inputs, "Vector"),
    )
    links.new(
        _active_socket(group_input.outputs, "Surface Offset"),
        _active_socket(normal_offset.inputs, "Scale"),
    )

    set_position = _new_node(nodes, "GeometryNodeSetPosition", "Offset Scatter Points", (440, 20))
    links.new(
        _active_socket(distribute.outputs, "Points"),
        _active_socket(set_position.inputs, "Geometry"),
    )
    links.new(
        _active_socket(normal_offset.outputs, "Vector"),
        _active_socket(set_position.inputs, "Offset"),
    )

    point_index = _new_node(nodes, "GeometryNodeInputIndex", "Scatter Point Index", (440, -180))
    last_point_index = _new_node(nodes, "ShaderNodeMath", "Last Kept Point Index", (440, -340))
    last_point_index.operation = "SUBTRACT"
    links.new(
        _active_socket(group_input.outputs, "Point Limit"),
        last_point_index.inputs[0],
    )
    last_point_index.inputs[1].default_value = 1.0

    point_over_limit = _new_node(nodes, "ShaderNodeMath", "Points Over Limit", (700, -180))
    point_over_limit.operation = "GREATER_THAN"
    links.new(
        _active_socket(point_index.outputs, "Index"),
        point_over_limit.inputs[0],
    )
    links.new(
        _active_socket(last_point_index.outputs, "Value"),
        point_over_limit.inputs[1],
    )

    delete_extra_points = _new_node(nodes, "GeometryNodeDeleteGeometry", "Limit Scatter Points", (700, 0))
    delete_extra_points.domain = "POINT"
    delete_extra_points.mode = "ALL"
    limit_order = _new_node(nodes, "FunctionNodeRandomValue", "Random Limit Order", (180, -1100))
    limit_order.data_type = "FLOAT"
    links.new(
        _active_socket(group_input.outputs, "Seed"),
        _active_socket(limit_order.inputs, "Seed"),
    )
    shuffle_points = _new_node(
        nodes, "GeometryNodeSortElements", "Sample Across All Faces", (440, -1100)
    )
    shuffle_points.domain = "POINT"
    links.new(
        _active_socket(set_position.outputs, "Geometry"),
        _active_socket(shuffle_points.inputs, "Geometry"),
    )
    links.new(
        _active_socket(limit_order.outputs, "Value"),
        _active_socket(shuffle_points.inputs, "Sort Weight"),
    )
    links.new(
        _active_socket(shuffle_points.outputs, "Geometry"),
        _active_socket(delete_extra_points.inputs, "Geometry"),
    )
    links.new(
        _active_socket(point_over_limit.outputs, "Value"),
        _active_socket(delete_extra_points.inputs, "Selection"),
    )

    point_limit_switch = _new_node(nodes, "GeometryNodeSwitch", "Enable Point Limit", (920, 40))
    point_limit_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Use Point Limit"),
        _active_socket(point_limit_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(set_position.outputs, "Geometry"),
        _active_socket(point_limit_switch.inputs, "False"),
    )
    links.new(
        _active_socket(delete_extra_points.outputs, "Geometry"),
        _active_socket(point_limit_switch.inputs, "True"),
    )

    instance_points = _new_node(nodes, "GeometryNodeInstanceOnPoints", "Instance on Points", (460, 280))
    links.new(
        _active_socket(point_limit_switch.outputs, "Output"),
        _active_socket(instance_points.inputs, "Points"),
    )
    links.new(
        _active_socket(source_switch.outputs, "Output"),
        _active_socket(instance_points.inputs, "Instance"),
    )
    links.new(
        _active_socket(group_input.outputs, "Use Collection"),
        _active_socket(instance_points.inputs, "Pick Instance"),
    )
    links.new(
        _active_socket(distribute.outputs, "Rotation"),
        _active_socket(instance_points.inputs, "Rotation"),
    )
    links.new(
        _active_socket(combine_scale.outputs, "Vector"),
        _active_socket(instance_points.inputs, "Scale"),
    )

    random_rotation = _new_node(nodes, "FunctionNodeRandomValue", "Random XYZ Rotation", (180, -500))
    random_rotation.data_type = "FLOAT_VECTOR"
    links.new(
        _active_socket(group_input.outputs, "Rotation Min"),
        _active_socket(random_rotation.inputs, "Min"),
    )
    links.new(
        _active_socket(group_input.outputs, "Rotation Max"),
        _active_socket(random_rotation.inputs, "Max"),
    )
    links.new(
        _active_socket(group_input.outputs, "Seed"),
        _active_socket(random_rotation.inputs, "Seed"),
    )

    rotate_instances = _new_node(nodes, "GeometryNodeRotateInstances", "Local Random Rotation", (700, 260))
    links.new(
        _active_socket(instance_points.outputs, "Instances"),
        _active_socket(rotate_instances.inputs, "Instances"),
    )
    links.new(
        _active_socket(random_rotation.outputs, "Value"),
        _active_socket(rotate_instances.inputs, "Rotation"),
    )
    _active_socket(rotate_instances.inputs, "Local Space").default_value = True

    self_object = _new_node(nodes, "GeometryNodeSelfObject", "Scatter Host", (440, 800))
    host_info = _new_node(nodes, "GeometryNodeObjectInfo", "Host Transform", (660, 800))
    host_info.transform_space = "ORIGINAL"
    links.new(
        _active_socket(self_object.outputs, "Self Object"),
        _active_socket(host_info.inputs, "Object"),
    )
    inverse_host_scale = _new_node(nodes, "ShaderNodeVectorMath", "Cancel Host Scale", (880, 800))
    inverse_host_scale.operation = "DIVIDE"
    inverse_host_scale.inputs[0].default_value = (1.0, 1.0, 1.0)
    links.new(_active_socket(host_info.outputs, "Scale"), inverse_host_scale.inputs[1])
    source_size = _new_node(
        nodes, "GeometryNodeScaleInstances", "Source Size in World Space", (1100, 600)
    )
    _active_socket(source_size.inputs, "Local Space").default_value = False
    instance_position = _new_node(
        nodes, "GeometryNodeInputPosition", "Preserve Surface Position", (880, 1000)
    )
    links.new(
        _active_socket(instance_position.outputs, "Position"),
        _active_socket(source_size.inputs, "Center"),
    )
    links.new(
        _active_socket(rotate_instances.outputs, "Instances"),
        _active_socket(source_size.inputs, "Instances"),
    )
    links.new(
        _active_socket(inverse_host_scale.outputs, "Vector"),
        _active_socket(source_size.inputs, "Scale"),
    )

    realize = _new_node(nodes, "GeometryNodeRealizeInstances", "Optional Realize", (700, 20))
    links.new(
        _active_socket(source_size.outputs, "Instances"),
        _active_socket(realize.inputs, "Geometry"),
    )

    realize_switch = _new_node(nodes, "GeometryNodeSwitch", "Realize for Output", (920, 200))
    realize_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Realize Instances"),
        _active_socket(realize_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(source_size.outputs, "Instances"),
        _active_socket(realize_switch.inputs, "False"),
    )
    links.new(
        _active_socket(realize.outputs, "Geometry"),
        _active_socket(realize_switch.inputs, "True"),
    )

    external_surface = _new_node(nodes, "GeometryNodeSwitch", "External Surface Copy", (440, -420))
    external_surface.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Use Target Object"),
        _active_socket(external_surface.inputs, "Switch"),
    )
    links.new(
        _active_socket(target_switch.outputs, "Output"),
        _active_socket(external_surface.inputs, "True"),
    )

    surface_switch = _new_node(nodes, "GeometryNodeSwitch", "Keep Target Surface", (700, -180))
    surface_switch.input_type = "GEOMETRY"
    links.new(
        _active_socket(group_input.outputs, "Keep Surface"),
        _active_socket(surface_switch.inputs, "Switch"),
    )
    links.new(
        _active_socket(external_surface.outputs, "Output"),
        _active_socket(surface_switch.inputs, "True"),
    )

    join_geometry = _new_node(nodes, "GeometryNodeJoinGeometry", "Surface and Scatter", (960, 20))
    links.new(
        _active_socket(surface_switch.outputs, "Output"),
        _active_socket(join_geometry.inputs, "Geometry"),
    )
    links.new(
        _active_socket(realize_switch.outputs, "Output"),
        _active_socket(join_geometry.inputs, "Geometry"),
    )
    links.new(
        _active_socket(preview_switch.outputs, "Output"),
        _active_socket(join_geometry.inputs, "Geometry"),
    )
    tag_generated = _new_node(nodes, "GeometryNodeStoreNamedAttribute", "Tag This Scatter", (1180, 20))
    tag_generated.data_type = "BOOLEAN"
    tag_generated.domain = "POINT"
    _active_socket(tag_generated.inputs, "Name").default_value = GENERATED_ATTRIBUTE_NAME
    _active_socket(tag_generated.inputs, "Value").default_value = True
    links.new(
        _active_socket(join_geometry.outputs, "Geometry"),
        _active_socket(tag_generated.inputs, "Geometry"),
    )

    host_surface = _new_node(nodes, "GeometryNodeSwitch", "Keep Original Host", (1180, -240))
    host_surface.input_type = "GEOMETRY"
    host_visibility = _new_node(nodes, "GeometryNodeSwitch", "Host Viewport or Render", (920, -440))
    host_visibility.input_type = "BOOLEAN"
    links.new(
        _active_socket(is_viewport.outputs, "Is Viewport"),
        _active_socket(host_visibility.inputs, "Switch"),
    )
    links.new(
        _active_socket(group_input.outputs, "Keep Host Surface Render"),
        _active_socket(host_visibility.inputs, "False"),
    )
    links.new(
        _active_socket(group_input.outputs, "Keep Host Surface"),
        _active_socket(host_visibility.inputs, "True"),
    )
    links.new(
        _active_socket(host_visibility.outputs, "Output"),
        _active_socket(host_surface.inputs, "Switch"),
    )
    links.new(
        _active_socket(separate.outputs, "Inverted"),
        _active_socket(host_surface.inputs, "True"),
    )
    combined_output = _new_node(nodes, "GeometryNodeJoinGeometry", "All Scatter Slots", (1440, 120))
    for socket in (
        _active_socket(tag_generated.outputs, "Geometry"),
        _active_socket(host_surface.outputs, "Output"),
        _active_socket(separate.outputs, "Selection"),
        _active_socket(components.outputs, "Instances"),
        _active_socket(components.outputs, "Curve"),
        _active_socket(components.outputs, "Point Cloud"),
        _active_socket(components.outputs, "Volume"),
    ):
        links.new(socket, _active_socket(combined_output.inputs, "Geometry"))
    links.new(
        _active_socket(combined_output.outputs, "Geometry"),
        _active_socket(group_output.inputs, "Geometry"),
    )

    node_group[NODE_GROUP_TAG] = NODE_GROUP_VERSION


def _ensure_preview_material():
    for material in bpy.data.materials:
        if material.get(PREVIEW_MATERIAL_TAG) == 1:
            return material

    material = bpy.data.materials.new(PREVIEW_MATERIAL_NAME)
    material[PREVIEW_MATERIAL_TAG] = 1
    material.use_nodes = True
    material.diffuse_color = (0.0, 0.0, 1.0, 1.0)
    nodes = material.node_tree.nodes
    nodes.clear()
    links = material.node_tree.links

    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (420, 0)
    emission = nodes.new("ShaderNodeEmission")
    emission.location = (180, 0)
    emission.inputs["Strength"].default_value = 0.35

    color_ramp = nodes.new("ShaderNodeValToRGB")
    color_ramp.location = (-80, 0)
    color_ramp.color_ramp.interpolation = "EASE"
    color_ramp.color_ramp.elements[0].position = 0.0
    color_ramp.color_ramp.elements[0].color = (0.0, 0.0, 1.0, 1.0)
    color_ramp.color_ramp.elements[1].position = 1.0
    color_ramp.color_ramp.elements[1].color = (1.0, 0.0, 0.0, 1.0)
    middle = color_ramp.color_ramp.elements.new(0.5)
    middle.color = (0.0, 1.0, 0.0, 1.0)

    attribute = nodes.new("ShaderNodeAttribute")
    attribute.location = (-340, 0)
    attribute.attribute_name = PREVIEW_ATTRIBUTE_NAME

    links.new(attribute.outputs["Fac"], color_ramp.inputs["Fac"])
    links.new(color_ramp.outputs["Color"], emission.inputs["Color"])
    links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material


def _ensure_node_group():
    for node_group in bpy.data.node_groups:
        if (
            node_group.bl_idname == "GeometryNodeTree"
            and node_group.get(NODE_GROUP_TAG) == NODE_GROUP_VERSION
        ):
            return node_group

    node_group = bpy.data.node_groups.new(NODE_GROUP_NAME, "GeometryNodeTree")
    try:
        _build_node_group(node_group)
    except Exception:
        bpy.data.node_groups.remove(node_group)
        raise
    return node_group


def _is_scatter_node_group(node_group):
    return (
        node_group is not None
        and node_group.bl_idname == "GeometryNodeTree"
        and NODE_GROUP_TAG in node_group
    )


def _modifier_slot_id(target, modifier):
    slot_id = modifier.get("easy_mesh_scatter_slot", "")
    if not slot_id and modifier.node_group.get(NODE_GROUP_TAG) == NODE_GROUP_VERSION:
        socket = _interface_input(modifier.node_group, "Scatter Slot ID")
        if getattr(modifier, "properties", None) is not None:
            slot_id = getattr(modifier.properties.inputs, socket.identifier).value
        else:
            slot_id = modifier.get(socket.identifier, "")
    if not slot_id:
        slot_id = next(
            (slot.slot_id for slot in target.easy_mesh_scatter_slots
             if slot.modifier_name == modifier.name),
            "",
        )
    return slot_id


def _find_scatter_modifier(target, slot=None):
    if target is None:
        return None
    for modifier in target.modifiers:
        if (
            modifier.type == "NODES"
            and _is_scatter_node_group(modifier.node_group)
        ):
            modifier_slot_id = _modifier_slot_id(target, modifier)
            if slot is None:
                if not modifier_slot_id:
                    return modifier
            elif modifier_slot_id == slot.slot_id:
                return modifier
    return None


def _interface_input(node_group, name):
    for item in node_group.interface.items_tree:
        if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name == name:
            return item
    raise RuntimeError(f"Missing eka-particleScatter input: {name}")


def _set_modifier_input(modifier, name, value):
    socket = _interface_input(modifier.node_group, name)
    if getattr(modifier, "properties", None) is not None:
        input_wrapper = getattr(modifier.properties.inputs, socket.identifier)
        if input_wrapper.value == value:
            return False
        input_wrapper.value = value
    else:
        if socket.identifier in modifier and modifier[socket.identifier] == value:
            return False
        modifier[socket.identifier] = value
    return True


def _mesh_surface_area(target):
    if target is None or target.type != "MESH":
        return 0.0
    mesh = target.data
    mesh.calc_loop_triangles()
    matrix_world = target.matrix_world
    total = 0.0
    for triangle in mesh.loop_triangles:
        a, b, c = (matrix_world @ mesh.vertices[index].co for index in triangle.vertices)
        total += (b - a).cross(c - a).length * 0.5
    return total


def _update_scatter_estimate(target, settings):
    surface = settings.target_object or target
    settings.estimated_surface_area = _mesh_surface_area(surface)
    settings.estimated_points = int(
        math.ceil(settings.estimated_surface_area * settings.density)
    )


def _sync_modifier(target, settings=None):
    if settings is None:
        settings = target.easy_mesh_scatter
    _update_scatter_estimate(target, settings)
    slot = settings if hasattr(settings, "slot_id") else None
    modifier = _find_scatter_modifier(target, slot)
    if modifier is None or modifier.node_group is None:
        return ""

    if modifier.node_group.get(NODE_GROUP_TAG) != NODE_GROUP_VERSION:
        return "Click Upgrade Scatter to update this setup"

    rotation_min = tuple(
        min(minimum, maximum)
        for minimum, maximum in zip(settings.rotation_min, settings.rotation_max)
    )
    rotation_max = tuple(
        max(minimum, maximum)
        for minimum, maximum in zip(settings.rotation_min, settings.rotation_max)
    )

    values = {
        "Scatter Slot ID": slot.slot_id if slot is not None else "",
        "Target Object": settings.target_object,
        "Use Target Object": settings.target_object is not None,
        "Density Preview Material": (
            _ensure_preview_material()
            if settings.preview_mask and settings.use_mask
            else None
        ),
        "Preview Density Mask": settings.preview_mask and settings.use_mask,
        "Instance Object": settings.source_object,
        "Instance Collection": settings.source_collection,
        "Use Collection": settings.source_type == "COLLECTION",
        "Density": settings.density,
        "Viewport Scale": settings.viewport_percentage / 100.0,
        "Minimum Distance": settings.minimum_distance,
        "Seed": settings.seed,
        "Scale Min": min(settings.scale_min, settings.scale_max),
        "Scale Max": max(settings.scale_min, settings.scale_max),
        "Rotation Min": rotation_min,
        "Rotation Max": rotation_max,
        "Surface Offset": settings.surface_offset,
        "Use Mask": settings.use_mask,
        "Mask Name": settings.mask_name,
        "Invert Mask": settings.invert_mask,
        "Use Slope Filter": settings.use_slope_filter,
        "Maximum Slope": settings.max_slope,
        "Use Point Limit": settings.use_point_limit,
        "Point Limit": settings.point_limit,
        "Keep Surface": settings.keep_surface,
        "Realize Instances": settings.realize_instances,
    }
    for name, value in values.items():
        _set_modifier_input(modifier, name, value)
    _sync_host_surface(target)
    target.update_tag()
    return ""


def _sync_host_surface(target):
    setups = []
    for modifier in target.modifiers:
        if modifier.type != "NODES" or not _is_scatter_node_group(modifier.node_group):
            continue
        slot_id = _modifier_slot_id(target, modifier)
        settings = (
            next((slot for slot in target.easy_mesh_scatter_slots if slot.slot_id == slot_id), None)
            if slot_id else target.easy_mesh_scatter
        )
        if settings is not None:
            setups.append((modifier, settings))
    changed = False
    for input_name, visibility in (
        ("Keep Host Surface", "show_viewport"),
        ("Keep Host Surface Render", "show_render"),
    ):
        keep_host = any(
            getattr(modifier, visibility)
            and settings.target_object is None and settings.keep_surface
            for modifier, settings in setups
        )
        for index, (modifier, _) in enumerate(setups):
            if modifier.node_group.get(NODE_GROUP_TAG) != NODE_GROUP_VERSION:
                continue
            # Keep the host mesh until every enabled self-targeting slot has sampled it.
            needed_later = any(
                getattr(later_modifier, visibility) and settings.target_object is None
                for later_modifier, settings in setups[index + 1:]
            )
            changed |= _set_modifier_input(modifier, input_name, keep_host or needed_later)
    if changed:
        target.update_tag()


def _settings_changed(settings, _context):
    target = settings.id_data
    if not isinstance(target, bpy.types.Object):
        return
    try:
        settings.sync_error = _sync_modifier(target, settings)
    except (KeyError, RuntimeError, TypeError, ValueError) as error:
        settings.sync_error = f"Update failed: {error}"
        print(f"eka-particleScatter {settings.sync_error}")


def _target_object_changed(settings, context):
    target = settings.target_object
    if target is not None and settings.keep_surface:
        settings.keep_surface = False
    if target is not None and target.vertex_groups:
        existing_names = {group.name for group in target.vertex_groups}
        if settings.mask_name not in existing_names:
            active_group = target.vertex_groups[target.vertex_groups.active_index]
            settings.mask_name = active_group.name
    _settings_changed(settings, context)


def _poll_source_object(settings, candidate):
    return candidate != settings.id_data


def _poll_target_object(settings, candidate):
    return candidate.type == "MESH" and candidate != settings.id_data


class EASYSCATTER_PG_settings(PropertyGroup):
    sync_error: StringProperty(options={"HIDDEN"})
    estimated_points: IntProperty(options={"HIDDEN"})
    estimated_surface_area: FloatProperty(options={"HIDDEN"})
    mask_editor_host: PointerProperty(
        type=bpy.types.Object,
        options={"HIDDEN"},
    )
    show_advanced_distribution: BoolProperty(
        name="Advanced Distribution",
        description="Show viewport performance, spacing, and surface placement controls",
        default=False,
    )
    target_object: PointerProperty(
        name="Target Surface",
        description="Optional mesh that receives the scatter; leave empty to use the object with this modifier",
        type=bpy.types.Object,
        poll=_poll_target_object,
        update=_target_object_changed,
    )
    source_type: EnumProperty(
        name="Source Type",
        items=(
            ("OBJECT", "Object", "Scatter one object", "OBJECT_DATA", 0),
            ("COLLECTION", "Collection", "Randomly scatter objects from a collection", "OUTLINER_COLLECTION", 1),
        ),
        default="OBJECT",
        update=_settings_changed,
    )
    source_object: PointerProperty(
        name="Object",
        description="Object to instance on the target surface",
        type=bpy.types.Object,
        poll=_poll_source_object,
        update=_settings_changed,
    )
    source_collection: PointerProperty(
        name="Collection",
        description="Collection whose child objects are randomly instanced",
        type=bpy.types.Collection,
        update=_settings_changed,
    )
    density: FloatProperty(
        name="Density",
        description="Average points per square meter before masking",
        default=10.0,
        min=0.0,
        soft_max=10000.0,
        update=_settings_changed,
    )
    use_slope_filter: BoolProperty(
        name="Limit by Slope",
        description="Scatter only on faces whose normal is within the maximum angle from upward",
        default=False,
        update=_settings_changed,
    )
    max_slope: FloatProperty(
        name="Maximum Slope",
        description="Steepest upward-facing surface angle allowed when slope limiting is enabled",
        default=math.pi / 2.0,
        min=0.0,
        max=math.pi / 2.0,
        subtype="ANGLE",
        unit="ROTATION",
        update=_settings_changed,
    )
    use_point_limit: BoolProperty(
        name="Limit Point Count",
        description="Keep at most this many scattered points to prevent an accidental memory spike",
        default=False,
        update=_settings_changed,
    )
    point_limit: IntProperty(
        name="Maximum Points",
        description="Hard upper limit applied to distributed points",
        default=100000,
        min=0,
        max=10000000,
        update=_settings_changed,
    )
    viewport_percentage: FloatProperty(
        name="Viewport Density",
        description="Percentage of the full render density shown while working in the viewport",
        default=100.0,
        min=0.0,
        max=100.0,
        subtype="PERCENTAGE",
        update=_settings_changed,
    )
    minimum_distance: FloatProperty(
        name="Minimum Distance",
        description="Minimum spacing between points; increase this to reduce clumps and overlap",
        default=0.0,
        min=0.0,
        soft_max=10.0,
        subtype="DISTANCE",
        unit="LENGTH",
        update=_settings_changed,
    )
    seed: IntProperty(
        name="Seed",
        description="Change the random placement, scale, and rotation",
        default=0,
        min=0,
        max=1000000,
        update=_settings_changed,
    )
    scale_min: FloatProperty(
        name="Minimum",
        description="Smallest size multiplier relative to the source object: 1 keeps its size, 2 doubles it",
        default=0.8,
        min=0.001,
        soft_max=10.0,
        update=_settings_changed,
    )
    scale_max: FloatProperty(
        name="Maximum",
        description="Largest size multiplier relative to the source object: 1 keeps its size, 0.5 halves it",
        default=1.2,
        min=0.001,
        soft_max=10.0,
        update=_settings_changed,
    )
    rotation_min: FloatVectorProperty(
        name="Minimum",
        description="Minimum local rotation on the X, Y, and Z axes",
        size=3,
        subtype="EULER",
        unit="ROTATION",
        default=(0.0, 0.0, 0.0),
        soft_min=-math.tau,
        soft_max=math.tau,
        update=_settings_changed,
    )
    rotation_max: FloatVectorProperty(
        name="Maximum",
        description="Maximum local rotation on the X, Y, and Z axes",
        size=3,
        subtype="EULER",
        unit="ROTATION",
        default=(0.0, 0.0, math.tau),
        soft_min=-math.tau,
        soft_max=math.tau,
        update=_settings_changed,
    )
    surface_offset: FloatProperty(
        name="Surface Offset",
        description="Move instances outward or inward along the target surface normal",
        default=0.0,
        soft_min=-10.0,
        soft_max=10.0,
        subtype="DISTANCE",
        unit="LENGTH",
        update=_settings_changed,
    )
    use_mask: BoolProperty(
        name="Use Density Mask",
        description="Multiply point density by vertex weights: blue is 0 and red is 1",
        default=False,
        update=_settings_changed,
    )
    preview_mask: BoolProperty(
        name="Preview Density Mask",
        description="Overlay a blue-green-red density visualization on the selected target",
        default=False,
        update=_settings_changed,
    )
    mask_name: StringProperty(
        name="Vertex Group",
        description="Vertex group used as the scatter density mask",
        default=DEFAULT_MASK_NAME,
        update=_settings_changed,
    )
    invert_mask: BoolProperty(
        name="Invert",
        description="Scatter in the unpainted area instead",
        default=False,
        update=_settings_changed,
    )
    mask_edit_weight: FloatProperty(
        name="Density Weight",
        description="Weight for selected vertices: 0 is blue with no density, 1 is red with full density",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
    )
    keep_surface: BoolProperty(
        name="Keep Surface",
        description="Include the original target mesh in the modifier output",
        default=True,
        update=_settings_changed,
    )
    realize_instances: BoolProperty(
        name="Realize Instances",
        description="Convert instances to geometry; leave disabled for faster rendering",
        default=False,
        update=_settings_changed,
    )


class EASYSCATTER_PG_slot(EASYSCATTER_PG_settings):
    name: StringProperty(
        name="Slot Name",
        default="Scatter Slot",
    )
    slot_id: StringProperty(
        options={"HIDDEN"},
        default="",
    )
    modifier_name: StringProperty(
        options={"HIDDEN"},
        default="",
    )

def _active_slot_settings(target):
    slots = target.easy_mesh_scatter_slots
    if len(slots) == 0:
        return target.easy_mesh_scatter
    index = max(0, min(target.easy_mesh_scatter_active_slot, len(slots) - 1))
    return slots[index]


_SLOT_COPY_PROPERTIES = (
    "target_object",
    "source_type",
    "source_object",
    "source_collection",
    "density",
    "use_slope_filter",
    "max_slope",
    "use_point_limit",
    "point_limit",
    "viewport_percentage",
    "minimum_distance",
    "seed",
    "scale_min",
    "scale_max",
    "rotation_min",
    "rotation_max",
    "surface_offset",
    "use_mask",
    "preview_mask",
    "mask_name",
    "invert_mask",
    "mask_edit_weight",
    "keep_surface",
    "realize_instances",
    "show_advanced_distribution",
)


def _copy_slot_settings(source, destination):
    for property_name in _SLOT_COPY_PROPERTIES:
        setattr(destination, property_name, getattr(source, property_name))


def _ensure_first_slot(target):
    slots = target.easy_mesh_scatter_slots
    if len(slots) > 0:
        first_slot = slots[0]
        legacy_modifier = _find_scatter_modifier(target)
        if legacy_modifier is not None:
            if _find_scatter_modifier(target, first_slot) is None:
                _copy_slot_settings(target.easy_mesh_scatter, first_slot)
            first_slot.modifier_name = legacy_modifier.name
            if not legacy_modifier.get("easy_mesh_scatter_slot"):
                legacy_modifier["easy_mesh_scatter_slot"] = first_slot.slot_id
        if first_slot.modifier_name == "" or (
            legacy_modifier is not None and _find_scatter_modifier(target, first_slot) is None
        ):
            legacy_settings = target.easy_mesh_scatter
            if legacy_settings.source_object is not None:
                first_slot.source_type = legacy_settings.source_type
                first_slot.source_object = legacy_settings.source_object
                first_slot.source_collection = legacy_settings.source_collection
            if legacy_settings.target_object is not None:
                first_slot.target_object = legacy_settings.target_object
        return slots[max(0, min(target.easy_mesh_scatter_active_slot, len(slots) - 1))]

    legacy_modifier = _find_scatter_modifier(target)
    first_slot = slots.add()
    first_slot.slot_id = uuid.uuid4().hex
    first_slot.name = "Scatter Slot 1"
    first_slot.modifier_name = legacy_modifier.name if legacy_modifier is not None else ""
    _copy_slot_settings(target.easy_mesh_scatter, first_slot)
    if legacy_modifier is not None:
        legacy_modifier["easy_mesh_scatter_slot"] = first_slot.slot_id
    target.easy_mesh_scatter_active_slot = 0
    return first_slot


def _source_is_valid(target, settings):
    scatter_surface = settings.target_object or target
    if settings.source_type == "OBJECT":
        if settings.source_object is None:
            return False, "Choose an object to scatter"
        if settings.source_object in (target, scatter_surface):
            return False, "The scatter host and target surface cannot scatter themselves"
        return True, ""

    if settings.source_collection is None:
        return False, "Choose a collection to scatter"
    if any(
        obj in (target, scatter_surface)
        for obj in settings.source_collection.all_objects
    ):
        return False, "Move the scatter host and target surface outside the source collection"
    if len(settings.source_collection.all_objects) == 0:
        return False, "The source collection is empty"
    return True, ""


def _ensure_mask(target, settings):
    name = settings.mask_name.strip() or DEFAULT_MASK_NAME
    vertex_group = target.vertex_groups.get(name)
    if vertex_group is None:
        vertex_group = target.vertex_groups.new(name=name)
    if settings.mask_name != vertex_group.name:
        settings.mask_name = vertex_group.name
    target.vertex_groups.active_index = vertex_group.index
    return vertex_group


def _scatter_surface(target, settings):
    return settings.target_object or target


def _activate_object(target):
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for selected_object in bpy.context.selected_objects:
        selected_object.select_set(False)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target


def _prepare_mask_target(host, settings):
    target = _scatter_surface(host, settings)
    target_settings = target.easy_mesh_scatter
    target_settings.mask_name = settings.mask_name
    target_settings.use_mask = True
    target_settings.mask_editor_host = host if target != host else None
    _ensure_mask(target, settings)
    target_settings.mask_name = settings.mask_name
    _activate_object(target)
    return target


def _finish_mask_mode(target):
    host = target.easy_mesh_scatter.mask_editor_host
    bpy.ops.object.mode_set(mode="OBJECT")
    if host is not None:
        target.easy_mesh_scatter.mask_editor_host = None
        _activate_object(host)


def _show_edit_mask_weights(context):
    if context.screen is None:
        return
    for area in context.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.overlay.show_weight = True


class EASYSCATTER_OT_add_slot(Operator):
    bl_idname = "easy_scatter.add_slot"
    bl_label = "Add Scatter Slot"
    bl_description = "Create another independent scatter setup"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        target = context.object
        project_object_names = {obj.name for obj in bpy.data.objects}
        legacy_modifier = _find_scatter_modifier(target)
        if legacy_modifier is not None:
            existing_slot = target.easy_mesh_scatter_slots.add()
            existing_slot.slot_id = uuid.uuid4().hex
            existing_slot.modifier_name = legacy_modifier.name
            existing_slot.name = f"Scatter Slot {len(target.easy_mesh_scatter_slots)}"
            _copy_slot_settings(target.easy_mesh_scatter, existing_slot)
            legacy_modifier["easy_mesh_scatter_slot"] = existing_slot.slot_id
        source = _active_slot_settings(target)
        slot = target.easy_mesh_scatter_slots.add()
        slot.slot_id = uuid.uuid4().hex
        slot.modifier_name = f"{MODIFIER_NAME}.{len(target.easy_mesh_scatter_slots):03d}"
        slot.name = f"Scatter Slot {len(target.easy_mesh_scatter_slots)}"
        _copy_slot_settings(source, slot)
        target.easy_mesh_scatter_active_slot = len(target.easy_mesh_scatter_slots) - 1
        result = bpy.ops.easy_scatter.add_or_update()
        if {obj.name for obj in bpy.data.objects} != project_object_names:
            raise RuntimeError("Scatter slot creation changed project objects")
        if "FINISHED" not in result:
            _sync_host_surface(target)
            target.update_tag()
            self.report(
                {"WARNING"},
                "Scatter slot added; choose a source object or collection",
            )
            return {"FINISHED"}
        self.report({"INFO"}, "Scatter slot added")
        return {"FINISHED"}


class EASYSCATTER_OT_remove_slot(Operator):
    bl_idname = "easy_scatter.remove_slot"
    bl_label = "Remove Scatter Slot"
    bl_description = "Remove this scatter slot and its modifier"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        target = context.object
        project_object_names = {obj.name for obj in bpy.data.objects}
        slots = target.easy_mesh_scatter_slots
        if len(slots) == 0:
            _ensure_first_slot(target)
            slots = target.easy_mesh_scatter_slots
        index = max(0, min(target.easy_mesh_scatter_active_slot, len(slots) - 1))
        slot = slots[index]
        modifier = _find_scatter_modifier(target, slot)
        if modifier is not None:
            target.modifiers.remove(modifier)
        if len(slots) == 1:
            slot.name = "Scatter Slot 1"
            slot.modifier_name = ""
            target.easy_mesh_scatter_active_slot = 0
        else:
            slots.remove(index)
            target.easy_mesh_scatter_active_slot = max(0, min(index, len(slots) - 1))
        _sync_host_surface(target)
        target.update_tag()
        if {obj.name for obj in bpy.data.objects} != project_object_names:
            raise RuntimeError("Scatter slot removal changed project objects")
        self.report({"INFO"}, "Scatter slot removed")
        return {"FINISHED"}


class EASYSCATTER_OT_add_or_update(Operator):
    bl_idname = "easy_scatter.add_or_update"
    bl_label = "Add Scatter"
    bl_description = "Add or update the Geometry Nodes scatter modifier"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def execute(self, context):
        target = context.object
        project_object_names = {obj.name for obj in bpy.data.objects}
        _ensure_first_slot(target)
        settings = _active_slot_settings(target)
        slot = settings if hasattr(settings, "slot_id") else None
        if slot is not None:
            modifier = _find_scatter_modifier(target, slot)
            if modifier is None:
                legacy = target.easy_mesh_scatter
                if settings.source_type == "OBJECT" and settings.source_object is None and legacy.source_object is not None:
                    settings.source_type = legacy.source_type
                    settings.source_object = legacy.source_object
                    settings.source_collection = legacy.source_collection
                if settings.target_object is None and legacy.target_object is not None:
                    settings.target_object = legacy.target_object
        valid, message = _source_is_valid(target, settings)
        if not valid:
            self.report({"ERROR"}, message)
            return {"CANCELLED"}

        scatter_surface = _scatter_surface(target, settings)
        if scatter_surface.type != "MESH":
            self.report({"ERROR"}, "Choose a mesh target surface")
            return {"CANCELLED"}

        if settings.use_mask:
            _ensure_mask(scatter_surface, settings)

        modifier = None
        created_modifier = False
        slot = settings if hasattr(settings, "slot_id") else None
        modifier = _find_scatter_modifier(target, slot)
        try:
            node_group = _ensure_node_group()
            if modifier is None:
                modifier_name = (
                    slot.modifier_name
                    if slot is not None and slot.modifier_name
                    else MODIFIER_NAME
                )
                modifier = target.modifiers.new(modifier_name, "NODES")
                created_modifier = True
            modifier.node_group = node_group
            if slot is not None:
                modifier["easy_mesh_scatter_slot"] = slot.slot_id
                slot.modifier_name = modifier.name
            if created_modifier:
                modifier.show_viewport = True
                modifier.show_render = True
            modifier.show_in_editmode = True
            settings.sync_error = _sync_modifier(target, settings)
        except (KeyError, RuntimeError, TypeError, ValueError) as error:
            if created_modifier and modifier is not None:
                target.modifiers.remove(modifier)
            settings.sync_error = f"Setup failed: {error}"
            self.report({"ERROR"}, settings.sync_error)
            return {"CANCELLED"}

        self.report({"INFO"}, "eka-particleScatter is ready")
        if {obj.name for obj in bpy.data.objects} != project_object_names:
            raise RuntimeError("Scatter setup changed project objects")
        return {"FINISHED"}


class EASYSCATTER_OT_remove(Operator):
    bl_idname = "easy_scatter.remove"
    bl_label = "Remove Scatter"
    bl_description = "Remove the eka-particleScatter modifier from this object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        target = context.object
        if target is None or target.type != "MESH":
            return False
        settings = _active_slot_settings(target)
        slot = settings if hasattr(settings, "slot_id") else None
        return _find_scatter_modifier(target, slot) is not None

    def execute(self, context):
        target = context.object
        settings = _active_slot_settings(target)
        slot = settings if hasattr(settings, "slot_id") else None
        modifier = _find_scatter_modifier(target, slot)
        context.object.modifiers.remove(modifier)
        _sync_host_surface(target)
        target.update_tag()
        settings.sync_error = ""
        self.report({"INFO"}, "Scatter modifier removed")
        return {"FINISHED"}


class EASYSCATTER_OT_refresh_references(Operator):
    bl_idname = "easy_scatter.refresh_references"
    bl_label = "Refresh References"
    bl_description = "Refresh the live object and collection choices from the current Blender file"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def execute(self, context):
        context.view_layer.update()
        _update_scatter_estimate(context.object, _active_slot_settings(context.object))
        _refresh_reference_ui(force=True)
        self.report(
            {"INFO"},
            (
                "References refreshed: "
                f"{len(bpy.data.objects)} objects, "
                f"{len(bpy.data.collections)} collections"
            ),
        )
        return {"FINISHED"}


class EASYSCATTER_OT_next_seed(Operator):
    bl_idname = "easy_scatter.next_seed"
    bl_label = "New Seed"
    bl_description = "Advance to a new deterministic scatter pattern"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def execute(self, context):
        settings = _active_slot_settings(context.object)
        settings.seed = (settings.seed + 1) % 1000001
        return {"FINISHED"}


class EASYSCATTER_OT_toggle_mask_paint(Operator):
    bl_idname = "easy_scatter.toggle_mask_paint"
    bl_label = "Paint Density"
    bl_description = "Paint the density mask: blue is no density and red is full density"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def execute(self, context):
        target = context.object
        if target.mode == "WEIGHT_PAINT":
            _finish_mask_mode(target)
            return {"FINISHED"}

        host = target
        settings = _active_slot_settings(host)
        target = _prepare_mask_target(host, settings)
        settings.use_mask = True
        _ensure_mask(target, settings)
        bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        return {"FINISHED"}


class EASYSCATTER_OT_toggle_mask_edit(Operator):
    bl_idname = "easy_scatter.toggle_mask_edit"
    bl_label = "Edit Density Weights"
    bl_description = "Edit the density mask with selected mesh vertices and weight colors"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def execute(self, context):
        target = context.object
        if target.mode == "EDIT":
            _finish_mask_mode(target)
            return {"FINISHED"}

        host = target
        settings = _active_slot_settings(host)
        target = _prepare_mask_target(host, settings)
        settings.use_mask = True
        bpy.ops.object.mode_set(mode="EDIT")
        _show_edit_mask_weights(context)
        return {"FINISHED"}


class EASYSCATTER_OT_assign_mask_weight(Operator):
    bl_idname = "easy_scatter.assign_mask_weight"
    bl_label = "Assign Density Weight"
    bl_description = "Assign a density weight to the selected mesh vertices"
    bl_options = {"REGISTER", "UNDO"}

    weight: FloatProperty(
        name="Weight",
        default=-1.0,
        min=-1.0,
        max=1.0,
        options={"HIDDEN", "SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return (
            context.object is not None
            and context.object.type == "MESH"
            and context.object.mode == "EDIT"
        )

    def execute(self, context):
        target = context.object
        settings = target.easy_mesh_scatter
        host = getattr(settings, "mask_editor_host", None)
        if host is not None:
            settings = _active_slot_settings(host)
        elif len(target.easy_mesh_scatter_slots) > 0:
            settings = _active_slot_settings(target)
        vertex_group = _ensure_mask(target, settings)

        edit_mesh = bmesh.from_edit_mesh(target.data)
        selected_indices = [vertex.index for vertex in edit_mesh.verts if vertex.select]
        if not selected_indices:
            self.report({"WARNING"}, "Select at least one vertex, edge, or face")
            return {"CANCELLED"}

        weight = settings.mask_edit_weight if self.weight < 0.0 else self.weight
        bpy.ops.object.mode_set(mode="OBJECT")
        try:
            vertex_group.add(selected_indices, weight, "REPLACE")
        finally:
            bpy.ops.object.mode_set(mode="EDIT")

        _show_edit_mask_weights(context)
        target.data.update()
        target.update_tag()
        self.report({"INFO"}, f"Assigned density weight {weight:.2f}")
        return {"FINISHED"}


class EASYSCATTER_UL_slots(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="PARTICLES")
        modifier = _find_scatter_modifier(data, item)
        if modifier is not None:
            row.prop(modifier, "show_viewport", text="", icon="RESTRICT_VIEW_OFF", emboss=False)
            row.prop(modifier, "show_render", text="", icon="RESTRICT_RENDER_OFF", emboss=False)
        else:
            row.label(text="Not added", icon="INFO")


class EASYSCATTER_PT_main(Panel):
    bl_label = "eka-particleScatter"
    bl_idname = "EASYSCATTER_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "eka-particleScatter"

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == "MESH"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        target = context.object
        _ensure_first_slot(target)
        slots = target.easy_mesh_scatter_slots
        slot_box = layout.box()
        slot_header = slot_box.row(align=True)
        slot_header.label(text="Scatter Slots", icon="COLLECTION_NEW")
        slot_header.operator("easy_scatter.add_slot", text="", icon="ADD")
        if len(slots):
            slot_row = slot_box.row(align=True)
            slot_row.operator("easy_scatter.remove_slot", text="", icon="TRASH")
            slot_box.template_list(
                "EASYSCATTER_UL_slots",
                "easy_mesh_scatter_slots",
                target,
                "easy_mesh_scatter_slots",
                target,
                "easy_mesh_scatter_active_slot",
                rows=3,
            )
            active_index = max(0, min(target.easy_mesh_scatter_active_slot, len(slots) - 1))
            slot_box.prop(slots[active_index], "name", text="Name")
        settings = _active_slot_settings(target)
        slot = settings if hasattr(settings, "slot_id") else None
        modifier = _find_scatter_modifier(target, slot)
        scatter_surface = _scatter_surface(target, settings)
        blend_data = _available_blend_data(context)

        target_box = layout.box()
        target_row = target_box.row(align=True)
        target_row.label(text="Target Surface", icon="MESH_DATA")
        target_row.operator("easy_scatter.refresh_references", text="", icon="FILE_REFRESH")
        if blend_data is not None:
            target_box.prop_search(
                settings,
                "target_object",
                blend_data,
                "objects",
                text="Target Surface",
            )
        else:
            target_box.label(text="Target references unavailable", icon="ERROR")
        if settings.target_object is None:
            target_box.label(text="Using this object as the scatter surface", icon="INFO")

        source_box = layout.box()
        source_box.label(text="Instance Source", icon="OUTLINER_OB_GROUP_INSTANCE")
        source_box.prop(settings, "source_type", expand=True)
        if settings.source_type == "OBJECT":
            if blend_data is not None:
                source_box.prop_search(
                    settings,
                    "source_object",
                    blend_data,
                    "objects",
                    text="Object",
                )
        elif blend_data is not None:
            source_box.prop_search(
                settings,
                "source_collection",
                blend_data,
                "collections",
                text="Collection",
            )

        amount_box = layout.box()
        amount_box.label(text="Distribution", icon="PARTICLES")
        amount_box.prop(settings, "density")
        estimate = amount_box.row()
        estimate.label(
            text=(
                f"About {settings.estimated_points:,} points on "
                f"{settings.estimated_surface_area:.2f} m2 before masks"
            ),
            icon="INFO",
        )
        seed_row = amount_box.row(align=True)
        seed_row.prop(settings, "seed")
        seed_row.operator("easy_scatter.next_seed", text="", icon="FILE_REFRESH")
        advanced_row = amount_box.row()
        advanced_icon = "TRIA_DOWN" if settings.show_advanced_distribution else "TRIA_RIGHT"
        advanced_row.prop(
            settings,
            "show_advanced_distribution",
            text="Advanced",
            icon=advanced_icon,
            emboss=False,
        )
        if settings.show_advanced_distribution:
            amount_box.prop(settings, "viewport_percentage")
            amount_box.prop(settings, "minimum_distance")
            amount_box.prop(settings, "surface_offset")
            amount_box.prop(settings, "use_slope_filter")
            if settings.use_slope_filter:
                amount_box.prop(settings, "max_slope")
            amount_box.prop(settings, "use_point_limit")
            if settings.use_point_limit:
                amount_box.prop(settings, "point_limit")

            if settings.estimated_points > settings.point_limit and settings.use_point_limit:
                estimate_limit = amount_box.row()
                estimate_limit.label(
                    text=f"Output limited to {settings.point_limit:,} points",
                    icon="INFO",
                )
            elif settings.estimated_points > 250000:
                high_density = amount_box.row()
                high_density.alert = True
                high_density.label(
                    text="High instance count: consider enabling a point limit",
                    icon="ERROR",
                )

        scale_box = layout.box()
        scale_box.label(text="Random Scale", icon="FULLSCREEN_ENTER")
        scale_box.prop(settings, "scale_min")
        scale_box.prop(settings, "scale_max")
        if settings.source_type == "OBJECT" and settings.source_object is not None:
            size = settings.source_object.dimensions
            scale_box.label(
                text=(
                    "1 = source dimensions "
                    f"({size.x:.2f} x {size.y:.2f} x {size.z:.2f} m)"
                ),
                icon="INFO",
            )
        else:
            scale_box.label(text="1 = each source object size | 2 = double | 0.5 = half", icon="INFO")
        scale_box.label(text="Minimum and maximum are multipliers of the source scale", icon="NONE")

        rotation_box = layout.box()
        rotation_box.label(text="Local Random Rotation", icon="ORIENTATION_GIMBAL")
        rotation_box.prop(settings, "rotation_min")
        rotation_box.prop(settings, "rotation_max")

        mask_box = layout.box()
        mask_box.label(text="Density Mask", icon="WPAINT_HLT")
        mask_box.prop(settings, "use_mask")
        if settings.use_mask:
            mask_box.prop_search(
                settings,
                "mask_name",
                scatter_surface,
                "vertex_groups",
                text="Vertex Group",
            )
            mask_box.prop(settings, "invert_mask")
            mask_box.prop(settings, "preview_mask")
            if settings.preview_mask:
                mask_box.label(text="Blue 0 | Green 0.5 | Red 1", icon="INFO")
            if scatter_surface.mode == "WEIGHT_PAINT":
                mask_box.operator("easy_scatter.toggle_mask_paint", text="Finish Painting", icon="CHECKMARK")
            elif scatter_surface.mode == "EDIT":
                mask_box.prop(settings, "mask_edit_weight", slider=True)
                mask_box.operator(
                    "easy_scatter.assign_mask_weight",
                    text="Assign to Selected",
                    icon="GROUP_VERTEX",
                )
                presets = mask_box.row(align=True)
                presets.operator("easy_scatter.assign_mask_weight", text="Blue 0").weight = 0.0
                presets.operator("easy_scatter.assign_mask_weight", text="Mid 0.5").weight = 0.5
                presets.operator("easy_scatter.assign_mask_weight", text="Red 1").weight = 1.0
                mask_box.operator("easy_scatter.toggle_mask_edit", text="Finish Editing", icon="CHECKMARK")
            else:
                modes = mask_box.row(align=True)
                paint_label = "Paint Target" if settings.target_object else "Paint Density"
                edit_label = "Edit Target" if settings.target_object else "Edit Weights"
                modes.operator("easy_scatter.toggle_mask_paint", text=paint_label, icon="BRUSH_DATA")
                modes.operator("easy_scatter.toggle_mask_edit", text=edit_label, icon="EDITMODE_HLT")

        output_box = layout.box()
        output_box.label(text="Output", icon="GEOMETRY_NODES")
        output_box.prop(settings, "keep_surface")
        if settings.target_object is not None and settings.keep_surface:
            output_box.label(
                text="This adds another copy of the referenced target surface",
                icon="INFO",
            )
        output_box.prop(settings, "realize_instances")
        if settings.realize_instances:
            warning = output_box.row()
            warning.alert = True
            warning.label(text="Realizing dense scatters can use significant memory", icon="ERROR")
        if modifier is not None:
            visibility = output_box.row(align=True)
            visibility.prop(modifier, "show_viewport", text="Viewport", toggle=True)
            visibility.prop(modifier, "show_render", text="Render", toggle=True)

        valid, message = _source_is_valid(target, settings)
        if not valid:
            warning = layout.row()
            warning.alert = True
            warning.label(text=message, icon="ERROR")

        if settings.sync_error:
            sync_warning = layout.row()
            sync_warning.alert = True
            sync_warning.label(text=settings.sync_error, icon="ERROR")

        action = layout.row(align=True)
        action.scale_y = 1.3
        needs_upgrade = (
            modifier is not None
            and modifier.node_group.get(NODE_GROUP_TAG) != NODE_GROUP_VERSION
        )
        button_label = "Upgrade Scatter" if needs_upgrade else "Update Scatter" if modifier else "Add Scatter"
        button_icon = "FILE_REFRESH" if modifier is not None else "ADD"
        action.operator("easy_scatter.add_or_update", text=button_label, icon=button_icon)
        if modifier is not None:
            action.operator("easy_scatter.remove", text="", icon="TRASH")


CLASSES = (
    EASYSCATTER_UL_slots,
    EASYSCATTER_PG_settings,
    EASYSCATTER_PG_slot,
    EASYSCATTER_OT_add_slot,
    EASYSCATTER_OT_remove_slot,
    EASYSCATTER_OT_add_or_update,
    EASYSCATTER_OT_remove,
    EASYSCATTER_OT_refresh_references,
    EASYSCATTER_OT_next_seed,
    EASYSCATTER_OT_toggle_mask_paint,
    EASYSCATTER_OT_toggle_mask_edit,
    EASYSCATTER_OT_assign_mask_weight,
    EASYSCATTER_PT_main,
)


def _current_reference_counts():
    blend_data = _available_blend_data()
    if blend_data is None:
        return None
    try:
        return len(blend_data.objects), len(blend_data.collections)
    except (AttributeError, RuntimeError):
        return None


def _redraw_scatter_ui():
    try:
        window_manager = bpy.context.window_manager
        for window in window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except (AttributeError, RuntimeError):
        pass


def _refresh_reference_ui(force=False):
    global _reference_counts
    current = _current_reference_counts()
    if current is not None and (force or _reference_counts != current):
        _reference_counts = current
        _redraw_scatter_ui()


@persistent
def _depsgraph_reference_changed(_scene, _depsgraph):
    _refresh_reference_ui()
    for target in _scene.objects:
        if target.type == "MESH":
            _ensure_first_slot(target)
            _sync_host_surface(target)


@persistent
def _file_reference_changed(_path):
    _refresh_reference_ui(force=True)
    blend_data = _available_blend_data()
    if blend_data is not None:
        for target in blend_data.objects:
            if target.type == "MESH":
                _ensure_first_slot(target)


def register():
    global _reference_counts
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.easy_mesh_scatter = PointerProperty(type=EASYSCATTER_PG_settings)
    bpy.types.Object.easy_mesh_scatter_slots = CollectionProperty(type=EASYSCATTER_PG_slot)
    bpy.types.Object.easy_mesh_scatter_active_slot = IntProperty(
        name="Active Scatter Slot",
        default=0,
        min=0,
    )
    _reference_counts = _current_reference_counts()
    blend_data = _available_blend_data()
    if blend_data is not None:
        for target in blend_data.objects:
            if target.type == "MESH":
                _ensure_first_slot(target)
    if _depsgraph_reference_changed not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_depsgraph_reference_changed)
    for handler_list in (bpy.app.handlers.load_post, bpy.app.handlers.save_post):
        if _file_reference_changed not in handler_list:
            handler_list.append(_file_reference_changed)


def unregister():
    if _depsgraph_reference_changed in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_depsgraph_reference_changed)
    for handler_list in (bpy.app.handlers.load_post, bpy.app.handlers.save_post):
        if _file_reference_changed in handler_list:
            handler_list.remove(_file_reference_changed)
    del bpy.types.Object.easy_mesh_scatter
    del bpy.types.Object.easy_mesh_scatter_slots
    del bpy.types.Object.easy_mesh_scatter_active_slot
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()