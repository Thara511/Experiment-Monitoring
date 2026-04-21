import pandas as pd
import numpy as np
import json
import plotly.graph_objects as go
import plotly.express as px
from pathlib import Path


def load_file(filepath: str) -> pd.DataFrame:
    p = filepath.lower()
    if p.endswith(".csv"):
        return pd.read_csv(filepath)
    elif p.endswith((".xlsx", ".xls")):
        return pd.read_excel(filepath)
    elif p.endswith(".parquet"):
        return pd.read_parquet(filepath)
    raise ValueError(f"Unsupported file type: {filepath}")


def detect_date_columns(df: pd.DataFrame) -> list[str]:
    date_kw = {"date", "week", "month", "day", "period", "time", "dt", "year"}
    seen = set()
    result = []

    def add(col):
        if col not in seen:
            seen.add(col)
            result.append(col)

    for col in df.columns:
        if any(kw in col.lower() for kw in date_kw):
            add(col)
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            add(col)
        elif df[col].dtype == object:
            sample = df[col].dropna().head(30)
            try:
                parsed = pd.to_datetime(sample, infer_datetime_format=True)
                if parsed.notna().mean() > 0.8:
                    add(col)
            except Exception:
                pass
    return result


def _fig_json(fig) -> dict:
    return json.loads(fig.to_json())


def compute_eda(df: pd.DataFrame, date_col: str | None) -> dict:
    result = {}

    # ── summary table ────────────────────────────────────────────────────────
    summary = []
    for col in df.columns:
        null_count = int(df[col].isna().sum())
        summary.append({
            "column": col,
            "dtype": str(df[col].dtype),
            "non_null": int(df[col].notna().sum()),
            "null_count": null_count,
            "null_pct": round(null_count / len(df) * 100, 1),
            "unique": int(df[col].nunique()),
        })
    result["summary"] = summary
    result["shape"] = {"rows": len(df), "cols": len(df.columns)}

    # ── missing values chart ─────────────────────────────────────────────────
    null_s = df.isna().sum()
    null_s = null_s[null_s > 0].sort_values(ascending=False)
    if len(null_s):
        fig = go.Figure(go.Bar(
            x=null_s.index.tolist(),
            y=(null_s / len(df) * 100).round(1).tolist(),
            marker_color="#f87171",
            text=(null_s / len(df) * 100).round(1).astype(str) + "%",
            textposition="outside",
        ))
        fig.update_layout(
            title="Missing Values (%)", height=280,
            margin=dict(t=40, b=30, l=20, r=20),
            yaxis_title="% Missing", xaxis_title="",
            plot_bgcolor="white", paper_bgcolor="white",
        )
        result["missing_chart"] = _fig_json(fig)
    else:
        result["missing_chart"] = None

    # ── date coverage ─────────────────────────────────────────────────────────
    result["date_info"] = None
    if date_col and date_col in df.columns:
        dates = pd.to_datetime(df[date_col], infer_datetime_format=True, errors="coerce")
        valid = dates.dropna()
        if len(valid):
            counts = valid.dt.normalize().value_counts().sort_index()
            fig = go.Figure(go.Bar(
                x=[str(d.date()) for d in counts.index],
                y=counts.values.tolist(),
                marker_color="#6366f1",
            ))
            fig.update_layout(
                title="Row Count by Date", height=260,
                margin=dict(t=40, b=30, l=20, r=20),
                plot_bgcolor="white", paper_bgcolor="white",
                xaxis_title=date_col, yaxis_title="Rows",
            )
            result["date_info"] = {
                "col": date_col,
                "min": str(valid.min().date()),
                "max": str(valid.max().date()),
                "distinct": int(valid.nunique()),
                "chart": _fig_json(fig),
            }

    # ── numeric distributions ────────────────────────────────────────────────
    num_cols = df.select_dtypes(include="number").columns.tolist()
    result["numeric_stats"] = None
    result["distributions"] = []
    if num_cols:
        stats = df[num_cols].describe().T.round(4).reset_index()
        stats.rename(columns={"index": "column"}, inplace=True)
        result["numeric_stats"] = stats.to_dict("records")

        for col in num_cols[:12]:
            vals = df[col].dropna()
            fig = go.Figure(go.Histogram(
                x=vals.tolist(), nbinsx=30,
                marker_color="#6366f1", opacity=0.8,
            ))
            fig.update_layout(
                title=col, height=220,
                margin=dict(t=35, b=20, l=20, r=10),
                plot_bgcolor="white", paper_bgcolor="white",
                bargap=0.05,
            )
            result["distributions"].append({"col": col, "chart": _fig_json(fig)})

    # ── correlation ───────────────────────────────────────────────────────────
    result["correlation"] = None
    if len(num_cols) >= 2:
        corr = df[num_cols].corr().round(2)
        fig = px.imshow(
            corr, text_auto=True,
            color_continuous_scale="RdBu_r", zmin=-1, zmax=1, aspect="auto",
        )
        fig.update_layout(
            title="Correlation Matrix",
            height=max(300, len(num_cols) * 45),
            margin=dict(t=40, b=20, l=20, r=20),
        )
        result["correlation"] = _fig_json(fig)

    # ── categorical ───────────────────────────────────────────────────────────
    cat_cols = df.select_dtypes(include=["object", "category"]).columns.tolist()
    if date_col in cat_cols:
        cat_cols.remove(date_col)
    result["categorical"] = []
    for col in cat_cols[:6]:
        vc = df[col].value_counts().head(15)
        fig = go.Figure(go.Bar(
            x=vc.index.astype(str).tolist(), y=vc.values.tolist(),
            marker_color="#8b5cf6", opacity=0.85,
        ))
        fig.update_layout(
            title=col, height=240,
            margin=dict(t=35, b=20, l=20, r=10),
            plot_bgcolor="white", paper_bgcolor="white",
        )
        result["categorical"].append({"col": col, "chart": _fig_json(fig)})

    return result
