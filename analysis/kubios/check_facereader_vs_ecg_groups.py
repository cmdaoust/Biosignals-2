"""
check_facereader_vs_ecg_groups.py
=================================
Does each participant's FaceReader heart rate follow THEIR OWN ECG?

check_shared_facereader_beats.py found groups of participants whose FaceReader heart beat logs share
most of their beats (same times to the ms) although FaceReader analysed different videos. Two readings:
  1. FaceReader's beats barely depend on the video for these people -> their FaceReader HR follows
     nobody's ECG, and is about the same for every member of the group.
  2. The beats belong to one member (e.g. the videos share content) -> that member's FaceReader HR
     follows their own ECG; the others' follows that member's ECG instead of their own.

For every group member it compares FaceReader heart rate with every member's ECG heart rate, over time:
heart rate in BIN_S-second bins from each block's start, from the Kubios RR series (after Kubios
correction) of both sources, same five blocks. It also does this for every OTHER participant with
both reports (FaceReader vs own ECG), as a reference for what a working FaceReader looks like.

The two sources are on different clocks (FaceReader video vs BIOPAC), so they are lined up by block:
time from the start of each Kubios sample (block), from each report's 'Sample limits'. Those limits
are whole seconds, so timing is good to ~1 s - fine for 10-s bins.

INPUT  (paths from config.py)
  ECG Kubios reports         <pid>_*hrv*.csv (not facereader / webcam; with an RR INTERVAL DATA section)
                             in SERVER_ROOT/kubios (+ kubios/ subfolder) or RAW_PHYSIOLOGY_DIR
  FaceReader Kubios reports  <pid>_*facereader*_hrv.csv (same search as check_face_loss_vs_kubios_noise.py)
  Newest report per participant and source.

OUTPUT  (FACEREADER_RESULTS_DIR/face_loss_vs_kubios_noise/)
  fr_vs_ecg_blocks.csv   participant x block: ECG and FaceReader mean HR, difference
  fr_vs_ecg_pairs.csv    one row per (FaceReader of X, ECG of Y): r and mean absolute difference of the
                         binned HR, n bins; same_person = X == Y. Group members x all members,
                         plus X == Y for everyone else (reference)
  The console shows, per group, the block HR table and the r matrix (rows: whose FaceReader,
  columns: whose ECG), and a verdict.

USAGE
  python analysis/kubios/check_facereader_vs_ecg_groups.py
  python analysis/kubios/check_facereader_vs_ecg_groups.py --group 7280 d9466 d0866
"""

import argparse
import glob
import importlib.util
import os

import numpy as np
import pandas as pd

BIN_S = 10            # heart rate bin width (s)
MIN_BEATS_BIN = 3     # a bin needs this many RR intervals to get a value
GOOD_R = 0.5          # FaceReader HR "follows" an ECG if r >= this (reference participants show what is typical)

_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("flkn", os.path.join(_here, "check_face_loss_vs_kubios_noise.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)
_spec2 = importlib.util.spec_from_file_location("shared", os.path.join(_here, "check_shared_facereader_beats.py"))
S = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(S)
GROUPS = S.GROUPS

C = M.C
RAW_PHYSIOLOGY_DIR = str(getattr(C, "RAW_PHYSIOLOGY_DIR", os.path.join(M.SERVER_ROOT, "raw_physiology",
                                                                       "experimental_protocol_duration")))
ECG_DIRS = [M.KUBIOS_DIR, os.path.join(M.KUBIOS_DIR, "kubios"), RAW_PHYSIOLOGY_DIR]
BLOCKS = ["baseline", "neg_induction", "neg_recovery", "pos_induction", "pos_recovery"]


def ecg_reports():
    """{pid: newest ECG Kubios report}"""
    out = {}
    for d in ECG_DIRS:
        if not os.path.isdir(d):
            continue
        for f in glob.glob(os.path.join(d, "*.csv")):
            b = os.path.basename(f).lower()
            if "hrv" not in b or "facereader" in b or "webcam" in b or "heart beat log" in b or "_" not in b:
                continue
            try:
                with open(f, encoding="utf-8-sig", errors="replace") as h:
                    if "RR INTERVAL DATA" not in h.read():
                        continue
            except OSError:
                continue
            p = M.pid_of(f)
            if p not in out or os.path.getmtime(f) > os.path.getmtime(out[p]):
                out[p] = f
    return out


def binned_hr(report_path):
    """DataFrame(block, bin, hr) + block means, from a Kubios report's RR series."""
    rep = M.read_kubios_report(report_path)
    rows, means = [], {}
    for i, d in enumerate(rep["blocks"]):
        if i >= len(BLOCKS):
            break
        if i >= len(rep["limits"]) or not len(d):
            continue
        start = rep["limits"][i][0]
        t = d["time"].to_numpy() - start
        rr = d["rr"].to_numpy()
        ok = (rr > 0.25) & (rr < 2.0)
        t, rr = t[ok], rr[ok]
        if not len(rr):
            continue
        means[BLOCKS[i]] = 60 / rr.mean()
        k = np.floor(t / BIN_S).astype(int)
        for b in np.unique(k):
            sel = k == b
            if sel.sum() >= MIN_BEATS_BIN and b >= 0:
                rows.append({"block": BLOCKS[i], "bin": int(b), "hr": 60 / rr[sel].mean()})
    return pd.DataFrame(rows, columns=["block", "bin", "hr"]), means


def agree(fr, ecg):
    m = fr.merge(ecg, on=["block", "bin"], suffixes=("_fr", "_ecg"))
    if len(m) < 5:
        return np.nan, np.nan, len(m)
    r = np.corrcoef(m["hr_fr"], m["hr_ecg"])[0, 1]
    return round(float(r), 3), round(float((m["hr_fr"] - m["hr_ecg"]).abs().mean()), 2), len(m)


def main():
    ap = argparse.ArgumentParser(description="FaceReader HR vs own and group members' ECG HR.")
    ap.add_argument("--group", nargs="+", action="append", metavar="PID", help="group(s) to check (default: GROUPS)")
    args = ap.parse_args()
    groups = [[p.lower() for p in g] for g in (args.group or GROUPS)]
    in_group = {p for g in groups for p in g}

    ecg = ecg_reports()
    fr = {}
    for f in glob.glob(os.path.join(M.FACEREADER_DIR, "*_hrv.csv")) + \
            glob.glob(os.path.join(M.FACEREADER_DIR, "kubios", "*_hrv.csv")):
        if "facereader" in os.path.basename(f).lower():
            p = M.pid_of(f)
            if p not in fr or os.path.getmtime(f) > os.path.getmtime(fr[p]):
                fr[p] = f
    pids = sorted(set(ecg) & set(fr))
    print(f"{len(ecg)} ECG and {len(fr)} FaceReader Kubios reports; {len(pids)} participants have both")
    for p in sorted(in_group - set(pids)):
        print(f"  {p}: missing {'ECG' if p not in ecg else 'FaceReader'} report - left out")

    hr = {}
    for p in pids:
        for src, path in (("ecg", ecg[p]), ("fr", fr[p])):
            try:
                hr[(p, src)] = binned_hr(path)
            except Exception as e:
                print(f"  {p}: {src} report unreadable ({os.path.basename(path)}): {e}")

    blocks, pairs = [], []
    for p in pids:
        if (p, "ecg") in hr and (p, "fr") in hr:
            for b in BLOCKS:
                e, f = hr[(p, "ecg")][1].get(b), hr[(p, "fr")][1].get(b)
                blocks.append({"participant_id": p, "in_group": p in in_group, "block": b,
                               "ecg_hr": round(e, 1) if e else np.nan, "fr_hr": round(f, 1) if f else np.nan,
                               "fr_minus_ecg": round(f - e, 1) if e and f else np.nan})
            if p not in in_group:
                r, mae, n = agree(hr[(p, "fr")][0], hr[(p, "ecg")][0])
                pairs.append({"group": "", "fr_of": p, "ecg_of": p, "same_person": True, "r": r, "mae_bpm": mae, "n_bins": n})
    blocks = pd.DataFrame(blocks)

    ref = pd.DataFrame([x for x in pairs])
    if len(ref):
        print(f"\nReference - participants NOT in a group, FaceReader vs own ECG (n = {ref['r'].notna().sum()}): "
              f"r median {ref['r'].median():.2f} (range {ref['r'].min():.2f} to {ref['r'].max():.2f}), "
              f"mean abs difference median {ref['mae_bpm'].median():.1f} bpm")

    for gi, g in enumerate(groups, 1):
        g = [p for p in g if (p, "ecg") in hr and (p, "fr") in hr]
        if len(g) < 2:
            continue
        print(f"\n=== Group {gi}: {', '.join(g)}")
        tab = blocks[blocks["participant_id"].isin(g)].pivot(index="block", columns="participant_id",
                                                               values=["ecg_hr", "fr_hr"]).reindex(BLOCKS)
        print("Block mean HR (bpm):")
        print(tab.round(1).to_string())
        mat = pd.DataFrame(index=[f"FR {p}" for p in g], columns=[f"ECG {p}" for p in g], dtype=float)
        for a in g:
            for b in g:
                r, mae, n = agree(hr[(a, "fr")][0], hr[(b, "ecg")][0])
                mat.loc[f"FR {a}", f"ECG {b}"] = r
                pairs.append({"group": gi, "fr_of": a, "ecg_of": b, "same_person": a == b, "r": r,
                              "mae_bpm": mae, "n_bins": n})
        print(f"r of {BIN_S}-s heart rate (rows: whose FaceReader, columns: whose ECG):")
        print(mat.round(2).to_string())

        own = {a: mat.loc[f"FR {a}", f"ECG {a}"] for a in g}
        best = {a: mat.loc[f"FR {a}"].astype(float).idxmax().replace("ECG ", "") for a in g}
        fr_spread = blocks[blocks["participant_id"].isin(g)].groupby("block")["fr_hr"].std().mean()
        ecg_spread = blocks[blocks["participant_id"].isin(g)].groupby("block")["ecg_hr"].std().mean()
        print(f"Spread between members (SD of block HR, mean over blocks): FaceReader {fr_spread:.1f} bpm, "
              f"ECG {ecg_spread:.1f} bpm")
        followers = [a for a in g if own[a] >= GOOD_R]
        others_best = {a: best[a] for a in g if best[a] != a and mat.loc[f"FR {a}", f"ECG {best[a]}"] >= GOOD_R}
        if not followers and not others_best:
            print("Verdict: no member's FaceReader HR follows any member's ECG -> FaceReader isn't measuring "
                  "these people (reading 1).")
        else:
            if followers:
                print(f"Follow their OWN ECG (r >= {GOOD_R}): {', '.join(followers)}")
            for a, b in others_best.items():
                print(f"{a}'s FaceReader HR follows {b}'s ECG better than its own "
                      f"(r {mat.loc[f'FR {a}', f'ECG {b}']:.2f} vs own {own[a]:.2f})")
            print("Verdict: see above - a member that follows its own ECG while others follow that member's "
                  "ECG = the beats are that member's (reading 2).")

    os.makedirs(M.OUT_DIR, exist_ok=True)
    blocks.to_csv(os.path.join(M.OUT_DIR, "fr_vs_ecg_blocks.csv"), index=False)
    pd.DataFrame(pairs).to_csv(os.path.join(M.OUT_DIR, "fr_vs_ecg_pairs.csv"), index=False)
    print(f"\n-> {os.path.join(M.OUT_DIR, 'fr_vs_ecg_blocks.csv')}, fr_vs_ecg_pairs.csv")


if __name__ == "__main__":
    main()
