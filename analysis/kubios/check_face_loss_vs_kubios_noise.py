"""
check_face_loss_vs_kubios_noise.py
==================================
For each participant and block: do the stretches where FaceReader could not find the face line up
with the stretches of FaceReader heart beats that Kubios treated as noise?

FACE LOST (FaceReader detailed log)
  Frames whose expression / action-unit cells read FIND_FAILED or FIT_FAILED. Consecutive failed
  frames are merged into one period (start = first failed frame, end = the next frame's time).
  FaceReader then recalibrates its heart-rate signal for ~8.5 s after it finds the face again
  (FaceReader Help), so the comparison also uses a "face-loss window" = the period plus
  RECAL_AFTER_S after it. Both are reported.

FACEREADER'S OWN HEART-RATE STATUS (same detailed log, if exported)
  'Heart Rate' = Unknown while the face is found (hr_unknown: e.g. recalibrating), 'Heart rate confidence'
  below LOW_CONF (low_conf), and 'Heart Rate Warnings' (hr_warning, with the message). These explain noise
  while the face IS visible. any_fr_flag = face-loss window or any of these.

KUBIOS NOISE - FROM THE KUBIOS .MAT IF SAVED (preferred; since 30 Nov 2026)
  If Kubios' results were also saved as MATLAB (<pid>_*facereader*_hrv.mat, next to the _hrv.csv), the
  noise segments (= the red segments, Res.HRV.Param.NoiseSegments) and the corrected beats
  (Res.HRV.Data.RRcorrtimes) are read from it: Kubios' own times, nothing inferred. Needs h5py
  (pip install h5py). noise_source in by_block.csv says which was used. Without a .mat, they are found
  as below.

KUBIOS NOISE WITHOUT A .MAT (FaceReader Kubios report, RR INTERVAL DATA section) - two kinds:
  corrected  beats Kubios kept but changed: found by comparing Kubios' RR series with the beats it was given
             (<pid>_facereader_beats_kubios.txt): same time but another RR (changed), no raw beat there
             (inserted), or a raw beat deleted outside an excluded stretch (removed). Checked against the
             report's "Beats corrected" row.
  excluded   stretches Kubios left out of the analysis - what lowers "Effective data length". They have no
             Kubios beats, so they show as gaps: a Kubios beat more than its own RR + GAP_TOL_S after the
             previous one, or a block edge without beats for > EDGE_TOL_S. Checked against
             (100 - Effective data length %) x block length in every block (flagged if off by > 5 s / 10%).
  The FaceReader conditions are compared with the EXCLUDED stretches only = Kubios' automatic noise
  detection (the red segments in Kubios, 'Noise (h:min:s)' in its panel). Corrected beats (beat
  correction, 'Corrected: n beats') are counted but not compared. noise_s in the outputs = noise segments.

CROSSED PARTICIPANTS
  Participants in CROSSED have another participant's FaceReader beats (check_facereader_vs_ecg_groups.py),
  so their noise can't be compared with their own face loss: left out unless --include-crossed.

CLOCK
  Everything is put on the FaceReader video clock (FaceReader's 'Video Time' / heart beat log
  'Time'), as in 08_combine_timeseries.R: Kubios time 0 = the first beat; the first beat's video
  time is the difference between the heart beat log row and the _kubios.txt row of
  facereader/Kubios_Samples.csv (kubios/002). Blocks = the heart beat log row's windows.
  Reports made with the old video-time windows (before 16 Nov) are skipped, as in 08.

INPUT  (paths from config.py)
  FACEREADER_RESULTS_DIR/<pid>*... detailed log (.txt or .xlsx, a 'Video Time' header row; the
                          1:1 video's log is preferred, then the newest)
  FACEREADER_RESULTS_DIR/<pid>_facereader_beats_kubios.txt   (kubios/002)
  FACEREADER_RESULTS_DIR/Kubios_Samples.csv                   (kubios/002)
  <pid>_*facereader*_hrv.csv  Kubios report, in FACEREADER_RESULTS_DIR, its kubios/ subfolder,
                          KUBIOS_RESULTS_DIR or its kubios/ subfolder (newest per participant)

OUTPUT  (FACEREADER_RESULTS_DIR/face_loss_vs_kubios_noise/)
  periods.csv         one row per face-loss period and per noise period (video time + time
                      from block start), with how much of it overlaps the other kind
  by_block.csv        one row per participant x block (column meanings at the bottom of this docstring)
  by_participant.csv  the same, summed over the participant's blocks
  checks.csv          everything skipped or flagged, and why
  Saved after EVERY participant (stopping the run keeps everyone done so far). A run on named
  participants redoes only them and keeps everyone else's rows from earlier runs.
  Timeline plots: plot_face_loss_vs_kubios_noise.py (separate script, reads these CSVs).

USAGE
  python analysis/kubios/check_face_loss_vs_kubios_noise.py            # every main-study participant
  python analysis/kubios/check_face_loss_vs_kubios_noise.py --pilots   # ... plus pilots
  python analysis/kubios/check_face_loss_vs_kubios_noise.py r2433 s9686
  Needs pandas (+ openpyxl for .xlsx logs).

by_block.csv COLUMNS
  noise_s / _pct          Kubios noise segments (= excluded_s; the red segments in Kubios), s and % of block
  corrected_s             stretches around corrected beats (beat correction) - reported, not compared
  excluded_expected_s     time missing according to Effective data length. NB Kubios also subtracts a little
                          for corrected beats, so it is only approximately the noise-segment time
  excluded_by_gap_detection_s   noise-segment time found as gaps (for comparison when a .mat is used)
  noise_source            kubios_mat (Kubios' own times) or gap_detection
  n_changed / n_inserted / n_removed          corrected beats by kind; n_corrected_found vs n_corrected_report
  n_in_excluded, n_gaps                       raw beats inside excluded stretches; number of gaps
  For each FaceReader condition C in face_lost, face_window, hr_unknown, low_conf, hr_warning, any_fr_flag:
    C_s / C_pct            time in that condition
    noise_in_C_s           noise time during it
    pct_noise_in_C         % of the noise that happens during it (how much it explains)
    enrichment_C           pct_noise_in_C / C_pct: 1 = no more than chance
  noise_outside_any_fr_flag_s   noise with no FaceReader flag at all
  conf_mean_in_noise / _outside_noise   FaceReader's mean HR confidence inside vs outside the noise
  flags                  checks that failed (excluded time vs Effective data length, corrected count)
pooled_conditions.csv    the same per condition, pooled over all (non-crossed) blocks: % of time, % of noise
                         in it, enrichment, % of it that is noisy. Also printed at the end of the run.
"""

import argparse
import glob
import time
import os
import re
import sys

import numpy as np
import pandas as pd

# ── SETTINGS ──────────────────────────────────────────────────────────────────
RECAL_AFTER_S = 8.5      # FaceReader recalibrates the heart-rate signal for 8.5 s after finding the face again
NEAR_S = 2.0             # a noise period starting within this many s of a face-loss window counts as "near"
MATCH_TOL_S = 0.005      # Kubios beat time vs raw beat time: same beat if closer than this (report has 3 decimals)
RR_TOL_S = 0.002         # Kubios RR vs raw RR: "changed" if they differ by more than this
SAMPLE_TOL_S = 1.5       # report 'Sample limits' (hh:mm:ss) vs Kubios_Samples.csv
MIN_LOG_FPS = 5          # a detailed log's 'Frame rate' below this = reduced export rate (coarse face-loss times)
FAIL_CODES = ("FIND_FAILED", "FIT_FAILED")
LOW_CONF = 0.5           # FaceReader 'Heart rate confidence' below this counts as low (0-1 scale)
GAP_TOL_S = 0.5          # Kubios beats further apart than their own RR + this = a stretch Kubios EXCLUDED
EDGE_TOL_S = 2.0         # block start/end with no Kubios beat for longer than this = excluded too

# Participants whose FaceReader heart beats are another participant's (check_facereader_vs_ecg_groups.py,
# 24 Nov 2026) or whose owner is unknown: their Kubios noise comes from someone else's video, so it can't
# be compared with their own face loss. Left out unless --include-crossed. Clear this after the rerun.
CROSSED = {"7280", "d9466", "d9858", "s9642", "un2956",          # beats are d0866's
           "r9847", "r4598",                                      # s3730's (r4598 not checked)
           "s1344",                                               # s9770's
           "c4471", "l8403", "e7452",                             # owner not confirmed
           "a4124", "h7873", "s0911", "i4488",                    # owner not confirmed
           "e4536", "e4950"}                                      # owner unknown


# ── CONFIG ────────────────────────────────────────────────────────────────────
def _find_repo_root():
    current = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        if os.path.isfile(os.path.join(current, "config.py")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    raise FileNotFoundError("Could not find config.py above this script (copy config_template.py).")


REPO_ROOT = _find_repo_root()
sys.path.insert(0, REPO_ROOT)
import config as C  # noqa: E402

SERVER_ROOT = str(C.SERVER_ROOT)
FACEREADER_DIR = str(getattr(C, "FACEREADER_RESULTS_DIR", os.path.join(SERVER_ROOT, "facereader")))
KUBIOS_DIR = str(getattr(C, "KUBIOS_RESULTS_DIR", os.path.join(SERVER_ROOT, "kubios")))
OUT_DIR = os.path.join(FACEREADER_DIR, "face_loss_vs_kubios_noise")
REPORT_DIRS = [FACEREADER_DIR, os.path.join(FACEREADER_DIR, "kubios"), KUBIOS_DIR, os.path.join(KUBIOS_DIR, "kubios")]


# ── HELPERS ───────────────────────────────────────────────────────────────────
def pid_of(name):
    return os.path.basename(str(name).replace("\\", "/")).split("_", 1)[0].lower()


def num(x):
    try:
        return float(str(x).strip().replace(",", "."))
    except (TypeError, ValueError):
        return np.nan


def hms_to_s(x):
    """FaceReader / Kubios time: 'hh:mm:ss.fff', seconds, or an Excel day fraction / datetime."""
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return np.nan
    if hasattr(x, "hour") and hasattr(x, "minute"):
        return x.hour * 3600 + x.minute * 60 + x.second + getattr(x, "microsecond", 0) / 1e6
    s = str(x).strip().replace(",", ".")
    if ":" in s:
        try:
            parts = [float(p) for p in s.split(":")]
        except ValueError:
            return np.nan
        while len(parts) < 3:
            parts.insert(0, 0.0)
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    v = num(s)
    return v * 86400 if v < 1 else v


def read_grid(path, nrows=None):
    if path.lower().endswith(".xlsx") and nrows is not None:
        # peek only: read_only mode streams rows, so a 33k-row log isn't loaded just to see its header
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            rows = [list(r) for _, r in zip(range(nrows), wb.worksheets[0].iter_rows(values_only=True))]
        finally:
            wb.close()
        n = max((len(r) for r in rows), default=1)
        return pd.DataFrame([r + [None] * (n - len(r)) for r in rows], dtype=object)
    if path.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(path, sheet_name=0, header=None, dtype=object, nrows=nrows)
    rows = []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for i, line in enumerate(f):
            if nrows is not None and i >= nrows:
                break
            rows.append(line.rstrip("\r\n").split("\t"))
    n = max(len(r) for r in rows) if rows else 1
    return pd.DataFrame([r + [None] * (n - len(r)) for r in rows], dtype=object)


def as_text(col):
    """Cells as stripped strings ('' for empty), for .txt and .xlsx logs alike."""
    return col.map(lambda x: "" if x is None or (isinstance(x, float) and np.isnan(x)) else str(x).strip())


def merge(iv, gap=0.0):
    """Merge [start, end] intervals that overlap or are within `gap` s."""
    iv = sorted((a, b) for a, b in iv if b > a)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def clip(iv, a, b):
    return [(max(x, a), min(y, b)) for x, y in iv if y > a and x < b]


def total(iv):
    return float(sum(y - x for x, y in iv))


def intersect(iv1, iv2):
    out, i, j = [], 0, 0
    while i < len(iv1) and j < len(iv2):
        a, b = max(iv1[i][0], iv2[j][0]), min(iv1[i][1], iv2[j][1])
        if b > a:
            out.append((a, b))
        if iv1[i][1] < iv2[j][1]:
            i += 1
        else:
            j += 1
    return out


def pct(a, b):
    return 100 * a / b if b > 0 else np.nan


# ── INPUT: Kubios_Samples.csv (kubios/002) ────────────────────────────────────
def read_samples(path):
    """{file name: [(label, start, end), ...]}"""
    if not os.path.isfile(path):
        return None
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        lines = [l.rstrip("\r\n") for l in f if l.strip()]
    for l in lines[1:]:
        x = l.split(",")
        wins = []
        for k in range(2, len(x) - 2, 3):
            wins.append((x[k].strip(), num(x[k + 1]), num(x[k + 2])))
        out[x[0].strip()] = wins
    return out


# ── INPUT: FaceReader detailed log -> face-lost periods ───────────────────────
def index_detailed_logs(pids=None):
    """Find the detailed logs (a 'Video Time' header row). With named pids, only files whose name
    starts with one of them are opened (the Filename row still decides the participant)."""
    rows = []
    files = []
    for f in sorted(glob.glob(os.path.join(FACEREADER_DIR, "*"))):
        b = os.path.basename(f).lower()
        if not b.endswith((".txt", ".xlsx")) or b.startswith("~$") or "heart beat log" in b or "state log" in b \
                or b.endswith("_kubios.txt"):
            continue
        if pids and pid_of(f) not in pids:
            continue
        files.append(f)
    print(f"Looking for detailed logs: {len(files)} file(s) to check in {FACEREADER_DIR}", flush=True)
    for i, f in enumerate(files, 1):
        print(f"  [{i}/{len(files)}] {os.path.basename(f)}", flush=True)
        try:
            g = read_grid(f, nrows=40)
        except Exception:
            continue
        first = as_text(g.iloc[:, 0])
        if not (first == "Video Time").any():
            continue
        if "state log" in first.iloc[0].lower() or "heart beat log" in first.iloc[0].lower():
            continue
        src = None
        for j in range(len(g)):
            if re.match(r"^file ?name", first.iloc[j], re.IGNORECASE) and g.shape[1] > 1:
                src = str(g.iat[j, 1])
                break
        rows.append({"path": f, "src": src or os.path.basename(f), "pid": pid_of(src or f),
                     "mtime": os.path.getmtime(f)})
    return pd.DataFrame(rows, columns=["path", "src", "pid", "mtime"])


def _runs(mask, t, t_next, label=None):
    """Consecutive True frames -> [(start, end, label_of_first_frame)]."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and mask[j + 1]:
            j += 1
        out.append((t[i], t_next[j], "" if label is None else label[i]))
        i = j + 1
    return out


def read_detailed_log(path):
    """Per-frame face and heart-rate status from a FaceReader detailed log, as periods on the video clock:
    {'face_lost': [(s, e, code)], 'hr_unknown': [...], 'low_conf': [...], 'hr_warning': [(s, e, message)],
     'conf': (t, confidence) arrays}, plus metadata."""
    g = read_grid(path)
    first = as_text(g.iloc[:, 0])
    h = first[first == "Video Time"].index[0]
    meta = {}
    for i in range(h):
        k = first.iloc[i].lower()
        v = g.iat[i, 1] if g.shape[1] > 1 else None
        if k.startswith("frame rate"):
            meta["fps"] = num(v)
        elif re.match(r"^file ?name", k):
            meta["video"] = str(v)
    header = [x.lower() for x in as_text(g.iloc[h])]
    d = g.iloc[h + 1:]
    t = np.array([hms_to_s(x) for x in d.iloc[:, 0]], dtype=float)
    vals = d.iloc[:, 1:].apply(lambda c: as_text(c).str.upper()).to_numpy()
    ok = ~np.isnan(t)
    t, vals, d = t[ok], vals[ok], d[ok]
    out = {"face_lost": [], "hr_unknown": [], "low_conf": [], "hr_warning": [],
           "conf": (np.array([]), np.array([]))}
    meta["n_frames"] = len(t)
    if len(t) < 2:
        return out, meta
    code = np.full(len(t), "", dtype=object)
    for c in FAIL_CODES:
        hit = (vals == c).any(axis=1) & (code == "")
        code[hit] = c
    failed = code != ""
    meta["pct_failed"] = 100 * failed.mean()
    dt = float(np.median(np.diff(t)))
    t_next = np.append(t[1:], t[-1] + dt)
    meta["log_end"] = t_next[-1]
    out["face_lost"] = _runs(failed, t, t_next, code)

    def col(name):
        k = next((i for i, x in enumerate(header) if x == name), None)
        return None if k is None else as_text(d.iloc[:, k]).to_numpy()
    hr, conf, warn = col("heart rate"), col("heart rate confidence"), col("heart rate warnings")
    meta["has_hr"], meta["has_conf"], meta["has_warn"] = hr is not None, conf is not None, warn is not None
    if hr is not None:   # no heart rate although the face was found (e.g. FaceReader recalibrating)
        hr_num = np.array([num(x) for x in hr])
        out["hr_unknown"] = _runs(np.isnan(hr_num) & ~failed, t, t_next)
        meta["pct_hr_unknown"] = 100 * (np.isnan(hr_num) & ~failed).mean()
    if conf is not None:
        cv = np.array([num(x) for x in conf])
        out["low_conf"] = _runs((cv < LOW_CONF) & ~failed, t, t_next)
        out["conf"] = (t, cv)
    if warn is not None:
        w = np.array([x if x.upper() not in ("", "NONE", "NAN", "UNKNOWN") and x.upper() not in FAIL_CODES else ""
                      for x in warn], dtype=object)
        out["hr_warning"] = _runs(w != "", t, t_next, w)
    return out, meta


# ── INPUT: Kubios report -> RR series per block ───────────────────────────────
def read_kubios_report(path):
    """{'limits': [(start, end)], 'blocks': [DataFrame(time, rr)], 'corrected': [...], 'effective_pct': [...]}"""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        L = [l.rstrip("\r\n") for l in f]
    F = [[c.strip().strip('"') for c in l.split(",")] for l in L]
    first = [x[0] if x else "" for x in F]

    def row_vals(prefix):
        for x in F:
            if x and x[0].lower().startswith(prefix.lower()):
                return [v for v in x[1:] if v != ""]
        return []

    limits = []
    for v in row_vals("Sample limits"):
        p = v.split("-")
        if len(p) == 2:
            limits.append((hms_to_s(p[0]), hms_to_s(p[1])))
    corrected = [num(v) for v in row_vals("Beats corrected:")]
    effective = [num(v) for v in row_vals("Effective data length (%)")]

    i_rr = next((i for i, s in enumerate(first) if s.upper().startswith("RR INTERVAL DATA")), None)
    if i_rr is None:
        raise ValueError("no 'RR INTERVAL DATA' section")
    names = F[i_rr + 1]
    starts = [k for k, v in enumerate(names) if v]
    if not starts:
        raise ValueError("RR INTERVAL DATA: no block names")

    def is_num_row(x):
        return any(not np.isnan(num(x[k])) for k in starts if k < len(x))

    i = i_rr + 2
    while i < len(F) and not is_num_row(F[i]):
        i += 1
    head = F[i_rr + 2:i]
    j = i
    while j < len(F) and any(F[j]) and is_num_row(F[j]):
        j += 1
    body = F[i:j]
    width = max([len(x) for x in body + head] + [max(starts) + 1])
    colname = [" ".join(h[k] for h in head if k < len(h) and h[k]).lower() for k in range(width)]
    ends = starts[1:] + [width]
    blocks = []
    for a, b in zip(starts, ends):
        tcol = next((k for k in range(a, b) if "time" in colname[k]), None)
        rcol = next((k for k in range(a, b) if "rr interval" in colname[k]), None)
        if tcol is None or rcol is None:
            raise ValueError(f"RR INTERVAL DATA: no Time / RR interval column for block {names[a]}")
        t = np.array([num(x[tcol]) if tcol < len(x) else np.nan for x in body])
        r = np.array([num(x[rcol]) if rcol < len(x) else np.nan for x in body])
        ok = ~np.isnan(t) & ~np.isnan(r)
        blocks.append(pd.DataFrame({"time": t[ok], "rr": r[ok]}))
    return {"limits": limits, "blocks": blocks, "names": [names[a] for a in starts],
            "corrected": corrected, "effective_pct": effective}


def kubios_noise(kub, raw, a, b):
    """Kubios noise in one block, on one clock. kub: DataFrame(time, rr) = Kubios' RR series; raw: the beat
    times Kubios was given; (a, b) = block window. Returns (corrected intervals, excluded intervals, counts).
      corrected  beats Kubios kept but gave another RR (changed) or added (inserted), and raw beats it
                 deleted outside excluded stretches (removed)
      excluded   stretches with no Kubios beats: Kubios left them out of the analysis (this is what lowers
                 'Effective data length'). A gap shows as a Kubios beat whose time is more than its RR +
                 GAP_TOL_S after the previous Kubios beat; block edges without beats count too."""
    kt, kr = kub["time"].to_numpy(), kub["rr"].to_numpy()
    raw = np.asarray(raw)
    raw_rr = np.diff(raw, prepend=np.nan)
    corr, excl = [], []
    n = {"n_changed": 0, "n_inserted": 0, "n_removed": 0, "n_in_excluded": 0, "n_gaps": 0}
    if not len(kt):
        return [], [(a, b)], n
    matched = np.zeros(len(raw), dtype=bool)
    for i, (t, r) in enumerate(zip(kt, kr)):
        k = int(np.searchsorted(raw, t))
        cand = [c for c in (k - 1, k) if 0 <= c < len(raw)]
        c = min(cand, key=lambda c: abs(raw[c] - t)) if cand else None
        is_raw = c is not None and abs(raw[c] - t) <= MATCH_TOL_S
        if is_raw:
            matched[c] = True
        prev = kt[i - 1] if i > 0 else None
        if prev is not None and (t - prev) - r > GAP_TOL_S:          # excluded stretch before this beat
            excl.append((prev, t - r))
            n["n_gaps"] += 1
            # the first beat after a gap: its raw interval reaches back across the excluded stretch, so it
            # can't be judged against it - not counted as changed (Kubios doesn't count it either)
            if not is_raw:
                n["n_inserted"] += 1
                corr.append((t - r, t))
            continue
        if not is_raw:                                               # inserted: the raw gap it sits in
            n["n_inserted"] += 1
            lo = raw[k - 1] if k - 1 >= 0 else t - r
            hi = raw[k] if k < len(raw) else t
            corr.append((lo, hi))
            continue
        ref = (t - prev) if prev is not None else raw_rr[c]
        if np.isfinite(ref) and abs(ref - r) > RR_TOL_S:              # kept the time, changed the RR
            n["n_changed"] += 1
            corr.append((t - r if prev is None else prev, t))
    if kt[0] - kr[0] - a > EDGE_TOL_S:
        excl.append((a, kt[0] - kr[0]))
    if b - kt[-1] > EDGE_TOL_S:
        excl.append((kt[-1], b))
    excl = merge(clip(excl, a, b))
    # raw beats Kubios didn't keep, between its first and last beat (a beat exactly on a block edge is
    # Kubios' choice of sample boundary, not a deletion)
    inside = (raw > max(a, kt[0] + MATCH_TOL_S)) & (raw < min(b, kt[-1] - MATCH_TOL_S)) & ~matched
    for c in np.where(inside)[0]:
        if any(s <= raw[c] <= e for s, e in excl):
            n["n_in_excluded"] += 1
        else:
            n["n_removed"] += 1
            corr.append((raw[c - 1] if c > 0 else raw[c], raw[c + 1] if c + 1 < len(raw) else raw[c]))
    return merge(clip(corr, a, b)), excl, n


# ── PER PARTICIPANT ───────────────────────────────────────────────────────────
def pick_report(pid):
    files = []
    for d in REPORT_DIRS:
        if os.path.isdir(d):
            files += [f for f in glob.glob(os.path.join(d, "*_hrv.csv"))
                      if pid_of(f) == pid and "facereader" in os.path.basename(f).lower()]
    files = sorted(set(files), key=os.path.getmtime, reverse=True)
    return files


def pick_mat(pid):
    """Newest <pid>_*facereader*_hrv.mat (Kubios results saved as MATLAB) in the report folders, or None."""
    files = []
    for d in REPORT_DIRS:
        if os.path.isdir(d):
            files += [f for f in glob.glob(os.path.join(d, "*.mat"))
                      if pid_of(f) == pid and "facereader" in os.path.basename(f).lower()]
    files = sorted(set(files), key=os.path.getmtime, reverse=True)
    return files[0] if files else None


def read_kubios_mat(path):
    """Kubios' own noise segments and corrected beats from a Kubios results .mat (Kubios clock, 0 = first
    beat). Res.HRV.Param.NoiseSegments = the red segments (automatic noise detection, plus any marked by
    hand); Res.HRV.Data.RRcorrtimes = times of the corrected beats; Res.HRV.Param.Segments = the samples.
    Checked on m9351 (30 Nov 2026): 9 segments, 262.3 s = Kubios' 'Noise 00:04:22'; corrected beats per
    sample = 'Beats corrected'."""
    def arr(x):
        return np.asarray(x, dtype=float)
    try:
        import h5py                                    # Kubios saves MATLAB v7.3 (HDF5) files
        with h5py.File(path, "r") as h:
            g = lambda k: arr(h[k]) if k in h else None
            ns, ct = g("Res/HRV/Param/NoiseSegments"), g("Res/HRV/Data/RRcorrtimes")
            seg, t, rr = g("Res/HRV/Param/Segments"), g("Res/HRV/Data/T_RR"), g("Res/HRV/Data/RR")
    except ImportError:
        raise RuntimeError("h5py not installed (pip install h5py) - needed to read Kubios .mat files")
    except OSError:                                    # older MATLAB format
        import scipy.io
        m = scipy.io.loadmat(path, squeeze_me=True, struct_as_record=False)["Res"]
        ns = arr(getattr(m.HRV.Param, "NoiseSegments", []))
        ct = arr(getattr(m.HRV.Data, "RRcorrtimes", []))
        seg, t, rr = arr(m.HRV.Param.Segments), arr(m.HRV.Data.T_RR), arr(m.HRV.Data.RR)

    def pairs(x):
        if x is None or x.size < 2:
            return []
        x = x.reshape(2, -1) if x.shape[0] == 2 or x.ndim == 1 else x.T
        return [(float(a), float(b)) for a, b in zip(x[0], x[1])]
    t = np.ravel(t) if t is not None else np.array([])
    rr = np.ravel(rr) if rr is not None else np.array([])
    ct = np.ravel(ct) if ct is not None else np.array([])
    corr = []                                          # each corrected beat: its RR interval
    for c in ct:
        k = int(np.argmin(np.abs(t - c))) if len(t) else -1
        start = t[k - 1] if k > 0 else c - (rr[0] if len(rr) else 0.8)
        corr.append((float(start), float(c)))
    return {"noise": merge(pairs(ns)), "corrected_times": ct, "corrected": corr, "segments": pairs(seg)}


def do_participant(pid, logs, samples, checks):
    def skip(why):
        checks.append({"participant_id": pid, "what": "skipped", "note": why})
        return None

    # Kubios inputs
    if samples is None:
        return skip(f"no {os.path.join(FACEREADER_DIR, 'Kubios_Samples.csv')} - run kubios/002")
    k_txt = [k for k in samples if pid_of(k) == pid and k.lower().endswith("_kubios.txt")]
    k_log = [k for k in samples if pid_of(k) == pid and "heart beat log" in k.lower()]
    if not k_txt or not k_log:
        return skip("no _kubios.txt and heart beat log rows in facereader/Kubios_Samples.csv - rerun kubios/002")
    w_txt, w_log = samples[k_txt[0]], samples[k_log[0]]
    txt_path = os.path.join(FACEREADER_DIR, k_txt[0])
    if not os.path.isfile(txt_path):
        return skip(f"{k_txt[0]} not found in {FACEREADER_DIR}")
    raw = np.sort(np.loadtxt(txt_path, ndmin=1))
    if not len(raw):
        return skip(f"{k_txt[0]} has no beats")
    d = np.array([wl[1] - wt[1] for wt, wl in zip(w_txt, w_log)])
    d = d[np.isfinite(d)]
    if not len(d):
        return skip("no sample windows in facereader/Kubios_Samples.csv")
    # Kubios time 0 = the first beat in the file; the _kubios.txt row's windows are on that clock,
    # the heart beat log row's on the video clock, so their difference = the first beat's video time
    first_beat_video = float(np.median(d))
    if abs(first_beat_video) < 1e-6:
        return skip("Kubios_Samples.csv rows are unshifted (kubios/002 run with --origin video) - rerun 002, then Kubios")
    raw_video = raw - raw[0] + first_beat_video      # raw beats on the video clock

    reports = pick_report(pid)
    if not reports:
        return skip("no <pid>_*facereader*_hrv.csv Kubios report found")
    if len(reports) > 1:
        checks.append({"participant_id": pid, "what": "note",
                       "note": "older reports not used: " + "; ".join(os.path.basename(r) for r in reports[1:])})
    try:
        rep = read_kubios_report(reports[0])
    except Exception as e:
        return skip(f"Kubios report unreadable ({os.path.basename(reports[0])}): {e}")
    # time-origin check (as in 08): report sample limits must match the _kubios.txt row
    kub_wins = [(s, e) for _, s, e in w_txt]   # already on the Kubios clock
    m = min(len(rep["limits"]), len(kub_wins))
    if m:
        err = max(abs(rep["limits"][i][0] - kub_wins[i][0]) for i in range(m) if np.isfinite(kub_wins[i][0]))
        if err > SAMPLE_TOL_S:
            return skip(f"report sample limits don't match Kubios_Samples.csv (off by {err:.1f} s) - "
                        "probably made with the old video-time windows (before 16 Nov): redo it in Kubios")
    else:
        checks.append({"participant_id": pid, "what": "flag", "note": "no 'Sample limits' in report - time origin not checked"})

    # Kubios' own noise segments from the .mat, if it was saved (else: found as gaps in the RR series)
    kmat, mat_path = None, pick_mat(pid)
    if mat_path:
        try:
            kmat = read_kubios_mat(mat_path)
            err = max((abs(sa - wt[1]) for (sa, _), wt in zip(kmat["segments"], w_txt) if np.isfinite(wt[1])),
                      default=0.0)
            if err > SAMPLE_TOL_S:
                checks.append({"participant_id": pid, "what": "flag", "note": f"{os.path.basename(mat_path)}: samples "
                               f"don't match Kubios_Samples.csv (off by {err:.1f} s) - .mat not used"})
                kmat = None
        except Exception as e:
            checks.append({"participant_id": pid, "what": "flag",
                           "note": f"{os.path.basename(mat_path)} unreadable ({e}) - noise found as gaps instead"})
            kmat = None
    noise_source = "kubios_mat" if kmat else "gap_detection"

    # detailed log
    cand = logs[logs["pid"] == pid].copy()
    if not len(cand):
        return skip("no FaceReader detailed log ('Video Time' header) in " + FACEREADER_DIR)
    cand["is_1to1"] = cand["src"].str.lower().str.contains("1to1")
    cand = cand.sort_values(["is_1to1", "mtime"], ascending=[False, False])
    if len(cand) > 1:
        checks.append({"participant_id": pid, "what": "note",
                       "note": "other detailed logs not used: " + "; ".join(os.path.basename(p) for p in cand["path"].iloc[1:])})
    log_path = cand["path"].iloc[0]
    print(f"  reading {os.path.basename(log_path)}", flush=True)
    try:
        fr, meta = read_detailed_log(log_path)
    except Exception as e:
        return skip(f"detailed log unreadable ({os.path.basename(log_path)}): {e}")
    losses = fr["face_lost"]
    missing = [n for n, k in (("Heart Rate", "has_hr"), ("Heart rate confidence", "has_conf"),
                              ("Heart Rate Warnings", "has_warn")) if not meta.get(k)]
    if missing:
        checks.append({"participant_id": pid, "what": "flag",
                       "note": "detailed log has no " + ", ".join(missing) + " column(s) - export them to compare"})
    if not np.isnan(meta.get("fps", np.nan)) and meta["fps"] < MIN_LOG_FPS:
        checks.append({"participant_id": pid, "what": "flag",
                       "note": f"detailed log exported at {meta['fps']} fps: face-loss times are coarse - re-export every frame"})


    rows, periods = [], []
    shift = first_beat_video                         # Kubios clock -> video clock
    lost_all = merge([(s0, e0) for s0, e0, _ in losses])
    cond_all = {                                     # FaceReader conditions, whole recording
        "face_lost": lost_all,
        "face_window": merge([(s0, e0 + RECAL_AFTER_S) for s0, e0 in lost_all]),
        "hr_unknown": merge([(s0, e0) for s0, e0, _ in fr["hr_unknown"]]),
        "low_conf": merge([(s0, e0) for s0, e0, _ in fr["low_conf"]]),
        "hr_warning": merge([(s0, e0) for s0, e0, _ in fr["hr_warning"]]),
    }
    cond_all["any_fr_flag"] = merge(cond_all["face_window"] + cond_all["hr_unknown"] + cond_all["low_conf"]
                                    + cond_all["hr_warning"])
    have = {"face_lost": True, "face_window": True, "hr_unknown": meta.get("has_hr", False),
            "low_conf": meta.get("has_conf", False), "hr_warning": meta.get("has_warn", False), "any_fr_flag": True}
    ct, cv = fr["conf"]
    for bi, (label, a, b) in enumerate(w_log):
        if not (np.isfinite(a) and np.isfinite(b)):
            checks.append({"participant_id": pid, "what": "flag", "note": f"{label}: no window in Kubios_Samples.csv"})
            continue
        if bi >= len(rep["blocks"]):
            checks.append({"participant_id": pid, "what": "flag", "note": f"{label}: not in the Kubios report"})
            continue
        kub = rep["blocks"][bi].copy()
        kub["time"] = kub["time"] + shift
        corr, excl, n = kubios_noise(kub, raw_video, a, b)
        gap_excl_s = total(excl)
        if kmat:                                       # Kubios' own times: noise segments + corrected beats
            excl = merge(clip([(s0 + shift, e0 + shift) for s0, e0 in kmat["noise"]], a, b))
            corr = merge(clip([(s0 + shift, e0 + shift) for s0, e0 in kmat["corrected"]], a, b))
            n_mat_corr = int(np.sum((kmat["corrected_times"] + shift >= a) & (kmat["corrected_times"] + shift < b)))
        # The comparison is with Kubios' NOISE SEGMENTS (automatic noise detection, red in Kubios =
        # 'excluded' here). Corrected beats (beat correction) are reported separately, not compared.
        noise = excl
        block_s = b - a
        if meta.get("log_end") is not None and meta["log_end"] < b - 1:
            checks.append({"participant_id": pid, "what": "flag",
                           "note": f"{label}: detailed log ends {b - meta['log_end']:.1f} s before the block ends"})
        rep_corr = rep["corrected"][bi] if bi < len(rep["corrected"]) else np.nan
        rep_eff = rep["effective_pct"][bi] if bi < len(rep["effective_pct"]) else np.nan
        excl_s, corr_s, noise_s = total(excl), total(corr), total(noise)
        excl_exp = (100 - rep_eff) / 100 * block_s if np.isfinite(rep_eff) else np.nan
        n_corr = n_mat_corr if kmat else n["n_changed"] + n["n_inserted"] + n["n_removed"]
        row = {"participant_id": pid, "crossed": pid in CROSSED, "noise_source": noise_source,
               "block": label, "block_start_s": a,
               "block_end_s": b, "block_s": block_s,
               "noise_s": noise_s, "noise_pct": pct(noise_s, block_s), "n_noise_periods": len(noise),
               "corrected_s": corr_s, "excluded_s": excl_s, "excluded_expected_s": excl_exp,
               "excluded_by_gap_detection_s": gap_excl_s,
               "effective_pct_report": rep_eff, "n_kubios_beats": len(kub), **n,
               "n_corrected_found": n_corr, "n_corrected_report": rep_corr}
        for name, iv in cond_all.items():
            c_iv = clip(iv, a, b)
            c_s, ov = total(c_iv), total(intersect(noise, c_iv))
            row[f"{name}_s"] = c_s if have[name] else np.nan
            row[f"{name}_pct"] = pct(c_s, block_s) if have[name] else np.nan
            row[f"noise_in_{name}_s"] = ov if have[name] else np.nan
            row[f"pct_noise_in_{name}"] = pct(ov, noise_s) if have[name] else np.nan
            row[f"enrichment_{name}"] = (pct(ov, noise_s) / pct(c_s, block_s)
                                         if have[name] and c_s > 0 and noise_s > 0 else np.nan)
        row["noise_outside_any_fr_flag_s"] = noise_s - row["noise_in_any_fr_flag_s"]
        row["excluded_in_face_window_s"] = total(intersect(excl, clip(cond_all["face_window"], a, b)))
        if len(ct):                                   # FaceReader's confidence inside vs outside the noise
            sel = (ct >= a) & (ct < b) & np.isfinite(cv)
            inn = np.array([any(s0 <= x < e0 for s0, e0 in noise) for x in ct[sel]]) if noise else np.zeros(sel.sum(), bool)
            row["conf_mean_in_noise"] = float(np.mean(cv[sel][inn])) if inn.any() else np.nan
            row["conf_mean_outside_noise"] = float(np.mean(cv[sel][~inn])) if (~inn).any() else np.nan
        flags = []
        if not kmat and np.isfinite(excl_exp) and abs(excl_s - excl_exp) > max(5.0, 0.1 * excl_exp):
            flags.append(f"noise-segment time found {excl_s:.0f} s vs {excl_exp:.0f} s from Effective data length")
        if np.isfinite(rep_corr) and abs(n_corr - rep_corr) > (0 if kmat else 1):
            flags.append(f"found {n_corr} corrected beats, report says {rep_corr:.0f}")
        row["flags"] = "; ".join(flags)
        rows.append(row)

        def add(kind, s0, e0, detail="", **extra):
            s2, e2 = max(s0, a), min(e0, b)
            other = cond_all["any_fr_flag"] if kind.startswith("kubios") else noise   # noise = noise segments
            ov = total(intersect([(s2, e2)], clip(other, a, b))) if e2 > s2 else 0.0
            periods.append({"participant_id": pid, "block": label, "type": kind, "detail": detail,
                            "start_s": s2, "end_s": max(e2, s2), "duration_s": max(e2 - s2, 0.0),
                            "t_from_block_start_s": s2 - a, **extra,
                            "overlap_other_s": ov, "overlap_other_pct": pct(ov, e2 - s2)})
        for s0, e0, code in losses:
            if e0 + RECAL_AFTER_S > a and s0 < b:
                add("face_lost", s0, e0, code, loss_start_s=s0, loss_end_s=e0,
                    window_end_s=min(e0 + RECAL_AFTER_S, b))
        for kind in ("hr_unknown", "low_conf", "hr_warning"):
            for s0, e0, det in fr[kind]:
                if e0 > a and s0 < b:
                    add(kind, s0, e0, det)
        for s0, e0 in corr:
            add("kubios_corrected", s0, e0)
        for s0, e0 in excl:
            add("kubios_excluded", s0, e0)
    for r in rows:
        if r["flags"]:
            checks.append({"participant_id": pid, "what": "flag", "note": f"{r['block']}: {r['flags']}"})
    checks.append({"participant_id": pid, "what": "used",
                   "note": f"noise from {'Kubios .mat ' + os.path.basename(mat_path) if kmat else 'gap detection (no .mat)'}; "
                           f"log {os.path.basename(log_path)} ({meta.get('pct_failed', np.nan):.1f}% frames failed, "
                           f"{meta.get('pct_hr_unknown', np.nan):.1f}% no heart rate with face found); "
                           f"report {os.path.basename(reports[0])}; first beat at {first_beat_video:.3f} s video time"})
    return rows, periods, losses


CONDITIONS = ["face_lost", "face_window", "hr_unknown", "low_conf", "hr_warning", "any_fr_flag"]


def summarise(by_block):
    secs = ["block_s", "noise_s", "corrected_s", "excluded_s", "excluded_expected_s", "n_noise_periods",
            "n_kubios_beats", "n_changed", "n_inserted", "n_removed", "n_in_excluded", "n_gaps",
            "n_corrected_found", "n_corrected_report", "noise_outside_any_fr_flag_s", "excluded_in_face_window_s"]
    secs += [f"{c}_s" for c in CONDITIONS] + [f"noise_in_{c}_s" for c in CONDITIONS]
    secs = [c for c in secs if c in by_block.columns]
    g = by_block.groupby("participant_id", as_index=False)[secs].sum(min_count=1)
    g.insert(1, "n_blocks", by_block.groupby("participant_id").size().to_numpy())
    g.insert(2, "crossed", by_block.groupby("participant_id")["crossed"].first().to_numpy())
    g["noise_pct"] = 100 * g["noise_s"] / g["block_s"]
    for c in CONDITIONS:
        if f"{c}_s" not in g:
            continue
        g[f"{c}_pct"] = 100 * g[f"{c}_s"] / g["block_s"]
        g[f"pct_noise_in_{c}"] = 100 * g[f"noise_in_{c}_s"] / g["noise_s"].where(g["noise_s"] > 0)
        g[f"enrichment_{c}"] = g[f"pct_noise_in_{c}"] / g[f"{c}_pct"].where(g[f"{c}_pct"] > 0)
    g["n_blocks_flagged"] = by_block.groupby("participant_id")["flags"].apply(lambda x: int((x != "").sum())).to_numpy()
    return g


def pooled(by_block):
    """One line per FaceReader condition, over all blocks of the participants in by_block."""
    B, N = by_block["block_s"].sum(), by_block["noise_s"].sum()
    out = []
    for c in CONDITIONS:
        d = by_block[by_block[f"{c}_s"].notna()]
        if not len(d):
            continue
        b_, n_ = d["block_s"].sum(), d["noise_s"].sum()
        share = 100 * d[f"{c}_s"].sum() / b_
        in_ = 100 * d[f"noise_in_{c}_s"].sum() / n_ if n_ > 0 else np.nan
        cov = 100 * d[f"noise_in_{c}_s"].sum() / d[f"{c}_s"].sum() if d[f"{c}_s"].sum() > 0 else np.nan
        out.append({"condition": c, "pct_of_time": round(share, 1), "pct_of_noise_in_it": round(in_, 1),
                    "enrichment": round(in_ / share, 2) if share > 0 else np.nan,
                    "pct_of_it_noisy": round(cov, 1), "n_blocks": len(d)})
    return pd.DataFrame(out)


def participants(named, include_pilots, logs):
    if named:
        return sorted({p.lower() for p in named})
    found = set(logs["pid"]) | {pid_of(f) for f in glob.glob(os.path.join(FACEREADER_DIR, "*_facereader_beats_kubios.txt"))}
    try:
        sys.path.insert(0, os.path.join(REPO_ROOT, "analysis"))
        import participant_status as ps
        status_of = ps.status_of
    except Exception as e:
        print(f"WARNING: participant_status.csv not used ({e}) - everyone found is included")
        status_of = lambda pid: "main"  # noqa: E731
    keep = [p for p in sorted(found) if status_of(p) == "main" or (include_pilots and status_of(p) == "pilot")]
    left = sorted(found - set(keep))
    if left:
        print(f"Left out (participant_status.csv{'' if include_pilots else '; add --pilots for pilots'}): {', '.join(left)}\n")
    return keep


def _write_csv(df, name):
    """Write via a temporary file, so a stopped run never leaves a half-written CSV. If the file is open
    (e.g. in Excel) the write fails: warn and carry on - the next save retries."""
    path = os.path.join(OUT_DIR, name)
    tmp = path + ".tmp"
    try:
        df.to_csv(tmp, index=False)
        os.replace(tmp, path)
        return True
    except PermissionError:
        print(f"  WARNING: could not write {name} (open in another program?) - will retry after the next participant")
        return False


def _read_kept(name, pids_now):
    """Rows of an existing output for participants NOT in this run, so a run on a few people doesn't wipe
    everyone else's results."""
    path = os.path.join(OUT_DIR, name)
    if not os.path.isfile(path):
        return pd.DataFrame()
    try:
        d = pd.read_csv(path, dtype={"participant_id": str})
    except Exception:
        return pd.DataFrame()
    if "participant_id" not in d.columns:
        return pd.DataFrame()
    return d[~d["participant_id"].str.lower().isin(pids_now)]


def save_all(kept, checks, results):
    """Rewrite every CSV output with the rows kept from earlier runs + everything done so far in this run."""
    os.makedirs(OUT_DIR, exist_ok=True)
    chk = pd.concat([kept["checks.csv"], pd.DataFrame(checks, columns=["participant_id", "what", "note"])],
                    ignore_index=True)
    _write_csv(chk, "checks.csv")
    by_block = pd.concat([kept["by_block.csv"], pd.DataFrame([r for v in results.values() for r in v[0]])],
                         ignore_index=True)
    periods = pd.concat([kept["periods.csv"], pd.DataFrame([p for v in results.values() for p in v[1]])],
                        ignore_index=True)
    if not len(by_block):
        return None
    by_block = by_block.sort_values(["participant_id", "block_start_s"], kind="stable")
    by_block["flags"] = by_block["flags"].fillna("")
    _write_csv(by_block.round(3), "by_block.csv")
    if len(periods):
        _write_csv(periods.sort_values(["participant_id", "start_s"], kind="stable").round(3), "periods.csv")
    by_pid = summarise(by_block)
    _write_csv(by_pid.round(3), "by_participant.csv")
    return by_pid


def main():
    ap = argparse.ArgumentParser(description="FaceReader face loss vs Kubios noise, per participant x block.")
    ap.add_argument("pids", nargs="*", help="participant IDs (default: everyone found)")
    ap.add_argument("--pilots", action="store_true", help="include pilot participants")
    ap.add_argument("--include-crossed", action="store_true",
                    help="also run the participants in CROSSED (FaceReader beats belong to someone else)")
    args = ap.parse_args()

    named = {p.lower() for p in args.pids} or None
    logs = index_detailed_logs(named)
    print(f"  {len(logs)} detailed log(s) found\n", flush=True)
    samples = read_samples(os.path.join(FACEREADER_DIR, "Kubios_Samples.csv"))
    pids = participants(args.pids, args.pilots, logs)
    if not args.include_crossed:
        left = [p for p in pids if p in CROSSED]
        pids = [p for p in pids if p not in CROSSED]
        if left:
            print(f"Left out - FaceReader beats belong to someone else (CROSSED; --include-crossed to run them): "
                  f"{', '.join(left)}\n")

    # earlier results for everyone NOT in this run are kept; this run's participants are redone
    kept = {n: _read_kept(n, set(pids)) for n in ("checks.csv", "by_block.csv", "periods.csv")}
    if len(kept["by_block.csv"]) and "excluded_s" not in kept["by_block.csv"].columns:
        print("Earlier results are from the old version of this script (no excluded-noise columns) - not kept.")
        kept = {n: pd.DataFrame() for n in kept}
    n_kept = kept["by_block.csv"]["participant_id"].nunique() if len(kept["by_block.csv"]) else 0
    print(f"Saving to {OUT_DIR} after every participant"
          + (f" (keeping earlier results for {n_kept} other participant(s))" if n_kept else "") + "\n", flush=True)

    checks, results, by_pid = [], {}, None
    for n_done, pid in enumerate(pids, 1):
        t0 = time.time()
        print(f"[{n_done}/{len(pids)}] {pid} ...", flush=True)
        try:
            r = do_participant(pid, logs, samples, checks)
        except Exception as e:                       # one bad participant doesn't stop the run
            checks.append({"participant_id": pid, "what": "skipped", "note": f"error: {type(e).__name__}: {e}"})
            r = None
        print(f"  {'done' if r else 'skipped'} ({time.time() - t0:.0f} s)", flush=True)
        if r:
            results[pid] = r
        for c in checks:
            if c["participant_id"] == pid and c["what"] in ("skipped", "flag"):
                print(f"  {pid}: {c['what'].upper()}: {c['note']}")
        by_pid = save_all(kept, checks, results)

    if by_pid is None:
        print(f"\nNo participant could be compared - see {os.path.join(OUT_DIR, 'checks.csv')}")
        return
    print(f"\n{len(results)} of {len(pids)} participants compared in this run -> {OUT_DIR}")
    by_block = pd.read_csv(os.path.join(OUT_DIR, "by_block.csv"), dtype={"participant_id": str})
    use = by_block if args.include_crossed else by_block[~by_block["participant_id"].isin(CROSSED)]
    pool = pooled(use)
    _write_csv(pool, "pooled_conditions.csv")
    B = use["block_s"].sum()
    print(f"\nKubios noise segments (automatic noise detection, red in Kubios): found {100 * use['excluded_s'].sum() / B:.1f}% "
          f"of block time; according to Effective data length {100 * use['excluded_expected_s'].sum() / B:.1f}%. "
          f"(Beat correction, not compared: {100 * use['corrected_s'].sum() / B:.1f}%)")
    print(f"Blocks where the noise-segment time found is off from Effective data length by > 5 s / 10%: "
          f"{use['flags'].fillna('').str.contains('noise-segment time found').sum()} of {len(use)}")
    print("\nFaceReader conditions vs Kubios noise segments, pooled over all blocks "
          f"({use['participant_id'].nunique()} participants{'' if args.include_crossed else ', crossed left out'}):")
    print(pool.to_string(index=False))
    print(f"\n  face_window = face lost + {RECAL_AFTER_S} s; low_conf = confidence < {LOW_CONF}; "
          "any_fr_flag = any of them.\n  pct_of_noise_in_it: how much of the noise it explains; enrichment: vs chance "
          "(1 = none); pct_of_it_noisy: how often it leads to noise.")
    if "conf_mean_in_noise" in use:
        print(f"  FaceReader HR confidence, mean over blocks: in noise {use['conf_mean_in_noise'].mean():.2f}, "
              f"outside noise {use['conf_mean_outside_noise'].mean():.2f}")
    print("Timeline plots: python analysis/kubios/plot_face_loss_vs_kubios_noise.py  (any time, from the CSVs)")


if __name__ == "__main__":
    main()
