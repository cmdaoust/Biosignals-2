"""
check_shared_heart_beat_logs.py
===============================
Are any two participants' FaceReader heart beat logs (nearly) the same? Straight from FaceReader's
exports - no kubios/002, no Kubios needed. Run it after every FaceReader (re)run.

Background (24 Nov 2026): FaceReader had written one participant's heart beats into other participants'
heart beat logs (e.g. D0866 and D9858 identical row for row, although separate analyses of different
videos). See check_shared_facereader_beats.py / check_facereader_vs_ecg_groups.py and the handover note.

What it does
  1. Finds every heart beat log ('* heart beat log.txt' / '.xlsx') in the folder (default
     FACEREADER_RESULTS_DIR; --dir for another, e.g. the new project's export folder). If a participant
     has several, the newest analysis is used (the log's 'Start time' row, else the file date); the
     others are listed. --since 2026-11-30 ignores logs from analyses before that date.
  2. Reads each log's header (Filename = the video analysed, Start time, Frame rate) and beat times
     (Time column = FaceReader video time). Flags a log whose video name belongs to another participant.
  3. Compares EVERY pair of participants: % of each one's beats at the same video time (within 1 ms),
     and the longest run of consecutive matching beats. Beat times sit on 1/30 s steps, so ~4% match by
     chance; a run of 20 matching beats in a row does not happen by chance.

OUTPUT  (FACEREADER_RESULTS_DIR/face_loss_vs_kubios_noise/, or --out)
  heart_beat_logs.csv        one row per participant: file used, video, start time, frame rate, n beats,
                             first/last beat, other logs not used
  heart_beat_log_pairs.csv   every pair: % matched each way, longest matching run (beats and seconds),
                             SHARED yes/no
  Console: the logs used, any video-name mismatch, and every SHARED pair (or "no duplication found").

USAGE
  python analysis/kubios/check_shared_heart_beat_logs.py
  python analysis/kubios/check_shared_heart_beat_logs.py --since 2026-11-30
  python analysis/kubios/check_shared_heart_beat_logs.py --dir "C:/.../new project export"
  python analysis/kubios/check_shared_heart_beat_logs.py --since 2026-11-30 --old-dir "<facereader>/archive 2"
      ... also compares each new log with the OLD logs in that folder: with the participant's own old log,
      and with the closest old log of anyone -> heart_beat_logs_new_vs_old.csv
"""

import argparse
import datetime as dt
import glob
import importlib.util
import itertools
import os
import re

import numpy as np
import pandas as pd

MATCH_TOL_S = 0.001     # same beat if within 1 ms
SHARED_PCT = 20.0       # a pair is SHARED if either one has >= this % of beats at the same times ...
SHARED_RUN = 20         # ... or >= this many consecutive matching beats
HB_NAME = re.compile(r"heart[ _-]?beat[ _-]?log", re.IGNORECASE)

_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("flkn", os.path.join(_here, "check_face_loss_vs_kubios_noise.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


def parse_start(v):
    """FaceReader 'Start time' e.g. '11/2/2026 15:39:50.176' -> datetime (month/day/year), else None."""
    s = str(v).strip()
    for fmt in ("%m/%d/%Y %H:%M:%S.%f", "%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def read_log(path):
    g = M.read_grid(path)
    first = M.as_text(g.iloc[:, 0])
    hdr = first[first == "Time"].index
    if not len(hdr):
        raise ValueError("no 'Time' header row")
    h = hdr[0]
    info = {"file": os.path.basename(path), "path": path}
    for i in range(h):
        k, v = first.iloc[i].lower(), (g.iat[i, 1] if g.shape[1] > 1 else None)
        if re.match(r"^file ?name", k):
            info["video"] = str(v)
        elif k.startswith("start time"):
            info["start_time_raw"] = str(v)
            info["start_time"] = parse_start(v)
        elif k.startswith("frame rate"):
            info["frame_rate"] = M.num(v)
    t = np.array([M.hms_to_s(x) for x in g.iloc[h + 1:, 0]], dtype=float)
    t = np.sort(t[np.isfinite(t)])
    info.update(n_beats=len(t), first_beat_s=round(t[0], 3) if len(t) else np.nan,
                last_beat_s=round(t[-1], 3) if len(t) else np.nan)
    return info, t


def compare(a, b):
    """% of a's beats with a beat of b within MATCH_TOL_S, and the longest run of consecutive matches."""
    if not len(a) or not len(b):
        return 0.0, 0, 0.0
    k = np.searchsorted(b, a)
    d = np.minimum(np.abs(a - b[np.clip(k - 1, 0, len(b) - 1)]), np.abs(a - b[np.clip(k, 0, len(b) - 1)]))
    hit = d <= MATCH_TOL_S
    best, best_s, i = 0, 0.0, 0
    while i < len(a):
        if hit[i]:
            j = i
            while j + 1 < len(a) and hit[j + 1]:
                j += 1
            if j - i + 1 > best:
                best, best_s = j - i + 1, a[j] - a[i]
            i = j + 1
        else:
            i += 1
    return 100 * hit.mean(), best, best_s


def load_logs(folder, since=None, label=""):
    """{pid: (info, beat times)} - newest analysis per participant in folder."""
    if not os.path.isdir(folder):
        print(f"!! folder not found: {folder}")
        return {}
    # search subfolders too; accept 'heart beat log', 'heartbeat log', 'heart_beat_log' ...
    files = [f for f in glob.glob(os.path.join(folder, "**", "*"), recursive=True)
             if os.path.isfile(f) and HB_NAME.search(os.path.basename(f))
             and f.lower().endswith((".txt", ".xlsx", ".xls")) and not os.path.basename(f).startswith("~$")]
    print(f"{len(files)} heart beat log(s) in {folder}{label} (subfolders included)", flush=True)
    if not files:
        everything = sorted(glob.glob(os.path.join(folder, "**", "*"), recursive=True))
        print(f"!! no heart beat logs found. {len(everything)} item(s) in the folder, e.g.:")
        for f in everything[:25]:
            print("     " + os.path.relpath(f, folder))
    by_pid = {}
    for i, f in enumerate(sorted(files), 1):
        print(f"  [{i}/{len(files)}] {os.path.basename(f)}", flush=True)
        try:
            info, t = read_log(f)
        except Exception as e:
            print(f"     unreadable: {e}")
            continue
        info["pid"] = M.pid_of(f)
        info["when"] = info.get("start_time") or dt.datetime.fromtimestamp(os.path.getmtime(f))
        if since and info["when"] < since:
            continue
        by_pid.setdefault(info["pid"], []).append((info, t))
    out = {}
    for pid, lst in by_pid.items():
        lst.sort(key=lambda x: x[0]["when"], reverse=True)
        lst[0][0]["other_logs_not_used"] = "; ".join(x[0]["file"] for x in lst[1:])
        out[pid] = lst[0]
    return out


def compare_with_old(new, old, out_dir):
    """Each new log vs the same participant's old log, and vs the closest old log of anyone."""
    rows = []
    for pid in sorted(new):
        t = new[pid][1]
        r = {"participant_id": pid, "n_beats_new": len(t),
             "new_start_time": new[pid][0].get("start_time_raw", ""), "new_first_beat_s": new[pid][0].get("first_beat_s")}
        if pid in old:
            to = old[pid][1]
            pn, run, _ = compare(t, to)
            po, _, _ = compare(to, t)
            r.update(n_beats_old=len(to), old_start_time=old[pid][0].get("start_time_raw", ""),
                     old_first_beat_s=old[pid][0].get("first_beat_s"),
                     pct_new_in_own_old=round(pn, 1), pct_own_old_in_new=round(po, 1), longest_run_own_old=run)
        best = max(((compare(t, old[q][1])[0], q) for q in old), default=(np.nan, ""))
        r.update(closest_old_log=best[1], pct_new_in_closest_old=round(best[0], 1))
        rows.append(r)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(out_dir, "heart_beat_logs_new_vs_old.csv"), index=False)
    print("\nNEW vs OLD (each new log vs its own old log, and the closest old log of anyone; chance ~4%):")
    cols = [c for c in ["participant_id", "n_beats_new", "n_beats_old", "pct_new_in_own_old", "longest_run_own_old",
                        "closest_old_log", "pct_new_in_closest_old"] if c in df.columns]
    print(df[cols].to_string(index=False))
    if not old:
        print("!! No old logs were read, so there is nothing to compare with - see the listing above.")
    if "pct_new_in_own_old" in df:
        same = df[df["pct_new_in_own_old"] >= SHARED_PCT]
        print(f"\n{len(same)} of {df['pct_new_in_own_old'].notna().sum()} participants: new log shares >= {SHARED_PCT:.0f}% "
              f"of beats with their own old log.")
    other = df[(df["closest_old_log"] != df["participant_id"]) & (df["pct_new_in_closest_old"] >= SHARED_PCT)]
    if len(other):
        print(f"{len(other)} participant(s): new log is closer to ANOTHER participant's old log:")
        print(other[["participant_id", "closest_old_log", "pct_new_in_closest_old"]].to_string(index=False))
    print(f"-> {os.path.join(out_dir, 'heart_beat_logs_new_vs_old.csv')}")


def main():
    ap = argparse.ArgumentParser(description="Compare every pair of FaceReader heart beat logs.")
    ap.add_argument("--dir", default=M.FACEREADER_DIR, help="folder with the heart beat logs (default FACEREADER_RESULTS_DIR)")
    ap.add_argument("--since", help="only logs from analyses on/after this date (YYYY-MM-DD)")
    ap.add_argument("--out", default=M.OUT_DIR, help="where to write the CSVs")
    ap.add_argument("--old-dir", help="folder with OLDER heart beat logs: compare each new log with them")
    args = ap.parse_args()
    since = dt.datetime.strptime(args.since, "%Y-%m-%d") if args.since else None

    logged = load_logs(args.dir, since)
    if not logged:
        print("No logs to compare.")
        return
    use, rows = {}, []
    for pid, (info, t) in sorted(logged.items()):
        vid_pid = M.pid_of(str(info.get("video", "")).replace("\\", "/")) if info.get("video") else ""
        info["video_matches_pid"] = (vid_pid == pid) if vid_pid else None
        use[pid] = t
        rows.append({k: v for k, v in info.items() if k not in ("path", "start_time", "when")})
    files_df = pd.DataFrame(rows)

    pairs = []
    for a, b in itertools.combinations(sorted(use), 2):
        pa, ra, sa = compare(use[a], use[b])
        pb, rb, _ = compare(use[b], use[a])
        shared = max(pa, pb) >= SHARED_PCT or max(ra, rb) >= SHARED_RUN
        pairs.append({"a": a, "b": b, "n_beats_a": len(use[a]), "n_beats_b": len(use[b]),
                      "pct_a_matched": round(pa, 1), "pct_b_matched": round(pb, 1),
                      "longest_run_beats": max(ra, rb), "longest_run_s": round(sa, 1), "SHARED": shared})
    pairs_df = pd.DataFrame(pairs).sort_values(["SHARED", "pct_a_matched"], ascending=False)

    os.makedirs(args.out, exist_ok=True)
    files_df.to_csv(os.path.join(args.out, "heart_beat_logs.csv"), index=False)
    pairs_df.to_csv(os.path.join(args.out, "heart_beat_log_pairs.csv"), index=False)

    print(f"\n{len(use)} participants (newest log each), {len(pairs_df)} pairs compared")
    many = files_df[files_df["other_logs_not_used"] != ""]
    if len(many):
        print(f"{len(many)} participant(s) have older logs too - only the newest was used (see heart_beat_logs.csv)")
    bad = files_df[files_df["video_matches_pid"] == False]  # noqa: E712
    for _, r in bad.iterrows():
        print(f"  !! {r['file']}: names another participant's video: {r['video']}")
    shared = pairs_df[pairs_df["SHARED"]]
    if len(shared):
        print(f"\nSHARED BEATS in {len(shared)} pair(s) (>= {SHARED_PCT:.0f}% at the same times or a run of "
              f">= {SHARED_RUN} beats; chance is ~4%):")
        print(shared.to_string(index=False))
    else:
        print(f"\nNo duplication found: no pair shares >= {SHARED_PCT:.0f}% of beats or a run of >= {SHARED_RUN} beats.")
    top = pairs_df.sort_values("pct_a_matched", ascending=False).head(5)
    print("\nHighest overlaps (for reference; ~4% is chance):")
    print(top[["a", "b", "pct_a_matched", "pct_b_matched", "longest_run_beats"]].to_string(index=False))
    print(f"\n-> {os.path.join(args.out, 'heart_beat_logs.csv')}, heart_beat_log_pairs.csv")
    if args.old_dir:
        print()
        old = load_logs(args.old_dir, label=" (old)")
        compare_with_old({p: logged[p] for p in use}, old, args.out)


if __name__ == "__main__":
    main()
