"""
plot_face_loss_vs_kubios_noise.py
=================================
Timeline plots for check_face_loss_vs_kubios_noise.py, built from the CSVs it has saved so far
(it saves after every participant, so this works while it is still running or after a stopped run).

One page per participant, one panel per block, three rows:
  face lost (dark red) + the recalibration window after it (light red)
  FaceReader's own heart-rate status: no heart rate (grey), low confidence (orange), warning (purple bar)
  Kubios: noise segments = automatic noise detection, red in Kubios (light blue); corrected beats (dark blue)

INPUT   FACEREADER_RESULTS_DIR/face_loss_vs_kubios_noise/by_block.csv + periods.csv
OUTPUT  the same folder: timelines.pdf (everyone), or timelines_<ids>.pdf for named participants

USAGE
  python analysis/kubios/plot_face_loss_vs_kubios_noise.py               # everyone in the CSVs
  python analysis/kubios/plot_face_loss_vs_kubios_noise.py r2433 s9686   # just these
  python analysis/kubios/plot_face_loss_vs_kubios_noise.py --out C:/temp/test.pdf r2433
  Needs pandas + matplotlib.
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd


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


sys.path.insert(0, _find_repo_root())
import config as C  # noqa: E402

SERVER_ROOT = str(C.SERVER_ROOT)
FACEREADER_DIR = str(getattr(C, "FACEREADER_RESULTS_DIR", os.path.join(SERVER_ROOT, "facereader")))
IN_DIR = os.path.join(FACEREADER_DIR, "face_loss_vs_kubios_noise")   # = OUT_DIR of the check script


ROWS = {"face": 2.0, "hr": 1.0, "kubios": 0.0}     # y position of each row
STYLE = {   # period type -> (row, colour)
    "face_lost": ("face", "#c0392b"),
    "hr_unknown": ("hr", "#7f8c8d"), "low_conf": ("hr", "#e67e22"), "hr_warning": ("hr", "#8e44ad"),
    "kubios_corrected": ("kubios", "#1f4e8c"), "kubios_excluded": ("kubios", "#7fb3e6"),
    "kubios_noise": ("kubios", "#2c6fbb"),     # older CSVs
}


def page(pid, blocks, periods, plt):
    fig, axes = plt.subplots(len(blocks), 1, figsize=(11, 1.7 * len(blocks) + 1.2), squeeze=False)
    for ax, (_, r) in zip(axes[:, 0], blocks.iterrows()):
        a, b = r["block_start_s"], r["block_end_s"]
        p = periods[periods["block"] == r["block"]]
        for _, q in p.iterrows():
            if q["type"] not in STYLE:
                continue
            row, colour = STYLE[q["type"]]
            y = ROWS[row]
            s, e = q["start_s"] - a, q["end_s"] - a
            if q["type"] == "face_lost":
                w_end = q["window_end_s"] - a if pd.notna(q.get("window_end_s")) else e
                if w_end > s:
                    ax.broken_barh([(s, w_end - s)], (y, 0.8), color="#f4b6b6")
            if q["type"] == "hr_warning":                      # thinner, on top of unknown / low confidence
                ax.broken_barh([(s, e - s)], (y + 0.55, 0.25), color=colour)
            elif e > s:
                ax.broken_barh([(s, e - s)], (y, 0.8), color=colour)
        ax.set_xlim(0, b - a)
        ax.set_ylim(-0.1, 2.9)
        ax.set_yticks([0.4, 1.4, 2.4])
        ax.set_yticklabels(["Kubios noise", "FaceReader HR", "face lost"])
        g = r.get
        title = f"{r['block']}: face lost {g('face_lost_pct', np.nan):.1f}%, Kubios noise segments {g('noise_pct', np.nan):.1f}%"
        if g("noise_source") == "kubios_mat":
            title += f" ({g('excluded_s'):.0f} s, from Kubios .mat)"
        elif pd.notna(g("excluded_s")):
            title += f" ({g('excluded_s'):.0f} s found as gaps; Effective data length implies {g('excluded_expected_s', np.nan):.0f} s)"
        if g("noise_s", 0) > 0 and pd.notna(g("pct_noise_in_any_fr_flag")):
            title += f", {g('pct_noise_in_any_fr_flag'):.0f}% of noise during a FaceReader flag"
        if isinstance(g("flags"), str) and g("flags"):
            title += f"   [CHECK: {g('flags')}]"
        ax.set_title(title, fontsize=8.5, loc="left")
    axes[-1, 0].set_xlabel("s from block start.  Face: dark red = lost, light red = recalibration.  FaceReader HR: "
                           "grey = no heart rate, orange = low confidence, purple bar = warning.\n"
                           "Kubios: light blue = noise segments (automatic noise detection, red in Kubios), dark blue = corrected beats.", fontsize=8)
    fig.suptitle(pid)
    fig.tight_layout()
    return fig


def main():
    ap = argparse.ArgumentParser(description="Timeline PDF from check_face_loss_vs_kubios_noise.py's CSVs.")
    ap.add_argument("pids", nargs="*", help="participant IDs (default: everyone in the CSVs)")
    ap.add_argument("--out", help="output PDF (default: timelines.pdf / timelines_<ids>.pdf in the results folder)")
    args = ap.parse_args()

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_pdf import PdfPages
    except ImportError:
        sys.exit("matplotlib is not installed: pip install matplotlib")

    paths = {n: os.path.join(IN_DIR, n) for n in ("by_block.csv", "periods.csv")}
    if not os.path.isfile(paths["by_block.csv"]):
        sys.exit(f"No {paths['by_block.csv']} yet - run check_face_loss_vs_kubios_noise.py first.")
    by_block = pd.read_csv(paths["by_block.csv"], dtype={"participant_id": str})
    periods = (pd.read_csv(paths["periods.csv"], dtype={"participant_id": str})
               if os.path.isfile(paths["periods.csv"]) else pd.DataFrame(columns=["participant_id", "block", "type"]))
    by_block["pid_l"] = by_block["participant_id"].str.lower()
    periods["pid_l"] = periods["participant_id"].str.lower()

    have = list(dict.fromkeys(by_block["pid_l"]))
    if args.pids:
        want = [p.lower() for p in args.pids]
        missing = [p for p in want if p not in have]
        if missing:
            print(f"Not in by_block.csv (not run yet, or skipped - see checks.csv): {', '.join(missing)}")
        pids = [p for p in want if p in have]
    else:
        pids = have
    if not pids:
        sys.exit("Nobody to plot.")

    out = args.out or os.path.join(IN_DIR, "timelines.pdf" if not args.pids else
                                   "timelines_" + ("_".join(pids) if len(pids) <= 4 else f"{len(pids)}_participants") + ".pdf")
    try:
        with PdfPages(out) as pdf:
            for pid in pids:
                b = by_block[by_block["pid_l"] == pid].sort_values("block_start_s")
                fig = page(b["participant_id"].iloc[0], b, periods[periods["pid_l"] == pid], plt)
                pdf.savefig(fig)
                plt.close(fig)
    except PermissionError:
        sys.exit(f"Could not write {out} - is it open in a PDF viewer? Close it, or use --out.")
    print(f"{len(pids)} participant(s) -> {out}")


if __name__ == "__main__":
    main()
