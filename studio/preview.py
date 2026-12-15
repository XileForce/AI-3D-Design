"""Engineering renders. PyVista uses the system OpenGL device (the RTX 5080)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw, ImageFont

from studio.design import Design
from studio.geometry import bounding_size, half_section
from studio.exporting import export_component_stl

pyvista_started = False


def _configure_pyvista() -> None:
    global pyvista_started
    if pyvista_started:
        return
    pv.OFF_SCREEN = True
    pv.global_theme.anti_aliasing = "msaa"
    pv.global_theme.multi_samples = 8
    pyvista_started = True


def _font(size: int) -> ImageFont.ImageFont:
    arial = Path(r"C:\Windows\Fonts\arial.ttf")
    if arial.is_file():
        return ImageFont.truetype(str(arial), size=size)
    return ImageFont.load_default()


def _mesh_from_stl(path: Path) -> pv.PolyData:
    mesh = pv.read(path)
    if not isinstance(mesh, pv.PolyData):
        mesh = mesh.extract_surface()
    return mesh


def _render(
    meshes: list[tuple[pv.PolyData, str]],
    path: Path,
    *,
    direction: tuple[float, float, float],
    up: tuple[float, float, float],
    parallel: bool,
    size: tuple[int, int],
    caption: str,
) -> None:
    _configure_pyvista()
    plotter = pv.Plotter(off_screen=True, window_size=size)
    plotter.set_background("#f4f1ea")
    for mesh, color in meshes:
        plotter.add_mesh(
            mesh,
            color=color,
            smooth_shading=False,
            specular=0.35,
            diffuse=0.85,
            ambient=0.18,
        )
    plotter.add_axes(line_width=2, labels_off=False)
    if parallel:
        plotter.enable_parallel_projection()
    center = np.array(plotter.center)
    direction_v = np.array(direction, dtype=float)
    direction_v = direction_v / np.linalg.norm(direction_v)
    span = float(np.max(plotter.bounds[1::2]) - np.min(plotter.bounds[0::2]))
    distance = max(span * 2.4, 20.0)
    plotter.camera.up = up
    plotter.camera.focal_point = center
    plotter.camera.position = center + direction_v * distance
    plotter.reset_camera()
    plotter.camera.zoom(1.15)
    plotter.show_bounds(
        grid=False,
        location="outer",
        ticks="both",
        font_size=11,
        color="#243036",
        xtitle="X mm",
        ytitle="Y mm",
        ztitle="Z mm",
        use_2d=False,
        padding=0.08,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    plotter.screenshot(path)
    plotter.close()
    _caption(path, caption)


def _caption(path: Path, text: str) -> None:
    image = Image.open(path).convert("RGB")
    draw = ImageDraw.Draw(image)
    font = _font(22)
    margin = 12
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    box = (margin, margin, margin + (right - left) + 16, margin + (bottom - top) + 10)
    draw.rounded_rectangle(box, radius=6, fill=(255, 255, 255))
    draw.text((margin + 8, margin + 4), text, fill=(24, 36, 42), font=font)
    image.save(path)


ORTHO = {
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0), True),
    "rear": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), True),
    "side": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), True),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), True),
    "isometric": ((1.0, -1.0, 0.85), (0.0, 0.0, 1.0), False),
}


def render_design(
    design: Design,
    stl_paths: dict[str, Path],
    preview_dir: Path,
    *,
    image_size: tuple[int, int],
    linear: float,
    angular: float,
) -> list[Path]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    loaded = [( _mesh_from_stl(stl_paths[part.name]), part.color) for part in design.printable_parts()]
    written: list[Path] = []
    size_bits = []
    for part in design.printable_parts():
        sx, sy, sz = bounding_size(part.shape)
        size_bits.append(f"{part.name} {sx:.1f} x {sy:.1f} x {sz:.1f} mm")
    summary = " | ".join(size_bits)

    for name, (direction, up, parallel) in ORTHO.items():
        path = preview_dir / f"{name}.png"
        _render(
            loaded,
            path,
            direction=direction,
            up=up,
            parallel=parallel,
            size=image_size,
            caption=f"{design.name}  {name}  {summary}",
        )
        written.append(path)

    if design.exploded_mm and len(loaded) > 1:
        exploded: list[tuple[pv.PolyData, str]] = []
        for part, (mesh, color) in zip(design.printable_parts(), loaded, strict=True):
            shift = design.exploded_mm.get(part.name, (0.0, 0.0, 0.0))
            moved = mesh.copy()
            moved.translate(shift, inplace=True)
            exploded.append((moved, color))
        path = preview_dir / "exploded.png"
        _render(
            exploded,
            path,
            direction=ORTHO["isometric"][0],
            up=ORTHO["isometric"][1],
            parallel=False,
            size=image_size,
            caption=f"{design.name}  exploded",
        )
        written.append(path)

    if design.section and design.printable_parts():
        target = max(design.printable_parts(), key=lambda part: part.shape.volume)
        section_shape = half_section(target.shape)
        section_path = preview_dir / f"_section_{target.name}.stl"
        from studio.design import Component

        temporary = Component(target.name, section_shape, target.material, target.color)
        export_component_stl(temporary, section_path, linear, angular)
        path = preview_dir / "section.png"
        _render(
            [(_mesh_from_stl(section_path), target.color)],
            path,
            direction=(1.0, -0.7, 0.45),
            up=(0.0, 0.0, 1.0),
            parallel=False,
            size=image_size,
            caption=f"{design.name}  section through {target.name}",
        )
        written.append(path)
        section_path.unlink(missing_ok=True)

    contact = _contact_sheet(written, preview_dir / "contact_sheet.png")
    written.append(contact)
    return written


def render_mesh_contact_sheet(
    stl_path: Path,
    preview_dir: Path,
    name: str,
    *,
    image_size: tuple[int, int] = (960, 720),
    color: str = "#C8C2B8",
) -> list[Path]:
    """Render untextured front, side, rear, and isometric views plus a contact sheet."""
    preview_dir.mkdir(parents=True, exist_ok=True)
    pv_mesh = _mesh_from_stl(stl_path)
    bounds = pv_mesh.bounds
    sx = bounds[1] - bounds[0]
    sy = bounds[3] - bounds[2]
    sz = bounds[5] - bounds[4]
    summary = f"{sx:.1f} x {sy:.1f} x {sz:.1f} mm"
    written: list[Path] = []
    for view_name in ("front", "side", "rear", "isometric"):
        direction, up, parallel = ORTHO[view_name]
        path = preview_dir / f"{view_name}.png"
        _render(
            [(pv_mesh, color)],
            path,
            direction=direction,
            up=up,
            parallel=parallel,
            size=image_size,
            caption=f"{name}  {view_name}  {summary}",
        )
        written.append(path)
    contact = _contact_sheet(written, preview_dir / "contact_sheet.png")
    written.append(contact)
    return written


def _contact_sheet(paths: list[Path], destination: Path) -> Path:
    images = [Image.open(path).convert("RGB") for path in paths if path.name != "contact_sheet.png"]
    if not images:
        raise RuntimeError("No preview images to combine.")
    columns = 3
    thumb_w = 640
    rows = (len(images) + columns - 1) // columns
    thumbs = []
    for image in images:
        ratio = thumb_w / image.width
        thumbs.append(image.resize((thumb_w, int(image.height * ratio)), Image.Resampling.LANCZOS))
    thumb_h = max(image.height for image in thumbs)
    sheet = Image.new("RGB", (columns * thumb_w, rows * thumb_h), (244, 241, 234))
    for index, image in enumerate(thumbs):
        sheet.paste(image, ((index % columns) * thumb_w, (index // columns) * thumb_h))
    sheet.save(destination, quality=95)
    return destination
