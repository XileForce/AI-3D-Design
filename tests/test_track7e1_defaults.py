from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

from studio import cli, manufacturing, serve
from studio.intent import DesignRequest, brief_from_request, persist_design_brief
from studio.optimizer import flags


@pytest.fixture
def entry_points(tmp_path, monkeypatch):
    monkeypatch.delenv("AI3D_MANUFACTURING_ENGINE", raising=False)
    project = tmp_path / "project"
    project.mkdir()
    (project / "project.json").write_text('{"materials":["pla"]}', encoding="utf-8")
    monkeypatch.setattr(cli, "resolve_project", lambda name: project)
    monkeypatch.setattr(serve, "active_project", lambda: project)
    monkeypatch.setattr(
        manufacturing, "prepare_project",
        lambda project, brief, **kwargs: {
            "engine": flags.resolve_engine(kwargs["manufacturing_engine"], brief.manufacturing_engine),
            "override": kwargs["manufacturing_engine"],
        },
    )
    with serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield project, f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("command", ["slice", "optimize", "optimize-resume"])
@pytest.mark.parametrize(
    "stored,environment,override,chosen",
    [
        ("", None, None, "track6c"),
        ("track6c", None, None, "track6c"),
        ("hybrid", None, None, "hybrid"),
        ("", "apms", None, "apms"),
        ("hybrid", "apms", "track6c", "track6c"),
    ],
)
def test_default_through_cli_and_slice_api(entry_points, monkeypatch, capsys, command, stored, environment, override, chosen):
    project, url = entry_points
    brief = brief_from_request(DesignRequest(project_name=project.name, description="flat panel"))
    assert brief.manufacturing_engine == ""
    if stored:
        brief.manufacturing_engine = stored
        persist_design_brief(project, brief)
    if environment:
        monkeypatch.setenv("AI3D_MANUFACTURING_ENGINE", environment)
    args = ["--engine", override] if override else []
    assert cli.main([command, project.name, "--json", *args]) == 0
    assert json.loads(capsys.readouterr().out) == {"engine": chosen, "override": override}
    body = {"manufacturing_engine": override} if override else {}
    request = Request(f"{url}/api/slice", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        assert json.load(response) == {"engine": chosen, "override": override}


@pytest.mark.parametrize("backend_default,missing", [("track6c", False), ("apms", False), ("track6c", True)])
def test_webviewer_automatic_defers_to_backend(entry_points, monkeypatch, backend_default, missing):
    _, url = entry_points
    monkeypatch.setattr(flags, "PRODUCTION_ENGINE", backend_default)
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the viewer JavaScript test")
    static = Path(serve.static_dir())
    result = subprocess.run(
        [node, "-e", _VIEWER_DOM_TEST, str(static), url, backend_default, str(int(missing))],
        capture_output=True, text=True, encoding="utf-8", timeout=20,
    )
    assert result.returncode == 0, result.stderr


_VIEWER_DOM_TEST = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const [folder, base, expected, missing] = process.argv.slice(1);
const html = fs.readFileSync(path.join(folder, "index.html"), "utf8");
const options = [...html.match(/<select id="sliceEngine">([\s\S]*?)<\/select>/)[1]
    .matchAll(/<option value="([^"]*)"([^>]*)>([^<]*)<\/option>/g)]
    .map(([, value, attrs, textContent]) => ({value, selected: attrs.includes("selected"), textContent}));
const select = {options, value: options.find(o => o.selected).value};
assert.equal(select.value, "");
const source = fs.readFileSync(path.join(folder, "viewer.js"), "utf8");
let click;
let sent;
let received;
const context = vm.createContext({
  document: {getElementById: id => id === "sliceEngine" ? select : null},
  sliceBtn: {addEventListener: (_, fn) => {click = fn;}},
  sliceSummary: {},
  explicitPolicy: undefined, explicitObjective: undefined, explicitLoadedOnly: undefined,
  async fetch(route, options) {
    if (route.endsWith("/capabilities") && missing === "1") {
      return new Response('{"error":"Unknown endpoint"}', {status: 404});
    }
    if (route === "/api/slice") sent = JSON.parse(options.body);
    const response = await fetch(base + route, options);
    if (route === "/api/slice") received = await response.clone().json();
    return response;
  },
  refreshAll: () => {},
  showError: message => {throw new Error(message);},
});
const api = source.match(/async function apiFetch\([^]*?^}/m)[0];
const start = source.indexOf("async function showManufacturingDefault()");
const end = source.indexOf("openBambuBtn.addEventListener", start);
vm.runInContext(api + "\n" + source.slice(start, end), context);
(async () => {
  await vm.runInContext("showManufacturingDefault()", context);
  const label = "Automatic — Current production default";
  const expectedLabel = options.find(o => o.value === expected).textContent;
  assert.equal(options[0].textContent, missing === "1" ? label : label + " (" + expectedLabel + ")");
  await click();
  assert.equal(Object.hasOwn(sent, "manufacturing_engine"), false);
  assert.equal(received.engine, expected);
  select.value = "hybrid";
  await click();
  assert.equal(sent.manufacturing_engine, "hybrid");
  assert.equal(received.engine, "hybrid");
})().catch(err => {console.error(err); process.exitCode = 1;});
"""
