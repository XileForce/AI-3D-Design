"""Command line for the modeling workspace.

    .\\.venv\\Scripts\\python.exe -m studio.cli build rounded_tray
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from studio.bambu import open_model, studio_executable
from studio.openscad import find_openscad
from studio.paths import ensure_project_dirs, projects_dir, resolve_project, samples_dir, workspace_root
from studio.pipeline import build_project, load_design
from studio.serve import ensure_viewer


def _python() -> str:
    return sys.executable


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _ensure_ocp_viewer() -> str:
    url = "http://127.0.0.1:3939/"
    if _port_open(3939):
        return url
    subprocess.Popen(
        [_python(), "-m", "ocp_viewer", "--host", "127.0.0.1", "--port", "3939"],
        cwd=str(workspace_root()),
    )
    for _ in range(40):
        if _port_open(3939):
            return url
        time.sleep(0.25)
    raise RuntimeError("OCP Viewer did not open port 3939.")


def _show(project_name: str) -> str:
    url = _ensure_ocp_viewer()
    project = resolve_project(project_name)
    design, _warnings = load_design(project)
    from ocp_viewer import show

    shapes = [part.shape for part in design.parts]
    names = [part.name for part in design.parts]
    show(*shapes, names=names)
    return url


def command_new(name: str) -> Path:
    slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Project name is empty.")
    project = projects_dir() / slug
    if (project / "src" / "design.py").is_file():
        raise FileExistsError(f"{project} already exists.")
    ensure_project_dirs(project)
    (project / "src" / "design.py").write_text(_TEMPLATE.format(slug=slug), encoding="utf-8")
    (project / "references" / "PUT_REFERENCE_IMAGES_HERE.txt").write_text(
        "Drop photographs or sketches in this folder. Tell the chat they are here.\n",
        encoding="utf-8",
    )
    return project


def command_build(name: str, quality: str, force: bool) -> int:
    summary = build_project(name, quality=quality, force=force)
    print(f"Design: {summary['design']}")
    print(f"Result: {summary['result']}")
    if summary.get("cached"):
        print("Used the existing export. Pass --force to regenerate.")
    else:
        print(f"STEP:  {summary['step']}")
        print(f"3MF:   {summary['threemf']}")
        for part_name, path in summary["stl"].items():
            print(f"STL:   {part_name}  {path}")
        print(f"Report: {summary['validation']}")
    project = Path(summary["project"])
    url = ensure_viewer(project, open_browser=False)
    print(f"Viewer: {url}")
    return 0 if summary["result"] == "pass" else 1


def command_doctor() -> int:
    from build123d import Box, export_step, export_stl

    print(f"Python: {_python()}")
    box = Box(10, 20, 5)
    print(f"build123d box volume: {box.volume:.2f} (expected 1000)")
    cache = workspace_root() / ".cache" / "doctor"
    cache.mkdir(parents=True, exist_ok=True)
    stl = cache / "box.stl"
    step = cache / "box.step"
    export_stl(box, stl, tolerance=0.05, angular_tolerance=0.2)
    export_step(box, step)
    print(f"Exported {stl.name} ({stl.stat().st_size} bytes) and {step.name}")
    bambu = studio_executable()
    print(f"Bambu Studio: {bambu if bambu else 'NOT FOUND'}")
    openscad = find_openscad()
    print(f"OpenSCAD: {openscad if openscad else 'not installed (optional)'}")
    try:
        import ocp_viewer
        import ocp_vscode

        print(f"ocp_viewer {ocp_viewer.__version__}, ocp_vscode {ocp_vscode.__version__}")
    except Exception as exc:
        print(f"Viewer packages: {exc}")
        return 1
    from components.fasteners import external_iso_thread

    thread = external_iso_thread(6, 1, 6, simple=False)
    solids = list(thread.solids())
    valid = bool(thread.is_valid) and len(solids) == 1
    volume = float(thread.volume)
    print(f"ISO threaded rod M6x1 x 6 mm: valid={valid}, solids={len(solids)}, volume={volume:.1f} mm^3")
    if abs(box.volume - 1000) > 1 or not stl.is_file() or not valid or volume < 80:
        return 1
    if bambu is None:
        print("Doctor failed because Bambu Studio is required for this workspace.")
        return 1
    print("Environment is ready.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parametric design workspace for the Bambu Lab H2D.")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="Generate, validate, render, and export a design")
    build.add_argument("project")
    build.add_argument("--quality", choices=("draft", "final"), default="final")
    build.add_argument("--force", action="store_true")

    new = sub.add_parser("new", help="Create a project under projects/")
    new.add_argument("name")

    view = sub.add_parser("view", help="Open the browser viewer and push geometry to OCP Viewer")
    view.add_argument("project")

    serve = sub.add_parser("serve", help="Open the browser viewer for an existing build")
    serve.add_argument("project")

    opened = sub.add_parser("open", help="Open the 3MF in Bambu Studio without printing")
    opened.add_argument("project")

    sub.add_parser("doctor", help="Check the CAD kernel, exports, thread engine, and Bambu Studio")
    sub.add_parser("samples", help="List the sample designs")

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            return command_build(args.project, args.quality, args.force)
        if args.command == "new":
            project = command_new(args.name)
            print(project)
            return 0
        if args.command == "serve":
            print(ensure_viewer(resolve_project(args.project), open_browser=True))
            return 0
        if args.command == "view":
            project = resolve_project(args.project)
            print(ensure_viewer(project, open_browser=True))
            print(_show(args.project))
            return 0
        if args.command == "open":
            project = resolve_project(args.project)
            models = sorted((project / "exports" / "3mf").glob("*.3mf"))
            if not models:
                print("No 3MF yet. Build the design first.", file=sys.stderr)
                return 1
            print(open_model(models[0]))
            return 0
        if args.command == "doctor":
            return command_doctor()
        if args.command == "samples":
            for path in sorted(samples_dir().glob("*/src/design.py")):
                print(path.parents[1].name)
            return 0
    except Exception as exc:
        print(exc, file=sys.stderr)
        return 1
    return 1


_TEMPLATE = textwrap.dedent(
    '''\
    """Parametric design. Every size is millimeters. Change the parameters, do not bury numbers in the geometry."""

    from studio.design import Component, Design, Parameters
    from studio.geometry import bottom_outer_chamfer, rounded_box

    WARNINGS: list[str] = []

    params = Parameters(
        length=40,
        width=28,
        height=8,
        corner_radius=3,
        bottom_chamfer=0.4,
    )


    def build(p: Parameters) -> Design:
        WARNINGS.clear()
        body = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "{slug}")
        body = bottom_outer_chamfer(body, p.bottom_chamfer, WARNINGS, "{slug}")
        return Design(
            name="{slug}",
            description="Replace this description with the object being made.",
            parts=[
                Component(
                    name="body",
                    shape=body,
                    material="pla",
                    color="#3D7A9A",
                    expected_size_mm=(p.length, p.width, p.height),
                )
            ],
            print_orientation="Largest face on the textured PEI plate.",
            recommended_material="pla",
            parameters=p.as_dict(),
        )
    '''
)


if __name__ == "__main__":
    raise SystemExit(main())
