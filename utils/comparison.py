import pandas as pd
import numpy as np
import json
import plotly.graph_objects as go
from difflib import SequenceMatcher


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _fig_json(fig) -> dict:
    return json.loads(fig.to_json())


def run_comparison(df_old: pd.DataFrame, df_new: pd.DataFrame,
                   date_col: str | None,
                   old_label: str = "Baseline",
                   new_label: str = "New") -> dict:
    result = {
        "old_label": old_label,
        "new_label": new_label,
        "schema": {},
        "date_coverage": None,
        "value_changes": None,
    }

    # ── schema diff ──────────────────────────────────────────────────────────
    old_cols = set(df_old.columns)
    new_cols = set(df_new.columns)
    added = sorted(new_cols - old_cols)
    removed = sorted(old_cols - new_cols)
    common = sorted(old_cols & new_cols)

    type_changes = []
    for col in common:
        ot, nt = str(df_old[col].dtype), str(df_new[col].dtype)
        if ot != nt:
            type_changes.append({"column": col, "old_type": ot, "new_type": nt})

    rename_hints = []
    for a in added:
        for r in removed:
            score = _sim(a, r)
            if score > 0.6:
                rename_hints.append({"from": r, "to": a, "similarity": round(score, 2)})

    result["schema"] = {
        "added": added,
        "removed": removed,
        "type_changes": type_changes,
        "rename_hints": rename_hints,
        "identical": not (added or removed or type_changes),
    }

    # ── date coverage ─────────────────────────────────────────────────────────
    if date_col and date_col in df_old.columns and date_col in df_new.columns:
        try:
            old_dates_raw = pd.to_datetime(df_old[date_col], errors="coerce").dropna().dt.normalize()
            new_dates_raw = pd.to_datetime(df_new[date_col], errors="coerce").dropna().dt.normalize()
            old_dates = set(old_dates_raw)
            new_dates = set(new_dates_raw)
            only_old = sorted(old_dates - new_dates)
            only_new = sorted(new_dates - old_dates)
            overlap = sorted(old_dates & new_dates)

            result["date_coverage"] = {
                "only_old": [str(d.date()) for d in only_old],
                "only_new": [str(d.date()) for d in only_new],
                "overlap_count": len(overlap),
                "old_total": len(old_dates),
                "new_total": len(new_dates),
            }

            # ── value comparison on overlapping dates ─────────────────────────
            if overlap:
                num_cols = [c for c in common
                            if pd.api.types.is_numeric_dtype(df_old[c])
                            and c != date_col]
                if num_cols:
                    o = df_old.copy(); n = df_new.copy()
                    o[date_col] = pd.to_datetime(o[date_col], errors="coerce").dt.normalize()
                    n[date_col] = pd.to_datetime(n[date_col], errors="coerce").dt.normalize()
                    o = o[o[date_col].isin(overlap)].groupby(date_col)[num_cols].sum()
                    n = n[n[date_col].isin(overlap)].groupby(date_col)[num_cols].sum()

                    diff = n - o
                    pct = ((diff / o.replace(0, np.nan)) * 100).round(2)

                    changed_cols = []
                    charts = {}
                    for col in num_cols:
                        if col not in diff.columns:
                            continue
                        col_diff = diff[col].dropna()
                        changed = int((col_diff != 0).sum())
                        if changed > 0:
                            changed_cols.append({
                                "column": col,
                                "dates_changed": changed,
                                "mean_delta": round(float(col_diff[col_diff != 0].mean()), 4),
                                "max_abs_delta": round(float(col_diff.abs().max()), 4),
                                "max_pct_change": round(float(pct[col].abs().max()), 2),
                            })
                            # line chart for this column
                            changed_idx = diff[col][diff[col] != 0].index
                            sub_o = o.loc[changed_idx, col]
                            sub_n = n.loc[changed_idx, col]
                            xs = [str(d.date()) for d in changed_idx]
                            fig = go.Figure()
                            fig.add_trace(go.Scatter(
                                x=xs, y=sub_o.tolist(),
                                mode="lines+markers", name=old_label,
                                line=dict(dash="dash", color="#94a3b8"),
                            ))
                            fig.add_trace(go.Scatter(
                                x=xs, y=sub_n.tolist(),
                                mode="lines+markers", name=new_label,
                                line=dict(color="#6366f1"),
                            ))
                            fig.update_layout(
                                title=f"{col} — changed dates only",
                                height=260,
                                margin=dict(t=40, b=20, l=20, r=20),
                                plot_bgcolor="white", paper_bgcolor="white",
                                legend=dict(orientation="h", yanchor="bottom", y=1.02),
                            )
                            charts[col] = _fig_json(fig)

                    result["value_changes"] = {
                        "changed_cols": changed_cols,
                        "charts": charts,
                        "all_identical": len(changed_cols) == 0,
                    }
        except Exception as e:
            result["date_coverage"] = {"error": str(e)}

    return result
