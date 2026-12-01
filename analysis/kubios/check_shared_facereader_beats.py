"""
check_shared_facereader_beats.py
================================
Do some participants' FaceReader heart beats contain the SAME data?

check_face_loss_vs_kubios_noise.py found Kubios noise stretches at identical video times (to the ms)
in different participants - impossible for independent recordings. This script compares the beat files
directly, but only WITHIN the groups below (participants suspected of sharing data), pair by pair.

For each pair it puts both participants' beats on the FaceReader video clock (as Kubios and
check_face_loss_vs_kubios_noise.py do) and counts beats that sit at the same time (within MATCH_TOL_S).
Beats fall on video frames (~30 fps), so a few isolated matches happen by chance (~4% of beats); a run
of MIN_RUN or more consecutive matching beats does not. Those runs are listed as shared stretches.

Two things are compared, because the duplication can have happened at either step:
  raw     the beat files given to Kubios (<pid>_facereader_beats_kubios.txt)
  kubios  the beats in each participant's Kubios report (RR INTERVAL DATA, after correction)
  Shared in 'kubios' but not in 'raw' -> the Kubios reports were made from / saved over the wrong file.
  Shared in both                     -> the FaceReader beat data itself is shared.
Whole-file comparison is not enough: two files can differ (length, first beat) and still share stretches.

It also lists, per participant, the input file each Kubios report names ('File name:' line - Kubios
is run by hand, so a report made from another participant's file is flagged), and which video the
FaceReader heart beat log and the detailed log say they analysed ('Filename' rows).

INPUT  (paths from config.py, as kubios/002 writes them)
  FACEREADER_RESULTS_DIR/<pid>_facereader_beats_kubios.txt   beats given to Kubios (first beat at 0 s)
  FACEREADER_RESULTS_DIR/Kubios_Samples.csv                   -> each file's first-beat video time
  FACEREADER_RESULTS_DIR/<pid>* heart beat log.(txt|xlsx)     -> 'Filename' row
  FACEREADER_RESULTS_DIR detailed logs                        -> 'Filename' row (same search as the check script)
  <pid>_*facereader*_hrv.csv Kubios report (same search as the check script) -> its beats + 'File name:' line

OUTPUT  (FACEREADER_RESULTS_DIR/face_loss_vs_kubios_noise/)
  shared_beats_files.csv     one row per participant: beat count, first beat, file checksum, the input
                             file named in the Kubios report (+ whether it is this participant's),
                             videos named in the heart beat log and the detailed log
  shared_beats_pairs.csv     one row per pair, for raw and kubios: % of each one's beats at the same
                             time, shared stretches (n, seconds, longest)
  shared_beats_stretches.csv every shared stretch: source (raw / kubios), start/end (video time), n beats

USAGE
  python analysis/kubios/check_shared_facereader_beats.py                      # the groups below
  python analysis/kubios/check_shared_facereader_beats.py --group 7280 d9466   # your own group(s);
  python analysis/kubios/check_shared_facereader_beats.py --group a b --group c d e
"""

import argparse
import hashlib
import importlib.util
import itertools
import os
import re
import sys

import numpy as np
import pandas as pd

# Groups suspected of sharing beats (from by_block.csv / periods.csv, 24 Nov 2026): identical noise
# stretches on the video clock and/or the same first-beat time.
GROUPS = [
    ["7280", "d9466", "d9858", "s9642", "un2956", "d0866"],   # first beat 2.866 s (d0866: 3.633 s)
    ["c4471", "e7452", "l8403"],                              # first beat 1.900 s
    ["a4124", "h7873", "i4488", "s0911"],                     # 1.466 s (s0911: 14.866 s)
    ["r4598", "r9847", "s3730"],                              # weaker
    ["e4536", "e4950"],                                       # weaker
    ["s1344", "s9770"],                                       # same first beat (5.200 s) only
]
MATCH_TOL_S = 0.001   # same beat if within 1 ms on the video clock (shared data match exactly)
MIN_RUN = 5           # consecutive matching beats needed to call it a shared stretch


# ── reuse the readers of check_face_loss_vs_kubios_noise.py (same folder) ─────
_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("flkn", os.path.join(_here, "check_face_loss_vs_kubios_noise.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)
FACEREADER_DIR, OUT_DIR = M.FACEREADER_DIR, M.OUT_DIR


def filename_row(path):
    """The 'Filename' row of a FaceReader log (the video it analysed), or ''."""
    try:
        g = M.read_grid(path, nrows=40)
    except Exception as e:
        return f"(unreadable: {e})"
    first = M.as_text(g.iloc[:, 0])
    for i in range(len(g)):
        if re.match(r"^file ?name", first.iloc[i], re.IGNORECASE) and g.shape[1] > 1:
            return str(g.iat[i, 1])
    return ""


def load_participant(pid, samples, logs):
    info = {"participant_id": pid}
    txt = os.path.join(FACEREADER_DIR, f"{pid}_facereader_beats_kubios.txt")
    if not os.path.isfile(txt):   # case-insensitive fallback
        hits = [f for f in os.listdir(FACEREADER_DIR) if f.lower() == os.path.basename(txt).lower()]
        txt = os.path.join(FACEREADER_DIR, hits[0]) if hits else None
    if not txt:
        info["problem"] = "no _facereader_beats_kubios.txt"
        return info, None
    raw = np.sort(np.loadtxt(txt, ndmin=1))
    with open(txt, "rb") as f:
        info["md5"] = hashlib.md5(f.read()).hexdigest()
    info["beats_file"] = os.path.basename(txt)

    # first beat's video time = heart beat log row - _kubios.txt row in Kubios_Samples.csv
    shift = np.nan
    if samples:
        k_txt = [k for k in samples if M.pid_of(k) == pid and k.lower().endswith("_kubios.txt")]
        k_log = [k for k in samples if M.pid_of(k) == pid and "heart beat log" in k.lower()]
        if k_txt and k_log:
            d = np.array([wl[1] - wt[1] for wt, wl in zip(samples[k_txt[0]], samples[k_log[0]])])
            d = d[np.isfinite(d)]
            if len(d):
                shift = float(np.median(d))
    if not np.isfinite(shift):
        info["problem"] = "no first-beat time in Kubios_Samples.csv - compared on the Kubios clock instead"
        shift = 0.0
    video = raw - raw[0] + shift
    info.update(n_beats=len(raw), first_beat_video_s=round(shift, 3), last_beat_video_s=round(video[-1], 3))
    info.update({f"all_{k}": v for k, v in ibi_stats(video).items()})

    # Kubios report: its beats (all blocks, video clock) and the input file it names
    kub = None
    reports = M.pick_report(pid)
    if reports:
        info["kubios_report"] = os.path.basename(reports[0])
        with open(reports[0], encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                if line.lower().startswith("file name:"):
                    info["kubios_report_input"] = line.split(":", 1)[1].strip().strip(",")
                    break
        name = os.path.basename(str(info.get("kubios_report_input", "")).replace("\\", "/"))
        info["report_input_matches_pid"] = M.pid_of(name) == pid if name else None
        try:
            rep = M.read_kubios_report(reports[0])
            t = np.concatenate([d["time"].to_numpy() for d in rep["blocks"]]) if rep["blocks"] else np.array([])
            kub = np.unique(t + shift)
            info["n_kubios_beats"] = len(kub)
        except Exception as e:
            info["problem"] = f"Kubios report unreadable: {e}"
    else:
        info["kubios_report"] = ""

    hb = [f for f in os.listdir(FACEREADER_DIR)
          if M.pid_of(f) == pid and "heart beat log" in f.lower() and f.lower().endswith((".txt", ".xlsx"))
          and not f.startswith("~$")]
    info["heart_beat_log"] = "; ".join(hb)
    info["heart_beat_log_video"] = "; ".join(filename_row(os.path.join(FACEREADER_DIR, f)) for f in hb)
    det = logs[logs["pid"] == pid]
    info["detailed_log"] = "; ".join(os.path.basename(p) for p in det["path"])
    info["detailed_log_video"] = "; ".join(det["src"])
    return info, {"raw": video, "kubios": kub}


def ibi_stats(t):
    """Beat-interval regularity: real rPPG beats vary; made-up (filled-in) beats repeat one interval."""
    ibi = np.diff(np.asarray(t)) * 1000
    ibi = ibi[(ibi > 250) & (ibi < 2000)]            # ignore face-loss gaps
    if len(ibi) < 5:
        return {"ibi_mean_ms": np.nan, "ibi_sd_ms": np.nan, "rmssd_ms": np.nan, "pct_modal_ibi": np.nan,
                "n_distinct_ibi": 0}
    r = np.round(ibi).astype(int)
    vals, counts = np.unique(r // 2 * 2, return_counts=True)   # 2-ms bins (frame times vary by <1 ms)
    return {"ibi_mean_ms": round(float(ibi.mean()), 1), "ibi_sd_ms": round(float(ibi.std()), 1),
            "rmssd_ms": round(float(np.sqrt(np.mean(np.diff(ibi) ** 2))), 1),
            "pct_modal_ibi": round(100 * counts.max() / len(r), 1), "n_distinct_ibi": int(len(vals))}


def compare(a, b):
    """Matched flags for a's beats, and the shared runs (start, end, n) on the video clock."""
    k = np.searchsorted(b, a)
    lo = np.abs(a - b[np.clip(k - 1, 0, len(b) - 1)])
    hi = np.abs(a - b[np.clip(k, 0, len(b) - 1)])
    hit = np.minimum(lo, hi) <= MATCH_TOL_S
    runs, i = [], 0
    while i < len(a):
        if not hit[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(a) and hit[j + 1]:
            j += 1
        if j - i + 1 >= MIN_RUN:
            runs.append((a[i], a[j], j - i + 1))
        i = j + 1
    return hit, runs


def main():
    ap = argparse.ArgumentParser(description="Compare FaceReader beat files within groups of participants.")
    ap.add_argument("--group", nargs="+", action="append", metavar="PID",
                    help="a group of participant IDs to compare pairwise (repeatable); default: GROUPS in the script")
    args = ap.parse_args()
    groups = [[p.lower() for p in g] for g in (args.group or GROUPS)]
    pids = sorted({p for g in groups for p in g})

    samples = M.read_samples(os.path.join(FACEREADER_DIR, "Kubios_Samples.csv"))
    print("Reading the detailed logs' Filename rows ...", flush=True)
    logs = M.index_detailed_logs(set(pids))
    infos, beats = {}, {}
    for pid in pids:
        info, v = load_participant(pid, samples, logs)
        infos[pid] = info
        if v is not None:
            beats[pid] = v
        if info.get("problem"):
            print(f"  {pid}: {info['problem']}")
        if info.get("report_input_matches_pid") is False:
            print(f"  {pid}: KUBIOS REPORT WAS MADE FROM ANOTHER FILE: {info['kubios_report_input']}")

    pair_rows, stretch_rows = [], []
    for gi, g in enumerate(groups, 1):
        print(f"\nGroup {gi}: {', '.join(g)}")
        for a, b in itertools.combinations(g, 2):
            if a not in beats or b not in beats:
                print(f"  {a} vs {b}: skipped (beat file missing)")
                continue
            row = {"group": gi, "a": a, "b": b,
                   "identical_beat_file": infos[a].get("md5") == infos[b].get("md5")}
            msg = []
            # raw = beat files given to Kubios; kubios = beats in the Kubios reports (after correction)
            for src in ("raw", "kubios"):
                x, y = beats[a][src], beats[b][src]
                if x is None or y is None or not len(x) or not len(y):
                    msg.append(f"{src}: n/a")
                    continue
                hit_x, runs = compare(x, y)
                hit_y, _ = compare(y, x)
                in_runs = sum(n for _, _, n in runs)
                row.update({f"{src}_pct_a_matched": round(100 * hit_x.mean(), 1),
                            f"{src}_pct_b_matched": round(100 * hit_y.mean(), 1),
                            f"{src}_n_shared_stretches": len(runs),
                            f"{src}_pct_a_in_stretches": round(100 * in_runs / len(x), 1),
                            f"{src}_shared_s": round(sum(e - s0 for s0, e, _ in runs), 1),
                            f"{src}_longest_stretch_s": round(max((e - s0 for s0, e, _ in runs), default=0.0), 1)})
                shared_beats = []
                for s0, e, n in runs:
                    seg = x[(x >= s0 - 1e-9) & (x <= e + 1e-9)]
                    if src == "raw":
                        shared_beats.append(seg)
                    stretch_rows.append({"group": gi, "a": a, "b": b, "source": src, "start_video_s": round(s0, 3),
                                         "end_video_s": round(e, 3), "duration_s": round(e - s0, 3), "n_beats": n,
                                         **ibi_stats(seg)})
                if src == "raw" and shared_beats:
                    st = [ibi_stats(sb) for sb in shared_beats if len(sb) > 5]
                    if st:
                        row["shared_pct_modal_ibi"] = round(float(np.nanmedian([d["pct_modal_ibi"] for d in st])), 1)
                        row["shared_ibi_sd_ms"] = round(float(np.nanmedian([d["ibi_sd_ms"] for d in st])), 1)
                msg.append(f"{src}: {row[f'{src}_pct_a_matched']}%/{row[f'{src}_pct_b_matched']}% same times, "
                           f"{len(runs)} shared stretch(es) = {row[f'{src}_shared_s']} s")
            pair_rows.append(row)
            if "shared_pct_modal_ibi" in row:
                msg.append(f"shared beats: {row['shared_pct_modal_ibi']}% one interval, SD {row['shared_ibi_sd_ms']} ms")
            print(f"  {a} vs {b}:  " + "  |  ".join(msg))

    os.makedirs(OUT_DIR, exist_ok=True)
    files = pd.DataFrame(infos.values())
    files.to_csv(os.path.join(OUT_DIR, "shared_beats_files.csv"), index=False)
    pd.DataFrame(pair_rows).to_csv(os.path.join(OUT_DIR, "shared_beats_pairs.csv"), index=False)
    pd.DataFrame(stretch_rows, columns=["group", "a", "b", "source", "start_video_s", "end_video_s", "duration_s",
                                        "n_beats", "ibi_mean_ms", "ibi_sd_ms", "rmssd_ms", "pct_modal_ibi",
                                        "n_distinct_ibi"]).to_csv(os.path.join(OUT_DIR, "shared_beats_stretches.csv"), index=False)

    print("\nBeat regularity per participant (whole file; real rPPG beats vary, made-up beats repeat one interval):")
    print(files[["participant_id", "n_beats", "first_beat_video_s", "all_ibi_mean_ms", "all_ibi_sd_ms",
                 "all_pct_modal_ibi", "all_n_distinct_ibi"]].rename(columns=lambda c: c.replace("all_", ""))
          .to_string(index=False))
    print("\nVideos named inside the logs (a heart beat log naming another participant's video = export mix-up):")
    for _, r in files.iterrows():
        print(f"  {r['participant_id']:>7}  heart beat log: {r.get('heart_beat_log_video', '') or '-'}")
        print(f"  {'':>7}  detailed log:   {r.get('detailed_log_video', '') or '-'}")
        print(f"  {'':>7}  Kubios report made from: {r.get('kubios_report_input', '') or '-'}")
    print(f"\n-> {OUT_DIR}\\shared_beats_pairs.csv, shared_beats_stretches.csv, shared_beats_files.csv")
    print("Reading it: shared stretches in 'kubios' but not 'raw' = the Kubios reports were made from the wrong "
          "file (or saved over each other); shared in both = the FaceReader beat data itself is shared.")
    print(f"Chance level: beats sit on ~30 fps frames, so a few % of beats match by chance; "
          f"a run of {MIN_RUN}+ consecutive matching beats does not happen by chance.")


if __name__ == "__main__":
    main()
