"""Version 2 local import, audit, and report interface."""
import argparse
import base64
import binascii
import hashlib
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from urllib.error import URLError

from auditor import DATA, NOTES, load_notes, load_runs, run_claim_workflow
from project_import import prepare_import
from reporting import build_audit_report, render_html_report

ROOT = Path(__file__).parent
TEMPLATE = ROOT / "data" / "run_template.csv"
MAX_REQUEST_BYTES = 10_000_000
SAMPLES = [
    "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?",
    "In the release review, did Candidate reduce RMSE by exactly 30% compared with Baseline?",
    "Did Candidate reduce RMSE by exactly 20% compared with Baseline?",
    "In the unknown review, did Candidate reduce RMSE by exactly 20% compared with Baseline?",
]

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Experiment Auditor v2 · Local reviewer</title>
<style>
:root{color-scheme:light;--ink:#152538;--muted:#617083;--line:#dbe3eb;--paper:#f4f7fa;--card:#fff;--blue:#1457a6;--red:#a12b32}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{width:min(1050px,calc(100% - 32px));margin:28px auto 60px}header{margin-bottom:18px}h1{font-size:29px;margin:0 0 4px;letter-spacing:-.03em}header p,.hint{color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:19px;margin:13px 0;box-shadow:0 2px 8px #243c5510}h2{font-size:18px;margin:0 0 12px}h3{font-size:15px;margin:10px 0 5px}label{display:block;font-weight:650;margin:0 0 6px}
select,textarea,input[type=file]{width:100%;font:inherit;border:1px solid #b9c6d4;border-radius:8px;background:#fff;padding:9px 11px;color:var(--ink)}textarea{min-height:90px;resize:vertical}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}
.row{display:flex;gap:9px;align-items:center;flex-wrap:wrap;margin-top:10px}button,.link-button{border:0;border-radius:8px;padding:9px 14px;background:var(--blue);color:white;font:inherit;font-weight:650;cursor:pointer;text-decoration:none;display:inline-block}button:disabled{opacity:.5;cursor:wait}.secondary{background:#e7eef6;color:#19344f}
.status{border-left:4px solid var(--blue);background:#eef5ff;padding:10px 13px;white-space:pre-wrap;border-radius:4px}.error{border-color:var(--red);background:#fff1f1;color:#721c24}.badge{display:inline-block;border:1px solid var(--line);border-radius:99px;padding:3px 9px;font-size:12px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:13px;display:block;overflow-x:auto}td,th{text-align:left;border-bottom:1px solid var(--line);padding:7px;vertical-align:top}th{color:var(--muted)}.passage,.preview{border:1px solid var(--line);border-radius:8px;padding:11px;margin:8px 0}.field{padding:9px;background:#f5f8fb;border-radius:7px}.field b{display:block;font-size:12px;color:var(--muted)}
details summary{cursor:pointer;font-weight:650}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101d2a;color:#e2edf8;padding:12px;border-radius:8px;max-height:400px;overflow:auto;font:12px/1.5 ui-monospace,monospace}#import-preview[hidden],#result[hidden],#error[hidden]{display:none!important}.toolbar{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
@media(max-width:600px){main{margin-top:18px}.card{padding:14px}h1{font-size:25px}}
</style></head><body><main>
<header><h1>Experiment Auditor <span class="badge">v2 · local</span></h1><p>Bring a run CSV, preview it, audit a claim, and download a portable report. Data stays in this local app.</p></header>
<section class="card"><h2>1. Choose an experiment</h2><label for="project">Active project</label><select id="project"></select><p class="hint">Imported projects are isolated. Reused run IDs in different projects never share evidence.</p>
<div class="grid"><div><label for="workflow">Workflow</label><select id="workflow"><option value="fixed" selected>Fixed (recommended)</option><option value="agent">Agent mode</option></select></div><div><label>CSV template</label><a class="link-button secondary" href="/api/template.csv" download>Download run CSV template</a></div></div></section>
<section class="card"><h2>2. Import evidence</h2><p class="hint">Choose a run CSV and optionally a review-notes JSON file. Preview and fix every error before activation. A failed preview leaves active projects untouched.</p>
<div class="grid"><div><label for="runs-file">Experiment runs CSV</label><input id="runs-file" type="file" accept=".csv,text/csv"></div><div><label for="notes-file">Optional review notes JSON</label><input id="notes-file" type="file" accept=".json,application/json"></div></div>
<div class="row"><button id="preview-import" class="secondary">Preview import</button><span class="hint">Notes template: data/review_notes_template.json</span></div>
<div id="import-preview" class="preview" hidden><h3>Preview result</h3><div id="preview-summary"></div><ul id="import-issues"></ul><ul id="import-warnings"></ul><pre id="preview-rows"></pre><div class="row"><button id="activate-import" disabled>Activate this project</button><span class="hint">Activation creates a new isolated project; it does not replace the demo.</span></div></div></section>
<section class="card"><h2>3. Audit a claim</h2><label for="sample">Try a bundled demo sample</label><select id="sample"><option value="">Choose a sample…</option><option value="0">Supported claim with explicit split</option><option value="1">Contradicted claim with a named review</option><option value="2">Ambiguous split needing clarification</option><option value="3">Named unknown review</option></select>
<div style="height:12px"></div><label for="claim">Original claim</label><textarea id="claim" placeholder="Example: Did Candidate reduce test RMSE by exactly 20% compared with Baseline?"></textarea><div class="row"><button id="run-audit">Audit claim</button><span id="active-mode" class="badge">Mode: fixed · local model: qwen3:1.7b</span></div></section>
<div id="error" class="card status error" hidden></div>
<section id="result" hidden><section class="card"><div class="toolbar"><h2 id="verdict"></h2><span id="workflow-label" class="badge"></span></div><div id="next-step" class="status"></div><p id="calculation"></p><p id="explanation"></p><span id="explanation-source" class="badge"></span><div class="row"><button id="download-html" class="secondary">Download HTML report</button><button id="download-json" class="secondary">Download JSON report</button></div></section>
<section class="card"><h2>Claim fields</h2><div id="fields" class="grid"></div></section><section class="card"><h2>Cited run rows</h2><div id="run-rows"></div></section><section class="card"><h2>Cited review passages</h2><div id="note-passages"></div></section><section class="card"><details><summary>Actual tool trace</summary><pre id="trace"></pre></details></section><section class="card"><details><summary>Input fingerprints</summary><pre id="fingerprints"></pre></details></section></section>
</main>
<script>
const samples=__SAMPLES__,el=id=>document.getElementById(id),projects=el('project');let pendingPreview=null,lastReport=null;
function node(parent,tag,text,cls){const n=document.createElement(tag);n.textContent=text??'';if(cls)n.className=cls;parent.appendChild(n);return n}
function showError(message){el('error').textContent=message;el('error').hidden=false}function hideError(){el('error').hidden=true}
function syncMode(){el('active-mode').textContent=`Mode: ${el('workflow').value} · local model: qwen3:1.7b`}el('workflow').addEventListener('change',syncMode);
el('sample').addEventListener('change',()=>{if(el('sample').value!=='')el('claim').value=samples[Number(el('sample').value)];});
async function loadProjects(selected){const response=await fetch('/api/projects'),data=await response.json();projects.replaceChildren();data.projects.forEach(p=>{const o=document.createElement('option');o.value=p.id;o.textContent=`${p.name} (${p.kind})`;projects.appendChild(o)});if(selected)projects.value=selected}
function base64File(file){return file.arrayBuffer().then(buffer=>{const bytes=new Uint8Array(buffer);let binary='';for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(binary)})}
function showImportPreview(data){el('import-preview').hidden=false;pendingPreview=data.preview_id;el('activate-import').disabled=!data.valid;el('preview-summary').textContent=`${data.row_count} run rows · ${data.note_count} review notes · ${data.valid?'Ready to activate':'Fix errors before activation'}`;
 const issues=el('import-issues');issues.replaceChildren();data.issues.forEach(i=>node(issues,'li',`Row ${i.row} · ${i.field}: ${i.message}`,'error'));const warnings=el('import-warnings');warnings.replaceChildren();data.warnings.forEach(i=>node(warnings,'li',`Row ${i.row} · ${i.field}: ${i.message}`,'hint'));el('preview-rows').textContent=JSON.stringify({column_mapping:data.mapping,rows:data.rows_preview,fingerprints:data.fingerprints},null,2)}
el('preview-import').addEventListener('click',async()=>{hideError();const runFile=el('runs-file').files[0],notesFile=el('notes-file').files[0];if(!runFile){showError('Choose a runs CSV before previewing.');return}const button=el('preview-import');button.disabled=true;button.textContent='Validating…';
 try{const body={runs_base64:await base64File(runFile),runs_filename:runFile.name,notes_base64:notesFile?await base64File(notesFile):null,notes_filename:notesFile?.name||null};const response=await fetch('/api/import/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw Error(data.error||'Import preview failed.');showImportPreview(data)}catch(error){showError(error.message)}finally{button.disabled=false;button.textContent='Preview import'}});
el('activate-import').addEventListener('click',async()=>{hideError();if(!pendingPreview)return;const button=el('activate-import');button.disabled=true;try{const response=await fetch('/api/import/activate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preview_id:pendingPreview})});const data=await response.json();if(!response.ok)throw Error(data.error||'Import activation failed.');await loadProjects(data.project.id);el('import-preview').hidden=true;el('runs-file').value='';el('notes-file').value='';pendingPreview=null}catch(error){showError(error.message);button.disabled=false}});
function showFields(fields){const holder=el('fields');holder.replaceChildren();Object.entries(fields).forEach(([key,value])=>{const box=document.createElement('div');box.className='field';node(box,'b',key.replaceAll('_',' '));node(box,'span',value??'unspecified');holder.appendChild(box)})}
function showRuns(rows){const holder=el('run-rows');holder.replaceChildren();if(!rows.length){node(holder,'p','No run rows resolved.');return}const cols=['run_id','model','dataset','split','metric','value','unit','aggregation'],table=document.createElement('table'),head=document.createElement('thead'),hr=document.createElement('tr');cols.forEach(x=>node(hr,'th',x));head.appendChild(hr);table.appendChild(head);const body=document.createElement('tbody');rows.forEach(r=>{const tr=document.createElement('tr');cols.forEach(x=>node(tr,'td',r[x]));body.appendChild(tr)});table.appendChild(body);holder.appendChild(table)}
function showNotes(items){const holder=el('note-passages');holder.replaceChildren();if(!items.length){node(holder,'p','No note passages used.');return}items.forEach(p=>{const box=document.createElement('article');box.className='passage';node(box,'strong',`${p.passage_id} · ${p.title}`);node(box,'p',p.text);node(box,'span',`Split: ${p.split||'not supplied'}`,'hint');holder.appendChild(box)})}
function download(filename,content,type){const blob=new Blob([content],{type}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
el('run-audit').addEventListener('click',async()=>{hideError();el('result').hidden=true;const claim=el('claim').value.trim();if(!claim){showError('Enter a claim or choose a sample first.');return}const button=el('run-audit');button.disabled=true;button.textContent='Auditing…';
 try{const response=await fetch('/api/audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({claim,project_id:projects.value,mode:el('workflow').value})});const data=await response.json();if(!response.ok)throw Error(data.error||'The audit failed.');lastReport=data;el('result').hidden=false;el('verdict').textContent=`Outcome: ${data.report.outcome}`;el('workflow-label').textContent=`Workflow: ${data.report.workflow.mode} · ${data.report.workflow.model_tag}`;el('next-step').textContent=data.report.next_step;
 const calc=data.report.calculation;el('calculation').textContent=calc?.performed?`Calculation: ${calc.expression}`:calc?`Comparison detail: ${calc.detail}`:'No calculation was possible because evidence did not resolve.';const explanation=data.report.explanation;el('explanation').textContent=explanation?.text||'No explanation was generated.';el('explanation-source').textContent=explanation?`Explanation: ${explanation.is_fallback?'factual fallback':'model'}`:'Explanation: not applicable';showFields(data.report.claim_fields);showRuns(data.report.cited_run_rows);showNotes(data.report.cited_note_passages);el('trace').textContent=JSON.stringify(data.report.tool_trace,null,2);el('fingerprints').textContent=JSON.stringify(data.report.input_fingerprints,null,2)
 }catch(error){showError(error.message)}finally{button.disabled=false;button.textContent='Audit claim'}});
el('download-json').addEventListener('click',()=>{if(lastReport)download('experiment-audit-report.json',JSON.stringify(lastReport.report,null,2)+'\n','application/json;charset=utf-8')});el('download-html').addEventListener('click',()=>{if(lastReport)download('experiment-audit-report.html',lastReport.html_report,'text/html;charset=utf-8')});loadProjects('demo').catch(error=>showError(`Could not load projects: ${error.message}`));syncMode();
</script></body></html>"""


class ProjectStore:
    """Keep each project's records separate for the lifetime of the local server."""
    def __init__(self):
        runs_bytes, notes_bytes = DATA.read_bytes(), NOTES.read_bytes()
        self.projects = {"demo": {
            "id": "demo", "name": "Bundled synthetic demo", "kind": "synthetic demo",
            "rows": load_runs(DATA), "notes": load_notes(NOTES),
            "fingerprints": {
                "runs": {"filename": DATA.name, "sha256": hashlib.sha256(runs_bytes).hexdigest(), "bytes": len(runs_bytes)},
                "notes": {"filename": NOTES.name, "sha256": hashlib.sha256(notes_bytes).hexdigest(), "bytes": len(notes_bytes)},
            },
        }}
        self.previews = {}
        self.lock = threading.RLock()

    def list_projects(self):
        with self.lock:
            return [{key: project[key] for key in ("id", "name", "kind")}
                    for project in self.projects.values()]

    def add_preview(self, runs_bytes, notes_bytes, runs_name, notes_name):
        preview = prepare_import(runs_bytes, notes_bytes, runs_name, notes_name)
        token = str(uuid.uuid4())
        with self.lock:
            self.previews[token] = preview
        return token, preview

    def activate(self, token):
        with self.lock:
            preview = self.previews.get(token)
            if preview is None:
                raise KeyError("Import preview expired. Upload and preview the files again.")
            if not preview["valid"]:
                raise ValueError("This preview has validation errors. Fix them before activation.")
            project_id = "import-" + str(uuid.uuid4())
            project = {"id": project_id,
                       "name": preview["fingerprints"]["runs"]["filename"],
                       "kind": "imported", "rows": preview["rows"], "notes": preview["notes"],
                       "fingerprints": preview["fingerprints"]}
            self.projects[project_id] = project
            del self.previews[token]
            return {key: project[key] for key in ("id", "name", "kind")}

    def get_project(self, project_id):
        with self.lock:
            project = self.projects.get(project_id)
            if project is None:
                raise KeyError("Project not found. Select a project or import the files again.")
            return project


def format_result(project, workflow, claim, mode, model_tag, elapsed):
    report = build_audit_report(project["rows"], workflow, claim, mode, model_tag,
                                project, elapsed)
    return {"report": report, "html_report": render_html_report(report)}


def make_handler(model, store=None):
    store = store if store is not None else ProjectStore()

    class ReviewerHandler(BaseHTTPRequestHandler):
        def log_message(self, format_string, *args):
            print(f"[reviewer-v2] {self.address_string()} {format_string % args}")

        def send_json(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _request_json(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > MAX_REQUEST_BYTES:
                raise ValueError("Request is empty or larger than 10 MB.")
            try:
                request = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise ValueError("Request must contain valid UTF-8 JSON.") from exc
            if not isinstance(request, dict):
                raise ValueError("Request must be a JSON object.")
            return request

        def do_GET(self):
            if self.path == "/health":
                self.send_json(200, {"status": "ok", "version": "2.0.0", "model": model})
                return
            if self.path == "/api/projects":
                self.send_json(200, {"projects": store.list_projects()})
                return
            if self.path == "/api/template.csv":
                try:
                    body = TEMPLATE.read_bytes()
                except OSError as exc:
                    self.send_json(500, {"error": f"Could not load CSV template: {exc}"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="experiment_runs_template.csv"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path != "/":
                self.send_json(404, {"error": "Not found"})
                return
            body = PAGE.replace("__SAMPLES__", json.dumps(SAMPLES)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path == "/api/import/preview":
                try:
                    request = self._request_json()
                    runs_bytes = base64.b64decode(request.get("runs_base64", ""), validate=True)
                    notes_data = request.get("notes_base64")
                    notes_bytes = (None if notes_data is None else
                                   base64.b64decode(notes_data, validate=True))
                    token, preview = store.add_preview(
                        runs_bytes, notes_bytes,
                        Path(request.get("runs_filename") or "runs.csv").name,
                        Path(request["notes_filename"]).name if request.get("notes_filename") else None)
                    self.send_json(200, {
                        "preview_id": token, "valid": preview["valid"],
                        "row_count": preview["row_count"], "note_count": preview["note_count"],
                        "mapping": preview["mapping"], "columns": preview["columns"],
                        "rows_preview": list(preview["rows"].values())[:8],
                        "issues": preview["issues"], "warnings": preview["warnings"],
                        "fingerprints": preview["fingerprints"],
                    })
                except (ValueError, KeyError, TypeError, binascii.Error) as exc:
                    self.send_json(400, {"error": f"Could not preview import: {exc}"})
                return
            if self.path == "/api/import/activate":
                try:
                    request = self._request_json()
                    project = store.activate(request.get("preview_id", ""))
                    self.send_json(200, {"project": project})
                except (ValueError, KeyError) as exc:
                    self.send_json(400, {"error": str(exc)})
                return
            if self.path != "/api/audit":
                self.send_json(404, {"error": "Not found"})
                return
            try:
                request = self._request_json()
                claim = request.get("claim")
                project_id = request.get("project_id", "demo")
                mode = request.get("mode", "fixed")
                if not isinstance(claim, str) or not claim.strip():
                    self.send_json(400, {"error": "Enter an audit claim."})
                    return
                if mode not in ("fixed", "agent"):
                    self.send_json(400, {"error": "Workflow must be fixed or agent."})
                    return
                project = store.get_project(project_id)
                started = perf_counter()
                workflow = run_claim_workflow(project["rows"], project["notes"], claim.strip(),
                                              model, explain=True, mode=mode)
                elapsed = perf_counter() - started
                self.send_json(200, format_result(project, workflow, claim.strip(),
                                                  mode, model, elapsed))
            except URLError as exc:
                self.send_json(503, {"error": ("Ollama is unavailable or the model could not be loaded. "
                                                f"Start Ollama and run `ollama pull {model}`. Details: {exc}")})
            except (TimeoutError, ConnectionError) as exc:
                self.send_json(503, {"error": ("Ollama did not respond in time. Check the local "
                                                f"server and model {model!r}. Details: {exc}")})
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.send_json(400, {"error": f"Could not process this request: {exc}"})

    return ReviewerHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", default="qwen3:1.7b", metavar="MODEL",
                        help="Local Ollama model (default: qwen3:1.7b)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.agent))
    print(f"Experiment Auditor v2 at http://{args.host}:{args.port} (model: {args.agent})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping reviewer server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
