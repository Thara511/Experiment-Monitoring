import json
import os
import tempfile
import uuid
from pathlib import Path

# Auto-load .env file if present (local dev convenience; ignored on Render)
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

import pandas as pd
from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from utils.db import (
    init_db, get_experiments, get_experiment, create_experiment,
    update_experiment, delete_experiment, get_uploads, get_upload,
    save_upload, delete_upload,
)
from utils.eda import load_file, detect_date_columns, compute_eda
from utils.comparison import run_comparison
import utils.drive as drive

UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Experiment Tracker")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@app.on_event("startup")
async def startup():
    init_db()


def _load_upload_df(upload: dict) -> pd.DataFrame:
    """Load a DataFrame from either Google Drive or local disk."""
    if upload.get("drive_file_id"):
        content = drive.download_file(upload["drive_file_id"])
        suffix = Path(upload["filename"]).suffix
        tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        try:
            tmp.write(content)
            tmp.close()
            return load_file(tmp.name)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    elif upload.get("filepath"):
        return load_file(upload["filepath"])
    raise ValueError("Upload has no filepath or drive_file_id")


# ── Home ─────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    experiments = get_experiments()
    for exp in experiments:
        ups = get_uploads(experiment_id=exp["id"])
        exp["upload_count"] = len(ups)
        exp["input_count"] = sum(1 for u in ups if u["data_type"] == "input")
        exp["spend_count"] = sum(1 for u in ups if u["data_type"] == "spend")
    return templates.TemplateResponse(request, "index.html", {"experiments": experiments})


# ── Create experiment ─────────────────────────────────────────────────────────

@app.get("/experiments/new", response_class=HTMLResponse)
async def new_experiment_page(request: Request):
    return templates.TemplateResponse(request, "new_experiment.html")


@app.post("/experiments")
async def create_experiment_route(
    request: Request,
    name: str = Form(...),
    client: str = Form(...),
    description: str = Form(""),
    design_keys: list[str] = Form(default=[]),
    design_vals: list[str] = Form(default=[]),
):
    design_values = {k.strip(): v.strip() for k, v in zip(design_keys, design_vals) if k.strip()}
    eid = create_experiment(name.strip(), client.strip(), description.strip(), design_values)
    return RedirectResponse(url=f"/experiments/{eid}", status_code=303)


# ── Experiment detail ─────────────────────────────────────────────────────────

@app.get("/experiments/{eid}", response_class=HTMLResponse)
async def experiment_detail(request: Request, eid: int, tab: str = "overview"):
    exp = get_experiment(eid)
    if not exp:
        raise HTTPException(404, "Experiment not found")
    input_uploads = get_uploads(experiment_id=eid, data_type="input")
    spend_uploads = get_uploads(experiment_id=eid, data_type="spend")
    return templates.TemplateResponse(request, "experiment.html", {
        "exp": exp,
        "input_uploads": input_uploads,
        "spend_uploads": spend_uploads,
        "active_tab": tab,
    })


# ── Update experiment ─────────────────────────────────────────────────────────

@app.post("/experiments/{eid}/update")
async def update_experiment_route(
    eid: int,
    name: str = Form(...),
    client: str = Form(...),
    description: str = Form(""),
    design_keys: list[str] = Form(default=[]),
    design_vals: list[str] = Form(default=[]),
):
    if not get_experiment(eid):
        raise HTTPException(404)
    design_values = {k.strip(): v.strip() for k, v in zip(design_keys, design_vals) if k.strip()}
    update_experiment(eid, name.strip(), client.strip(), description.strip(), design_values)
    return RedirectResponse(url=f"/experiments/{eid}?tab=overview", status_code=303)


# ── Delete experiment ─────────────────────────────────────────────────────────

@app.post("/experiments/{eid}/delete")
async def delete_experiment_route(eid: int):
    # Clean up Drive files before deleting DB records
    for up in get_uploads(experiment_id=eid):
        if up.get("drive_file_id"):
            try:
                drive.delete_file(up["drive_file_id"])
            except Exception:
                pass
        elif up.get("filepath"):
            Path(up["filepath"]).unlink(missing_ok=True)
    delete_experiment(eid)
    return RedirectResponse(url="/", status_code=303)


# ── Upload file ───────────────────────────────────────────────────────────────

@app.post("/experiments/{eid}/upload")
async def upload_file_route(
    eid: int,
    data_type: str = Form(...),
    date_col_override: str = Form(""),
    file: UploadFile = File(...),
):
    if not get_experiment(eid):
        raise HTTPException(404)

    contents = await file.read()

    # Parse the file to extract metadata
    suffix = Path(file.filename).suffix
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(contents)
        tmp.close()
        df = load_file(tmp.name)
    except Exception:
        raise HTTPException(400, "Could not read file — ensure it is CSV or Excel")
    finally:
        Path(tmp.name).unlink(missing_ok=True)

    date_col = date_col_override.strip() or None
    if not date_col:
        candidates = detect_date_columns(df)
        date_col = candidates[0] if candidates else None

    date_min = date_max = None
    if date_col and date_col in df.columns:
        try:
            dates = pd.to_datetime(df[date_col], errors="coerce").dropna()
            if len(dates):
                date_min = str(dates.min().date())
                date_max = str(dates.max().date())
        except Exception:
            pass

    filepath = None
    drive_file_id = None

    if drive.is_enabled():
        unique_name = f"{eid}_{data_type}_{uuid.uuid4().hex[:8]}_{file.filename}"
        drive_file_id = drive.upload_file(contents, unique_name)
    else:
        unique_name = f"{eid}_{data_type}_{uuid.uuid4().hex[:8]}{suffix}"
        save_path = UPLOAD_DIR / unique_name
        save_path.write_bytes(contents)
        filepath = str(save_path)

    save_upload(
        experiment_id=eid,
        data_type=data_type,
        filename=file.filename,
        filepath=filepath,
        drive_file_id=drive_file_id,
        row_count=len(df),
        col_count=len(df.columns),
        columns=list(df.columns),
        date_col=date_col,
        date_min=date_min,
        date_max=date_max,
    )
    return RedirectResponse(url=f"/experiments/{eid}?tab={data_type}", status_code=303)


# ── Delete upload ─────────────────────────────────────────────────────────────

@app.post("/experiments/{eid}/uploads/{uid}/delete")
async def delete_upload_route(eid: int, uid: int):
    upload = get_upload(uid)
    if upload:
        if upload.get("drive_file_id"):
            try:
                drive.delete_file(upload["drive_file_id"])
            except Exception:
                pass
        elif upload.get("filepath"):
            Path(upload["filepath"]).unlink(missing_ok=True)
        delete_upload(uid)
    data_type = upload["data_type"] if upload else "input"
    return RedirectResponse(url=f"/experiments/{eid}?tab={data_type}", status_code=303)


# ── EDA (HTMX fragment) ───────────────────────────────────────────────────────

@app.get("/experiments/{eid}/eda/{uid}", response_class=HTMLResponse)
async def eda_fragment(request: Request, eid: int, uid: int, date_col: str = ""):
    upload = get_upload(uid)
    if not upload:
        raise HTTPException(404)
    try:
        df = _load_upload_df(upload)
    except Exception as e:
        return HTMLResponse(f'<p class="text-red-500 p-4">Could not read file: {e}</p>')

    effective_date_col = date_col.strip() or upload.get("date_col") or None
    if not effective_date_col:
        candidates = detect_date_columns(df)
        effective_date_col = candidates[0] if candidates else None

    eda = compute_eda(df, effective_date_col)

    return templates.TemplateResponse(request, "partials/eda_results.html", {
        "eda": eda,
        "upload": upload,
        "all_cols": list(df.columns),
        "date_col": effective_date_col,
        "eid": eid,
        "uid": uid,
    })


# ── Comparison (HTMX fragment) ────────────────────────────────────────────────

@app.get("/experiments/{eid}/compare", response_class=HTMLResponse)
async def compare_fragment(
    request: Request, eid: int,
    base_id: int = 0, new_id: int = 0, date_col: str = "",
):
    if not base_id or not new_id or base_id == new_id:
        return HTMLResponse('<p class="text-slate-400 text-sm p-2">Select two different uploads and click Compare.</p>')

    base = get_upload(base_id)
    new = get_upload(new_id)
    if not base or not new:
        raise HTTPException(404)

    try:
        df_base = _load_upload_df(base)
        df_new = _load_upload_df(new)
    except Exception as e:
        return HTMLResponse(f'<p class="text-red-500 p-4">Could not load files: {e}</p>')

    effective_date_col = date_col.strip() or base.get("date_col") or new.get("date_col") or None
    if not effective_date_col:
        candidates = detect_date_columns(df_base)
        effective_date_col = candidates[0] if candidates else None

    result = run_comparison(
        df_base, df_new, effective_date_col,
        old_label=base["filename"], new_label=new["filename"],
    )

    return templates.TemplateResponse(request, "partials/comparison_results.html", {
        "result": result,
        "base": base,
        "new_upload": new,
        "all_cols": list(df_base.columns),
        "date_col": effective_date_col,
        "eid": eid,
        "base_id": base_id,
        "new_id": new_id,
    })
