# eka-particleScatter

eka-particleScatter is a Blender 4.2+ add-on for scattering an object, or random objects from a collection, across a mesh. It creates a nondestructive Geometry Nodes modifier and uses instances by default for efficient Eevee and Cycles rendering.

## Interface

![eka-particleScatter Blender sidebar](Blender-eka-particleScatter/docs/eka-particleScatter-ui.png)

## Features

- Multiple named scatter slots with independent targets and sources
- Surface density and repeatable random seed
- One-click generation of a new seed pattern
- Optional minimum point spacing to reduce clumps and overlap
- Maximum-slope filtering for upward-facing target faces
- Optional hard point limit for memory-safe scattering
- Blue-green-red live density-mask preview
- Adjustable surface-normal offset to prevent buried instances
- Independent viewport density percentage for responsive editing
- Uniform random scale range
- Independent local X, Y, and Z rotation ranges
- Explicit target-surface selection or the modifier object's own mesh
- Automatic alignment to the target surface normals
- Single-object or random collection instancing
- Continuous red-to-blue density mask with Weight Paint and Edit Mode controls
- Independent viewport and render visibility
- Optional original surface output and instance realization
- In-place node-graph upgrades without duplicate modifiers

## Install

1. Use `Blender-eka-particleScatter/dist/eka-particleScatter-1.5.7.zip`.
2. In Blender, open **Edit > Preferences > Add-ons**.
3. Open the menu and choose **Install from Disk**, then select the ZIP.
4. Enable **eka-particleScatter** if Blender does not enable it automatically.

## Use

1. Select the mesh object that will own the scatter modifier.
2. Open the 3D Viewport sidebar with `N`, then choose the **eka-particleScatter** tab.
3. Use **Scatter Slots** to create independent scatter setups. Each slot has its own target, source, density, mask, scale, and rotation settings.
4. In **Target Surface**, choose the mesh that should receive the scatter. Leave it empty to use the selected object.
5. Pick one source object or a source collection.
6. Set density, seed, scale, and rotation ranges.
7. Click **Add Scatter**. Later changes update the selected slot immediately.

Select a slot in the list to edit its settings, then click **Add Scatter** for
each new slot. All enabled slots scatter together; changing or removing one
does not replace the others, even with **Keep Surface** disabled or **Realize
Instances** enabled. Adding a slot to an existing single-scatter setup puts the
original setup in **Scatter Slot 1** so it remains selectable.
Each added slot has its own viewport and render toggles directly in the slot
list. Updating or upgrading a scatter preserves these visibility settings.
Slot settings and modifier bindings survive saving and reopening a `.blend`
file, including renamed scatter modifiers.
After updating the add-on, select each existing slot and click **Upgrade
Scatter** if shown to rebuild its older node graph.

The target object is referenced in the node graph without changing its mesh. If
the target is different from the modifier object, selecting it automatically
disables **Keep Surface** to avoid duplicating the visible target. You can
re-enable it when a second copy is intentional.

The object and collection pickers search Blender's current live data. Objects
created after opening the panel appear automatically; use the refresh button
beside **Target Surface** if Blender has not redrawn the picker yet. References
are also refreshed automatically after loading or saving a Blender file.

Open **Advanced** under Distribution to reduce **Viewport Density** without changing final-render density, enforce a **Minimum Distance** between points, or move instances away from the mesh with **Surface Offset**. The refresh button beside **Seed** generates another deterministic layout.

The same **Advanced** area includes **Limit by Slope**, which keeps only faces
whose normals are no steeper than the configured upward angle, and **Limit
Point Count**, which prevents dense settings from producing more than the
chosen maximum. The estimate above Advanced is an unmasked upper bound based on
target area and density.

### Full-surface coverage

Scatter uses every mesh face by default, including vertical faces and the
underside of closed objects. Disable **Limit by Slope** and **Use Density Mask**
for unrestricted coverage. A circle must be filled (Edit Mode: select its rim
and press `F`); an edge-only circle has no surface to scatter on.

Version 1.5.3 fixes scatter positions collapsing toward the origin on scaled
hosts. Point limits now take a seeded random subset across all faces instead
of keeping only the first mesh region. Existing slots need **Upgrade Scatter**
after installing the update. Density and spacing still use the host's local
mesh units; raise density if a heavily scaled surface looks sparse.

### Scatter slots

Scatter slots never create, delete, rename, replace, or unlink objects from the
scene. They only add or remove their own Geometry Nodes modifiers on the
selected scatter host. Source objects and collections remain ordinary Blender
objects and collections, and can be used independently outside the scatter.

**Add Slot** immediately creates an independent scatter modifier and copies
the current slot settings. Choose a different object or collection, density,
seed, mask, scale, and rotation for it, then update the slot. Each slot can be
selected independently, removed with the trash button, hidden in the viewport,
or hidden from final renders. Slots remain independent on save and reload.

## Source Size

**Random Scale** uses each source object's existing size, including unapplied
object scale, as the reference: **1** keeps that size, **2** doubles it, and
**0.5** halves it. Set Minimum and Maximum to the same value for a fixed size,
or use different values for random sizes within the range. Scaling the scatter
host does not multiply the source size again.

For collections, each child's own size is the reference. Child locations and
rotations are reset for placement, but their scales are preserved. Size changes
scale all axes uniformly; **Surface Offset** separately moves the scatter along
the surface normal and accepts negative values for inward placement.

## Density Mask

Enable **Use Density Mask** to multiply the main **Density** value by a vertex weight at every point on the surface:

- Red / weight 1 uses the full density.
- Green and yellow / intermediate weights use partial density.
- Blue / weight 0 produces no scattered points.

For smooth gradients, click **Paint Density** and paint with Blender's Weight Paint brush. Click **Finish Painting** when done.

For precise mesh regions, click **Edit Weights**. Select vertices, edges, or faces in Edit Mode, set **Density Weight**, then click **Assign to Selected**. The **Blue 0**, **Mid 0.5**, and **Red 1** buttons provide quick values. Click **Finish Editing** when done. **Invert** swaps high- and low-density areas.

When a target is selected, the add-on lists its existing vertex groups and uses
the selected group for the mask. **Paint Target** and **Edit Target** temporarily
activate the target mesh; finishing returns selection to the object that owns
the scatter modifier.

Enable **Preview Density Mask** to show a non-destructive blue, green, and red
surface overlay directly on the selected target: blue is no density, green is
half density, and red is full density.

![Density mask editing in Blender](Blender-eka-particleScatter/docs/eka-particleScatter-density-mask.png)

## Rendering Notes

- Source materials are preserved and work in Eevee and Cycles.
- Instances stay lightweight unless **Realize Instances** is enabled.
- **Realize Instances** can use substantial memory on dense scatters; keep it disabled unless real geometry is required.
- The add-on does not change the scene's render engine, color management, lighting, or output settings.
- Put source objects in a hidden collection if they should not appear separately in the final render.
- Place each source object's origin where it should touch the surface. Applying its scale is not required for source-relative sizing.
