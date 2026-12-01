"""
check_shared_detailed_logs.py
=============================
Is it only FaceReader's HEART output that is shared between participants, or their whole analysis?

check_shared_heart_beat_logs.py found heart beat logs that are identical (or nearly) across different
participants' videos. This script does the same comparison for the DETAILED logs (facial expression /
action units, one row per video frame), for every pair of participants:

  pct_identical_frames   % of frames (same frame number, face found in both) where ALL action-unit values
                         are exactly the same. Two different people: ~0%. Copied data: ~100%.
  mean_r_au              mean correlation of the action-unit time courses (1-s means). People watching the
                         same videos may react alike a little (small positive r); copied data gives r ~ 1.
  face_lost_agreement    % of frames where both or neither have the face lost (FIND/FIT_FAILED) - for
                         reference; mostly 'neither'.

A pair is flagged IDENTICAL if pct_identical_frames >= 20 or mean_r_au >= 0.9.

If the heart beat logs of a pair are shared but their detailed logs are not, only the heart output is
affected; if both are, the whole analysis was mixed up.

INPUT   FaceReader detailed logs (.txt / .xlsx with a 'Video Time' header row) in FACEREADER_RESULTS_DIR
        (or --dir), newest analysis per participant (the log's 'Start time' row, else the file date);
        --since YYYY-MM-DD ignores analyses before that date.
OUTPUT  (face_loss_vs_kubios_noise/ or --out) detailed_logs.csv (per participant), detailed_log_pairs.csv
USAGE
  python analysis/kubios/check_shared_detailed_logs.py --since 2026-12-01
  python analysis/kubios/check_shared_detailed_logs.py --pids c4471 s0117 y6778     # only these
Reading a full .xlsx log takes ~10 s, so all ~54 participants take ~10 minutes; progress is printed.
"""

import argparse
import datetime as dt
import importlib.util
import itertools
import os
import re
import warnings

import numpy as np
import pandas as pd

IDENT_PCT = 20.0
IDENT_R = 0.9

_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("flkn", os.path.join(_here, "check_face_loss_vs_kubios_noise.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)
_spec2 = importlib.util.spec_from_file_location("hbl", os.path.join(_here, "check_shared_heart_beat_logs.py"))
H = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(H)


def header_info(path):
    g = M.read_grid(path, nrows=40)
    first = M.as_text(g.iloc[:, 0])
    info = {}
    for i in range(len(g)):
        k, v = first.iloc[i].lower(), (g.iat[i, 1] if g.shape[1] > 1 else None)
        if k.startswith("start time"):
            info["start_time_raw"] = str(v)
            info["start_time"] = H.parse_start(v)
        elif re.match(r"^file ?name", k):
            info["video"] = str(v)
        elif k.startswith("frame rate"):
            info["frame_rate"] = M.num(v)
    return info


def read_au(path):
    """(frame-by-AU float array with NaN where not numeric, failed-frame mask, AU column names)."""
    g = M.read_grid(path)
    first = M.as_text(g.iloc[:, 0])
    h = first[first == "Video Time"].index[0]
    names = list(M.as_text(g.iloc[h]))
    cols = [i for i, n in enumerate(names) if n.lower().startswith("action unit")]
    if not cols:
        raise ValueError("no 'Action Unit' columns")
    d = g.iloc[h + 1:]
    d = d[M.as_text(d.iloc[:, 0]) != ""]
    raw = d.iloc[:, cols].apply(lambda c: M.as_text(c).str.upper()).to_numpy()
    failed = np.isin(raw, M.FAIL_CODES).any(axis=1)
    vals = pd.DataFrame(raw).apply(lambda c: pd.to_numeric(c.str.replace(",", ".", regex=False),
                                                           errors="coerce")).to_numpy(dtype=float)
    return vals, failed, [names[i] for i in cols]


def per_second(vals, fps):
    k = max(1, int(round(fps if np.isfinite(fps) and fps > 1 else 30)))
    n = len(vals) // k
    if n < 5:
        return None
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)          # all-NaN seconds (face lost) -> NaN
        return np.nanmean(vals[: n * k].reshape(n, k, -1), axis=1)


def main():
    ap = argparse.ArgumentParser(description="Compare FaceReader detailed logs (action units) between participants.")
    ap.add_argument("--dir", default=M.FACEREADER_DIR)
    ap.add_argument("--since", help="only analyses on/after this date (YYYY-MM-DD)")
    ap.add_argument("--pids", nargs="+", help="only these participants")
    ap.add_argument("--out", default=M.OUT_DIR)
    args = ap.parse_args()
    since = dt.datetime.strptime(args.since, "%Y-%m-%d") if args.since else None
    M.FACEREADER_DIR = args.dir
    want = {p.lower() for p in args.pids} if args.pids else None

    idx = M.index_detailed_logs(want)
    print(f"  {len(idx)} detailed log(s) found", flush=True)
    chosen = {}
    for _, r in idx.iterrows():
        info = header_info(r["path"])
        when = info.get("start_time") or dt.datetime.fromtimestamp(r["mtime"])
        if since and when < since:
            continue
        info.update(path=r["path"], pid=r["pid"], when=when)
        if r["pid"] not in chosen or when > chosen[r["pid"]]["when"]:
            chosen[r["pid"]] = info
    if not chosen:
        print("No detailed logs to compare.")
        return

    data, rows = {}, []
    for i, pid in enumerate(sorted(chosen), 1):
        info = chosen[pid]
        print(f"[{i}/{len(chosen)}] reading {os.path.basename(info['path'])}", flush=True)
        try:
            vals, failed, names = read_au(info["path"])
        except Exception as e:
            print(f"   unreadable: {e}")
            continue
        data[pid] = (vals, failed, names, info.get("frame_rate", np.nan))
        rows.append({"participant_id": pid, "file": os.path.basename(info["path"]), "video": info.get("video", ""),
                     "start_time": info.get("start_time_raw", ""), "frame_rate": info.get("frame_rate"),
                     "n_frames": len(vals), "n_au_columns": len(names), "pct_face_lost": round(100 * failed.mean(), 1)})

    pairs = []
    for a, b in itertools.combinations(sorted(data), 2):
        va, fa, na, fpsa = data[a]
        vb, fb, nb, fpsb = data[b]
        common = [c for c in na if c in nb]
        ia, ib = [na.index(c) for c in common], [nb.index(c) for c in common]
        n = min(len(va), len(vb))
        A, B = va[:n][:, ia], vb[:n][:, ib]
        ok = ~fa[:n] & ~fb[:n] & np.isfinite(A).all(axis=1) & np.isfinite(B).all(axis=1)
        ident = (np.abs(A - B) < 1e-9).all(axis=1) & ok
        pct_ident = 100 * ident.sum() / ok.sum() if ok.sum() else np.nan
        sa, sb = per_second(A, fpsa), per_second(B, fpsb)
        rs = []
        if sa is not None and sb is not None:
            m = min(len(sa), len(sb))
            for j in range(len(common)):
                x, y = sa[:m, j], sb[:m, j]
                k = np.isfinite(x) & np.isfinite(y)
                if k.sum() > 10 and np.std(x[k]) > 0 and np.std(y[k]) > 0:
                    rs.append(np.corrcoef(x[k], y[k])[0, 1])
        mean_r = float(np.mean(rs)) if rs else np.nan
        agree = 100 * np.mean(fa[:n] == fb[:n])
        pairs.append({"a": a, "b": b, "n_frames_compared": int(ok.sum()), "pct_identical_frames": round(pct_ident, 2),
                      "mean_r_au": round(mean_r, 3), "face_lost_agreement_pct": round(agree, 1),
                      "IDENTICAL": bool((pct_ident >= IDENT_PCT) or (mean_r >= IDENT_R))})
    pdf = pd.DataFrame(pairs).sort_values(["IDENTICAL", "pct_identical_frames", "mean_r_au"], ascending=False)

    os.makedirs(args.out, exist_ok=True)
    pd.DataFrame(rows).to_csv(os.path.join(args.out, "detailed_logs.csv"), index=False)
    pdf.to_csv(os.path.join(args.out, "detailed_log_pairs.csv"), index=False)
    print(f"\n{len(data)} participants, {len(pdf)} pairs compared")
    same = pdf[pdf["IDENTICAL"]]
    if len(same):
        print(f"\nIDENTICAL action-unit data in {len(same)} pair(s):")
        print(same.to_string(index=False))
    else:
        print(f"\nNo pair has identical action-unit data (no pair >= {IDENT_PCT:.0f}% identical frames or r >= {IDENT_R}).")
    print("\nMost similar pairs (for reference; different people: ~0% identical frames, small r):")
    print(pdf.sort_values("mean_r_au", ascending=False).head(8).to_string(index=False))
    print(f"\n-> {os.path.join(args.out, 'detailed_log_pairs.csv')}, detailed_logs.csv")


if __name__ == "__main__":
    main()
