"""Command line for the modeling workspace.

    .\\.venv\\Scripts\\python.exe -m studio.cli build rounded_tray
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from studio.bambu import discover_studio, open_project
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
    project = resolve_project(project_name)
    if not (project / "src" / "design.py").is_file():
        return "This project has no parametric solid. Use the browser viewer for the mesh."
    url = _ensure_ocp_viewer()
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


def command_build(name: str, quality: str, force: bool, as_json: bool) -> int:
    summary = build_project(name, quality=quality, force=force)
    if summary.get("result") == "fail" and quality in {"balanced", "final", "maximum"}:
        from studio.manufacturing import review_failed_build
        summary = review_failed_build(summary)
    if summary.get("result") == "pass" and quality in {"balanced","final","maximum"}:
        from studio.manufacturing import prepare_project
        summary["slice"] = prepare_project(Path(summary["project"]))
    public = {key: value for key, value in summary.items() if key != "report"}
    if as_json:
        print(json.dumps(public, indent=2))
    else:
        print(f"Design: {summary['design']}")
        print(f"Result: {summary['result']}")
        print(f"Readiness: {summary.get('readiness')}")
        if summary.get("stale"):
            print("The published file is older than the current source.")
        if summary.get("cached"):
            print("Used the existing export. Pass --force to regenerate.")
        else:
            print(f"STEP:  {summary['step']}")
            print(f"3MF:   {summary['threemf']}")
            for part_name, path in summary["stl"].items():
                print(f"STL:   {part_name}  {path}")
            print(f"Report: {summary['validation']}")
        if summary.get("failed_revision"):
            print(f"Failed artifacts: {summary['failed_revision']}")
            print("The last successful export was left in place.")
    project = Path(summary["project"])
    url = ensure_viewer(project, open_browser=False)
    if not as_json:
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
    found = discover_studio()
    bambu = Path(found["executable"]) if found.get("executable") else None
    print(f"Bambu Studio: {bambu if bambu else 'NOT FOUND'}  version {found.get('version')}")
    try:
        from studio.comfy_client import ComfyClient

        stats = ComfyClient().system_stats()
        device = (stats.get("devices") or [{}])[0]
        print(
            f"ComfyUI {stats.get('system', {}).get('comfyui_version')} at 127.0.0.1:8188, "
            f"GPU free {int(device.get('vram_free') or 0) / 1e9:.1f} GB"
        )
    except Exception as exc:
        print(f"ComfyUI: not used by doctor ({exc.__class__.__name__})")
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


def command_generate(args: argparse.Namespace) -> int:
    from studio.generate import generate_from_image, prepare_text_prompt

    if args.prompt and args.image is None:
        if args.height_mm is not None:
            try:
                from studio.orchestrator import run_text_to_3d

                res = run_text_to_3d(
                    args.project,
                    args.prompt,
                    model=args.model,
                    quality=args.quality,
                    height_mm=args.height_mm,
                    seed=args.seed,
                )
                gen = res["generation"]
                print(json.dumps({key: gen[key] for key in ("generation_id", "prompt_id", "readiness", "glb", "seconds")}, indent=2))
                return 0 if gen["readiness"] != "VALIDATION_FAILED" else 1
            except Exception as exc:
                print(json.dumps({"text_to_3d_error": str(exc), **prepare_text_prompt(args.project, args.prompt)}, indent=2))
                return 2
        print(json.dumps(prepare_text_prompt(args.project, args.prompt), indent=2))
        return 2
    if args.image is None:
        print("Pass --image for local 3D generation, or --prompt to record a reference-image prompt.", file=sys.stderr)
        return 2
    metadata = generate_from_image(
        args.project,
        args.image,
        model=args.model,
        quality=args.quality,
        seed=args.seed,
        height_mm=args.height_mm,
    )
    if (metadata.get("mesh") or {}).get("published"):
        from studio.manufacturing import prepare_project
        prepare_project(resolve_project(args.project))
    print(json.dumps({key: metadata[key] for key in ("generation_id", "prompt_id", "readiness", "glb", "seconds")}, indent=2))
    return 0 if metadata["readiness"] != "VALIDATION_FAILED" else 1


def command_import_mesh(args: argparse.Namespace) -> int:
    from studio.meshops import import_and_prepare

    project = resolve_project(args.project) if (Path(args.project) / "project.json").is_file() or (resolve_safe(args.project)) else _ensure_mesh_project(args.project)
    report = import_and_prepare(
        args.mesh,
        project,
        height_mm=args.height_mm,
        y_up_to_z_up=True if args.y_up else None,
    )
    print(json.dumps({"print_stl": report["print_stl"], "report": report["report"], "note": report["note"], "published": report["published"]}, indent=2))
    if args.height_mm is None:
        return 2
    return 0 if report["published"] else 1


def resolve_safe(name: str) -> bool:
    try:
        resolve_project(name)
    except FileNotFoundError:
        return False
    return True


def _ensure_mesh_project(name: str) -> Path:
    from studio.generate import _create_generative_project

    return _create_generative_project(name)


def command_validate_mesh(project: Path) -> int:
    from studio.manifest import open_decision
    from studio.meshops import assess_print_mesh

    decision = open_decision(project)
    path = decision["path"]
    if path is None or not path.is_file():
        print("No published manufacturing file to validate.", file=sys.stderr)
        return 1
    height = None
    manifest_path = project / "project.json"
    if manifest_path.is_file():
        body = json.loads(manifest_path.read_text(encoding="utf-8"))
        dims = body.get("physical_dimensions_mm") or {}
        height = dims.get("height")
    if path.suffix.lower() != ".stl":
        print(f"Published file is {decision['relative']}. CAD validation uses build.")
        return 0 if decision["allowed"] else 1
    report = assess_print_mesh(path, float(height) if height else float(trimesh_height(path)))
    print(report["readiness"])
    print(report["readiness_meaning"])
    return 0 if report["readiness"] != "VALIDATION_FAILED" else 1


def trimesh_height(path: Path) -> float:
    import trimesh

    mesh = trimesh.load(path, force="mesh", process=False)
    return float(mesh.extents[2])


def command_repair(args: argparse.Namespace) -> int:
    from studio.meshops import import_and_prepare

    project = resolve_project(args.project)
    source = _repair_source(project, args.source)
    if source is None:
        print(
            "Pass --source with the generation or mesh to repair. "
            "This command does not pick the first file in a folder.",
            file=sys.stderr,
        )
        return 1
    report = import_and_prepare(
        source,
        project,
        height_mm=args.height_mm,
        y_up_to_z_up=True if args.y_up else None,
    )
    print(report["report"])
    print(report["note"])
    return 0 if report["published"] or args.height_mm is None else 1


def _repair_source(project: Path, requested: str) -> Path | None:
    if requested:
        path = Path(requested)
        if not path.is_file():
            path = project / requested
        return path if path.is_file() else None
    from studio.manifest import read_manifest

    relative = read_manifest(project).get("published_input") or ""
    if relative and (project / relative).is_file():
        return project / relative
    originals = [path for path in (project / "meshes" / "original").glob("*") if path.is_file()]
    generations = [path for path in (project / "generations").glob("*/input.*") if path.is_file()]
    choices = originals or generations
    if len(choices) == 1:
        return choices[0]
    return None


def command_orient(args: argparse.Namespace) -> int:
    import trimesh

    from studio.orient import compare_orientations, explain

    project = resolve_project(args.project)
    if args.stl:
        path = Path(args.stl)
    else:
        found = sorted((project / "exports" / "stl").glob("*.stl"))
        if not found:
            print("No STL to orient.", file=sys.stderr)
            return 1
        path = found[0]
    mesh = trimesh.load(path, force="mesh", process=False)
    rows = compare_orientations(mesh)
    print(explain(rows))
    print(json.dumps(rows, indent=2))
    return 0


def command_compare(project_name: str) -> int:
    project = resolve_project(project_name)
    archive = project / "archive"
    if not archive.is_dir():
        print("No revisions yet.")
        return 0
    for path in sorted(archive.rglob("summary.txt")):
        print(path.parent.relative_to(archive).as_posix())
        print(path.read_text(encoding="utf-8").strip())
    return 0


def command_benchmark(args: argparse.Namespace) -> int:
    import subprocess

    completed = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    print(completed.stdout.strip() or "nvidia-smi did not return a GPU.")
    print("Benchmark images, if present, are in benchmarks/references.")
    if not getattr(args, "run", False):
        print("A model comparison is not run unless --run is passed. It does not download weights or call a remote API.")
        return 0
    from studio.benchmark import run_benchmark

    stages = [args.stage] if getattr(args, "stage", None) else None
    result = run_benchmark(stages=stages, seed=args.seed, resume=not args.no_resume)
    print(json.dumps({"completed": len(result.get("runs", {}))}, indent=2))
    return 0


def command_slice(args: argparse.Namespace) -> int:
    import json
    from studio.manufacturing import project_brief, prepare_project
    from studio.intent import DesignBrief

    project = resolve_project(args.project)
    brief = DesignBrief(description=project.name) if args.ignore_plan else project_brief(project)
    if args.material:
        brief.material = args.material
        brief.material_preferences = [args.material]
    if args.nozzle is not None:
        brief.nozzle_mm = args.nozzle
    if args.support_policy:
        brief.support_policy = args.support_policy
    elif args.supports:
        brief.support_policy = "automatic"
    if getattr(args, "quantity", None) is not None:
        brief.print_quantity = max(1, int(args.quantity))
        brief.expected_production_quantity = brief.print_quantity
        brief.expected_repeat_jobs = brief.print_quantity
    if getattr(args, "urgency", None) is not None:
        brief.preparation_urgency = args.urgency
    if getattr(args, "filament_cost_per_kg", None) is not None:
        brief.filament_cost_per_kg = float(args.filament_cost_per_kg)
    report = prepare_project(project, brief, force=args.force, nozzle_mm=args.nozzle,
                             layer_height_mm=args.layer_height, wall_loops=args.walls,
                             infill_density_pct=args.infill, supports=args.supports or None,
                             manufacturing_engine=getattr(args, "engine", None),
                             manufacturing_effort=getattr(args, "effort", None),
                             max_trials=getattr(args, "max_trials", None),
                             max_seconds=getattr(args, "max_seconds", None))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        st = report["stats"]
        print(f"Project: {report['project']}")
        print(f"Slicer:  Bambu Studio {report['slicer_version']} ({'cached' if report.get('cached') else str(report['elapsed_s']) + 's'})")
        print(f"3MF:     {report['sliced_3mf']}")
        print(f"Layers:  {st['layer_count']}  |  Time: {st.get('prediction_human')}  |  Filament: {st.get('filament_grams')} g ({st.get('filament_meters')} m)")
        print(f"Supports used: {st.get('support_used')}  |  Nozzles: {st.get('nozzle_diameters')}")
        opt = report.get("optimization") or {}
        routing = opt.get("routing") or {}
        econ = opt.get("economics") or {}
        if routing.get("selected_strategy"):
            print(f"Strategy: {routing['selected_strategy']} ({opt.get('stopping_reason')})")
        if econ.get("quantity", 1) > 1 and econ.get("estimated_total_print_time_saved_s") is not None:
            print(f"Batch ({econ['quantity']} copies): est. saved {econ['estimated_total_print_time_saved_s']}s, net {econ.get('net_time_benefit_s')}s")
        print("Readiness: SLICE_VERIFIED (no print job was sent; physical quality/fit requires test print).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parametric design workspace for the Bambu Lab H2D.")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="Generate, validate, render, and export a design")
    build.add_argument("project")
    build.add_argument("--quality", choices=("draft", "fast", "balanced", "final", "maximum"), default="final")
    build.add_argument("--force", action="store_true")
    build.add_argument("--json", action="store_true")

    new = sub.add_parser("new", help="Create a project under projects/")
    new.add_argument("name")

    view = sub.add_parser("view", help="Open the browser viewer and push geometry to OCP Viewer")
    view.add_argument("project")

    serve = sub.add_parser("serve", help="Open the browser viewer for an existing build")
    serve.add_argument("project")

    opened = sub.add_parser("open", help="Open the 3MF in Bambu Studio without printing")
    opened.add_argument("project")
    opened.add_argument("--diagnostic", action="store_true", help="Open a failed or stale file for inspection")

    sub.add_parser("doctor", help="Check the CAD kernel, exports, thread engine, and Bambu Studio")
    viewer_cmd = sub.add_parser("viewer", help="Check, restart, or stop the local web viewer server.")
    viewer_cmd.add_argument("action", choices=("status", "restart", "stop"))
    viewer_cmd.add_argument("--port", type=int, default=8765)
    viewer_cmd.add_argument("--force", action="store_true")
    sub.add_parser("samples", help="List the sample designs")

    validate = sub.add_parser("validate", help="Rebuild only when the published files are out of date")
    validate.add_argument("project")
    validate.add_argument("--quality", default="final")

    generate = sub.add_parser("generate", help="Local image-to-3D through ComfyUI, or record a text prompt")
    generate.add_argument("project")
    generate.add_argument("--model", choices=("pixal3d", "trellis2"), default="pixal3d")
    generate.add_argument("--quality", default="balanced")
    generate.add_argument("--image", type=Path)
    generate.add_argument("--prompt", default="")
    generate.add_argument("--height-mm", type=float)
    generate.add_argument("--seed", type=int, default=1)

    imported = sub.add_parser("import-mesh", help="Copy a mesh, repair it, and scale it when a height is given")
    imported.add_argument("project")
    imported.add_argument("mesh", type=Path)
    imported.add_argument("--height-mm", type=float)
    imported.add_argument("--y-up", action="store_true")

    repair = sub.add_parser("repair", help="Repair one stored mesh. Pass --source when more than one exists.")
    repair.add_argument("project")
    repair.add_argument("--source", default="")
    repair.add_argument("--height-mm", type=float)
    repair.add_argument("--y-up", action="store_true", help="Rotate a Y-up source such as an unconverted glTF once.")

    orient = sub.add_parser("orient", help="Compare a few print orientations for an STL")
    orient.add_argument("project")
    orient.add_argument("--stl", default="")

    restore = sub.add_parser("restore", help="Put an archived revision back")
    restore.add_argument("project")
    restore.add_argument("revision")

    bench = sub.add_parser("benchmark", help="Show the local GPU, or pass --run for opt-in model comparison.")
    bench.add_argument("--run", action="store_true", help="Run the opt-in local GPU benchmark.")
    bench.add_argument("--stage", type=int, choices=(1, 2, 3), help="Run only one benchmark stage.")
    bench.add_argument("--seed", type=int, default=1)
    bench.add_argument("--no-resume", action="store_true")
    slice_cmd = sub.add_parser("slice", help="Slice a validated model headlessly with Bambu Studio for the H2D.")
    slice_cmd.add_argument("project")
    slice_cmd.add_argument("--nozzle", type=float)
    slice_cmd.add_argument("--layer-height", type=float)
    slice_cmd.add_argument("--material")
    from studio.intent import VALID_SUPPORT_POLICIES
    slice_cmd.add_argument("--support-policy", choices=sorted(VALID_SUPPORT_POLICIES))
    slice_cmd.add_argument("--supports", action="store_true")
    slice_cmd.add_argument("--infill", type=int, default=None)
    slice_cmd.add_argument("--walls", type=int, default=None)
    slice_cmd.add_argument("--force", action="store_true")
    slice_cmd.add_argument("--ignore-plan", action="store_true")
    slice_cmd.add_argument("--json", action="store_true")
    slice_cmd.add_argument("--effort", choices=("automatic", "quick", "standard", "exceptional"), default=None)
    from studio.optimizer.flags import ENGINES
    slice_cmd.add_argument("--engine", choices=ENGINES)
    slice_cmd.add_argument("--quantity", type=int, default=None)
    slice_cmd.add_argument("--urgency", choices=("immediate", "balanced", "background"), default=None)
    slice_cmd.add_argument("--filament-cost-per-kg", type=float, default=None)
    slice_cmd.add_argument("--objective", default=None)
    slice_cmd.add_argument("--max-trials", type=int, default=None)
    slice_cmd.add_argument("--max-seconds", type=float, default=None)
    optimize = sub.add_parser("optimize", help="Prepare with the shared manufacturing optimizer.")
    optimize.add_argument("project")
    optimize.add_argument("--effort", choices=("automatic", "quick", "standard", "exceptional"), default="standard")
    optimize.add_argument("--engine", choices=ENGINES)
    optimize.add_argument("--quantity", type=int, default=None)
    optimize.add_argument("--urgency", choices=("immediate", "balanced", "background"), default=None)
    optimize.add_argument("--filament-cost-per-kg", type=float, default=None)
    optimize.add_argument("--objective", default=None)
    optimize.add_argument("--max-trials", type=int, default=None)
    optimize.add_argument("--max-seconds", type=float, default=None)
    optimize.add_argument("--json", action="store_true")
    opt_cancel = sub.add_parser("optimize-cancel", help="Ask a running optimization to stop after the current trial.")
    opt_cancel.add_argument("project")
    opt_resume = sub.add_parser("optimize-resume", help="Resume a compatible optimization journal.")
    opt_resume.add_argument("project")
    opt_resume.add_argument("--effort", choices=("automatic", "quick", "standard", "exceptional"), default="standard")
    opt_resume.add_argument("--engine", choices=ENGINES)
    opt_resume.add_argument("--json", action="store_true")
    observe = sub.add_parser("observe", help="Read-only printer observation. Does not start or change a print.")
    observe.add_argument(
        "observe_action",
        choices=("capabilities", "status", "snapshot", "start", "stop", "history", "health", "inspect", "sessions", "diagnostics", "review"),
    )
    observe.add_argument("--root", default=None, help="Override local observation storage directory.")
    observe.add_argument("--occurrence", default=None, help="Occurrence ID for history/inspect.")
    observe.add_argument("--model", default="qwen3.5:9b", help="Local Ollama model name.")
    observe.add_argument("--resource-mode", default=None, help="Optional resource mode override.")
    observe.add_argument("--limit", type=int, default=20)
    observe.add_argument("--export", default=None, help="Write a redacted occurrence review JSON.")
    observe.add_argument("--skip-model", action="store_true", help="Run deterministic quality checks only.")
    hardware = sub.add_parser("hardware", help="Report local GPU capability without loading model weights.")
    hardware.add_argument("hardware_action", nargs="?", choices=("capabilities",), default="capabilities")
    verify = sub.add_parser("verify", help="Independent evidence-derived verification and negative acceptance audit.")
    verify.add_argument(
        "verify_target",
        nargs="?",
        choices=("evidence", "schema", "integrity", "observer", "camera", "vision", "feedback", "browser", "optimizer", "manufacturing", "safety", "acceptance", "mutations", "all"),
        default="acceptance",
    )
    verify.add_argument("--campaign", default=None, help="Optional campaign ID compatibility filter.")
    verify.add_argument("--registry", default=None, help="Path to execution receipts JSONL/JSON.")
    verify.add_argument("--protocol", default=None, help="Optional protocol or campaign manifest JSON.")
    verify.add_argument("--strict", action="store_true", help="Strict evidence semantics; limitations do not downgrade failures.")
    verify.add_argument("--audit-only", action="store_true", help="Read-only audit. Without --strict returns 0 after a cleanly completed audit even if evidence fails; with --strict returns deterministic evidence semantics.")
    verify.add_argument("--output", default=None, help="Optional path for the structured JSON verification report.")
    verify.add_argument("--local-artifacts", action="store_true", help="Use FULL_LOCAL_VERIFICATION (the default).")
    verify.add_argument("--sanitized", action="store_true", help="Use SANITIZED_INDEPENDENT_REVIEW.")
    verify.add_argument("--explain", action="store_true", help="Print actionable Verdict/Verified/Missing/Conflicting/Next-action explanations.")
    verify.add_argument("--negative", action="store_true", help="Run the 170-case Track 8C.2 deterministic negative acceptance mutation suite.")
    verify.add_argument("--json", action="store_true")
    experience = sub.add_parser("experience", help="Record local physical print feedback. Does not print or change calibration.")
    experience.add_argument("action", choices=("feedback", "history", "summary", "export", "import", "delete"))
    experience.add_argument("--project", default="")
    experience.add_argument("--rating", default=None)
    experience.add_argument("--text", default="")
    experience.add_argument("--revision", default=None)
    experience.add_argument("--store", default=None)
    experience.add_argument("--print-id", default=None)
    experience.add_argument("--file", dest="experience_file", default=None)
    experience.add_argument("--json", action="store_true")
    outcome = sub.add_parser("outcome", help="Record a physical print outcome for a prepared artifact.")
    outcome.add_argument("project")
    outcome.add_argument("--notes", default="")
    outcome.add_argument("--status", default=None)
    outcome.add_argument("--material", default=None)
    outcome.add_argument("--nozzle", type=float, default=None)
    outcome.add_argument("--fit", default=None)
    outcome.add_argument("--geometry-checksum", default=None)
    outcome.add_argument("--slice-checksum", default=None)
    knowledge = sub.add_parser("knowledge", help="Show manufacturing knowledge or write a research request.")
    knowledge.add_argument("action", choices=("show", "request"))
    knowledge.add_argument("topic", nargs="?", default="")
    bench_mfg = sub.add_parser("manufacturing-benchmark", help="Run the synthetic manufacturing optimizer benchmark.")
    bench_mfg.add_argument("--budget", type=int, default=8)
    compare = sub.add_parser("compare", help="List archived revisions")
    compare.add_argument("project")
    export_cmd = sub.add_parser("export", help="Print the published export paths")
    export_cmd.add_argument("project")
    psetup = sub.add_parser("printer-setup", help="Configure local read-only H2D or Home Assistant credentials outside the repo")
    psetup.add_argument("--host", default=None, help="Printer LAN IP for read-only MQTT")
    psetup.add_argument("--serial", default=None, help="Printer serial number")
    psetup.add_argument("--access-code", default=None, help="Printer LAN access code (stored outside repo)")
    psetup.add_argument("--ha-url", default=None, help="Home Assistant base URL")
    psetup.add_argument("--ha-token", default=None, help="Home Assistant long-lived token (stored outside repo)")
    psetup.add_argument("--status", action="store_true", help="Show credential status without exposing secrets")

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            return command_build(args.project, args.quality, args.force, args.json)
        if args.command == "validate":
            project = resolve_project(args.project)
            if not (project / "src" / "design.py").is_file():
                return command_validate_mesh(project)
            return command_build(args.project, args.quality, False, False)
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
            from studio.manufacturing import open_prepared_with_recheck
            result = open_prepared_with_recheck(project, lambda p: open_project(p, diagnostic=args.diagnostic))
            if not result["opened"]:
                raise RuntimeError(str(result["mismatches"]))
            print(result["path"])
            print("Bambu Studio was asked to open the file. No print was started.")
            return 0
        if args.command == "generate":
            return command_generate(args)
        if args.command == "import-mesh":
            return command_import_mesh(args)
        if args.command == "repair":
            return command_repair(args)
        if args.command == "orient":
            return command_orient(args)
        if args.command == "restore":
            from studio.revisions import restore_revision

            project = resolve_project(args.project)
            print(restore_revision(project, args.revision))
            print("Restored. Build the project again before treating it as current.")
            return 0
        if args.command == "compare":
            return command_compare(args.project)
        if args.command == "export":
            from studio.manifest import open_decision

            project = resolve_project(args.project)
            decision = open_decision(project)
            if not decision["allowed"]:
                print(f"Warning: {decision['detail']}", file=sys.stderr)
            for folder in ("step", "stl", "3mf", "obj", "glb"):
                root = project / "exports" / folder
                if root.is_dir():
                    for path in sorted(root.rglob("*")):
                        if path.is_file():
                            print(path)
            return 0
        if args.command == "slice":
            if args.objective:
                from studio.intent import normalize_manufacturing_objective
                brief_objective = normalize_manufacturing_objective(args.objective)
            else:
                brief_objective = None
            if brief_objective:
                project = resolve_project(args.project)
                from studio.manufacturing import project_brief
                saved = project_brief(project)
                saved.manufacturing_objective = brief_objective
                from studio.intent import persist_design_brief
                persist_design_brief(project, saved)
            return command_slice(args)
        if args.command in {"optimize", "optimize-resume"}:
            args.force = False
            args.ignore_plan = False
            args.nozzle = None
            args.layer_height = None
            args.material = None
            args.support_policy = None
            args.supports = False
            args.infill = None
            args.walls = None
            return command_slice(args)
        if args.command == "optimize-cancel":
            from studio.optimizer.journal import request_cancel
            print(request_cancel(resolve_project(args.project)))
            return 0
        if args.command == "verify":
            from studio.evidence.cli import emit_verification_result, run_verification

            target = "mutations" if args.negative else args.verify_target
            code, payload, explanation = run_verification(
                target,
                registry=args.registry,
                campaign=args.campaign,
                protocol_path=args.protocol,
                strict=args.strict,
                audit_only=args.audit_only,
                local_artifacts=args.local_artifacts,
                sanitized=args.sanitized,
                explain=args.explain,
                output_path=args.output,
            )
            return emit_verification_result(code, payload, explanation, json_output=args.json)
        if args.command == "observe":
            from studio.observation.configuration import default_observation_root, load_config
            from studio.observation.health import build_health_report
            from studio.observation.providers import home_assistant_capabilities, live_status
            from studio.observation.repository import ObservationRepository
            from studio.observation.supervisor import start_observer, stop_observer

            obs_root = Path(args.root) if args.root else default_observation_root()
            action = args.observe_action
            if action == "capabilities":
                from studio.inspection.ollama import list_local_models
                caps = home_assistant_capabilities()
                cfg = load_config(obs_root)
                caps["ollama"] = list_local_models(cfg.ollama_endpoint)
                caps["observation_root_exists"] = obs_root.is_dir()
                caps["resource_mode"] = cfg.resource_mode
                print(json.dumps(caps, indent=2))
                return 0
            if action == "start":
                print(json.dumps(start_observer(obs_root), indent=2))
                return 0
            if action == "stop":
                print(json.dumps(stop_observer(obs_root), indent=2))
                return 0
            if action == "health":
                print(json.dumps(build_health_report(obs_root), indent=2))
                return 0
            if action == "status":
                status = live_status()
                status["observer"] = build_health_report(obs_root)
                print(json.dumps(status, indent=2))
                return 0
            if action == "snapshot":
                from studio.observation.camera import capture_h2d_snapshot
                print(json.dumps(capture_h2d_snapshot(), indent=2))
                return 0
            if action == "sessions":
                repo = ObservationRepository(obs_root)
                print(json.dumps(repo.list_sessions(limit=args.limit), indent=2, default=str))
                return 0
            if action == "review":
                from studio.observation.http import build_review
                if not args.occurrence:
                    print(json.dumps({"error": "occurrence_id required"}, indent=2))
                    return 2
                payload = build_review(obs_root, args.occurrence, redacted=bool(args.export))
                if args.export:
                    Path(args.export).write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
                print(json.dumps(payload, indent=2, default=str))
                return 0 if "error" not in payload else 2
            if action == "history":
                repo = ObservationRepository(obs_root)
                if args.occurrence:
                    print(json.dumps({
                        "session": repo.get_session(args.occurrence),
                        "frames": repo.list_frames(args.occurrence, limit=args.limit),
                        "inspections": repo.list_inspections(args.occurrence, limit=args.limit),
                    }, indent=2, default=str))
                else:
                    print(json.dumps({
                        "sessions": repo.list_sessions(limit=args.limit),
                        "alerts": repo.list_alerts(limit=args.limit),
                    }, indent=2, default=str))
                return 0
            if action == "inspect":
                from studio.inspection.service import inspect_image
                from studio.observation.evidence import store_inspection
                cfg = load_config(obs_root)
                if cfg.resource_mode in {"GAMING", "OBSERVATION_ONLY"}:
                    print(json.dumps({"status": "deferred_policy", "model_calls": 0, "assessment": "INSUFFICIENT_EVIDENCE"}, indent=2))
                    return 0
                if args.occurrence:
                    repo = ObservationRepository(obs_root)
                    frames = [row for row in repo.list_frames(args.occurrence, limit=200) if not row.get("duplicate")]
                    if not frames:
                        print(json.dumps({"error": "No frame is associated with this occurrence."}, indent=2))
                        return 2
                    frame = sorted(frames, key=lambda row: float(row.get("epoch") or 0))[-1]
                    path = obs_root / str(frame.get("relative_path") or "")
                    data = path.read_bytes()
                    import hashlib
                    if hashlib.sha256(data).hexdigest() != frame.get("sha256"):
                        print(json.dumps({"error": "Frame digest does not match the stored occurrence."}, indent=2))
                        return 2
                else:
                    latest = obs_root / "latest.jpg"
                    if not latest.is_file():
                        from studio.observation.camera import capture_h2d_snapshot
                        cap = capture_h2d_snapshot()
                        if not cap.get("saved"):
                            print(json.dumps(cap, indent=2))
                            return 1
                    data = latest.read_bytes()
                result = inspect_image(
                    data,
                    occurrence_id=args.occurrence,
                    resource_mode=args.resource_mode or cfg.resource_mode,
                    run_model=not args.skip_model,
                    endpoint=cfg.ollama_endpoint,
                    model=args.model or cfg.ollama_model,
                    timeout_s=cfg.ollama_timeout_s,
                    retries=cfg.ollama_retries,
                )
                if args.occurrence:
                    store_inspection(obs_root, args.occurrence, result)
                print(json.dumps(result, indent=2, default=str))
                return 0
            if action == "diagnostics":
                from studio.inspection.ollama import list_local_models, query_ollama_ps
                from studio.inspection.resources import compute_resource_policy, sample_gpu_utilization, sample_system_memory
                cfg = load_config(obs_root)
                repo = ObservationRepository(obs_root)
                print(json.dumps({
                    "health": build_health_report(obs_root),
                    "config": cfg.to_dict(),
                    "gpu": sample_gpu_utilization(),
                    "memory": sample_system_memory(),
                    "resource_policy": compute_resource_policy(cfg.resource_mode).to_dict(),
                    "ollama_models": list_local_models(cfg.ollama_endpoint),
                    "ollama_ps": query_ollama_ps(cfg.ollama_endpoint),
                    "session_count": len(repo.list_sessions(limit=200)),
                    "alert_count": len(repo.list_alerts(limit=200)),
                    "printer_commands_issued": 0,
                }, indent=2, default=str))
                return 0
        if args.command == "hardware":
            from studio.inspection.hardware import discover_hardware
            print(json.dumps(discover_hardware(), indent=2))
            return 0
        if args.command == "experience":
            from studio.experience.service import open_store, record_feedback

            store = open_store(args.store, profile="production" if args.store is None else "evaluation")
            if args.action == "summary":
                print(json.dumps(store.learning_summary(), indent=2))
                return 0
            if args.action == "history":
                print(json.dumps(store.history(project_id=args.project or None), indent=2, default=str))
                return 0
            if args.action == "export":
                print(json.dumps(store.export_document(), indent=2, default=str))
                return 0
            if args.action == "import":
                if not args.experience_file:
                    raise RuntimeError("Pass --file for an experience export.")
                document = json.loads(Path(args.experience_file).read_text(encoding="utf-8"))
                print(json.dumps(store.import_document(document), indent=2))
                return 0
            if args.action == "delete":
                if not args.print_id:
                    raise RuntimeError("Pass --print-id to delete one local print record.")
                print(json.dumps(store.delete_print(args.print_id), indent=2))
                return 0
            from studio.experience.project_index import load_candidates

            project = resolve_project(args.project) if args.project else None
            result = record_feedback(
                store,
                candidates=[] if project is None else load_candidates(project),
                identity={
                    "project_id": None if project is None else project.name,
                    "design_revision_id": args.revision,
                    "explicit_revision": bool(args.revision),
                },
                rating=args.rating,
                text=args.text,
            )
            print(json.dumps({
                "physical_print_id": result["physical_print_id"],
                "identity": result["identity"]["level"],
                "duplicate": result["duplicate"],
                "summary": result["diagnosis"]["presentation"]["summary"],
            }, indent=2))
            return 0
        if args.command == "outcome":
            from studio.outcomes import record_print_outcome
            record = record_print_outcome(
                resolve_project(args.project), notes=args.notes, status=args.status, material=args.material,
                nozzle_mm=args.nozzle, fit_accuracy=args.fit, geometry_checksum=args.geometry_checksum,
                slice_artifact_checksum=args.slice_checksum,
            )
            print(record["outcome_id"])
            return 0
        if args.command == "knowledge":
            from studio.knowledge import knowledge_status, resolve_claims, write_research_request
            if args.action == "request":
                print(write_research_request(args.topic or "unresolved material knowledge")["path"])
                return 0
            print(json.dumps({"status": knowledge_status(), "resolution": resolve_claims({"material_family": (args.topic or "PLA").upper()})}, indent=2, default=str))
            return 0
        if args.command == "manufacturing-benchmark":
            from studio.optimizer.benchmark import run_benchmark_suite
            print(json.dumps(run_benchmark_suite(args.budget), indent=2, default=str))
            return 0
        if args.command == "benchmark":
            return command_benchmark(args)
        if args.command == "viewer":
            from studio.serve import restart_viewer, stop_viewer, viewer_status

            if args.action == "status":
                print(json.dumps(viewer_status(args.port), indent=2))
            elif args.action == "restart":
                print(restart_viewer(port=args.port, force=args.force))
            elif args.action == "stop":
                print(json.dumps(stop_viewer(port=args.port, force=args.force), indent=2))
            return 0
        if args.command == "doctor":
            return command_doctor()
        if args.command == "samples":
            for path in sorted(samples_dir().glob("*/src/design.py")):
                print(path.parents[1].name)
            return 0
        if args.command == "printer-setup":
            from studio.printer_intelligence import printer_credential_status, save_credentials

            payload: dict[str, dict[str, str]] = {}
            if args.host or args.serial or args.access_code:
                payload["mqtt"] = {
                    k: v
                    for k, v in (("host", args.host), ("serial", args.serial), ("access_code", args.access_code))
                    if v
                }
            if args.ha_url or args.ha_token:
                payload["home_assistant"] = {
                    k: v
                    for k, v in (("url", args.ha_url), ("token", args.ha_token))
                    if v
                }
            if payload:
                save_credentials(payload)
            print(json.dumps(printer_credential_status(), indent=2))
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
