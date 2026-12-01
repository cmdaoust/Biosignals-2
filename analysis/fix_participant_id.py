"""
fix_participant_id.py - change a participant ID everywhere outside Qualtrics
(and, with --questionnaire, in the Qualtrics data too).

By default the Qualtrics questionnaire ID is treated as correct. This script renames every
file and folder whose name contains the wrong ID, and corrects the ID inside
text files (.csv .txt .log .json .tsv .md) and PsychoPy .psydat files whose
name contains it. Case is kept:
"s9689" becomes "s9686" and "S9689" becomes "S9686".

DRY RUN BY DEFAULT: it only prints what it would do. Add --apply to do it.

    python fix_participant_id.py --old S9689 --new S9686            # preview
    python fix_participant_id.py --old S9689 --new S9686 --apply    # do it

Searched by default (paths from config.py at the repo root, skipped if missing):
    SERVER_ROOT (Box 3_Data, all subfolders) except raw_questionnaire and
    clean_combined_data, plus WEBCAM_PNG_EXTERNAL_DIR and VIDEO_EXTERNAL_DIR on the
    external drive (D:).
Use --roots to search other folders instead (e.g. the lab PC's Experiment\\data).

Files whose contents list participants (their NAME has no ID) are always checked and
fixed too - see SUMMARY_FILES below: participant_status.csv, the follow-up schedule
and email logs, video_to_box_manifest.csv, Kubios sample/batch files, the event
cross-check, ecg_video_offsets.csv, and the interim report's private ID key (so the
participant keeps their P-code).

QUESTIONNAIRE (--questionnaire): use this when the Qualtrics responses carry the wrong
ID too (e.g. the participant typed it wrongly in the survey). For each survey
(Demographics, Follow-up) it finds the responses whose ID is the old ID, as
combine_qualtrics_exports.R would output it, and adds one row per response to
raw_questionnaire/<Survey>_id_corrections.csv (wrong_id, correct_id, ResponseId, note).
If an existing correction row is what gives a response the old ID, that row's correct_id
is changed to the new ID instead. The raw Qualtrics exports are never edited.
Then run combine_qualtrics_exports.R to rebuild raw_questionnaire/combined.
It stops if a survey already has a response under the new ID (unless --merge).

    python fix_participant_id.py --old S9689 --new S9686 --questionnaire            # preview
    python fix_participant_id.py --old S9689 --new S9686 --questionnaire --apply

Without --questionnaire, the script still tells you if Qualtrics has responses under
the old ID, so you know to add it.

Not changed:
  * raw_questionnaire  - Qualtrics is the correct source (unless --questionnaire;
    even then only the <Survey>_id_corrections.csv files are edited).
  * clean_combined_data - regenerate it: re-knit 01_data_cleaning.Rmd and
    04_questionnaire_analysis.Rmd afterwards.
  * Other files whose NAME does not contain the ID and aren't in SUMMARY_FILES.
    Add --scan-contents to also fix the ID inside every text file under 50 MB.
    On Box Drive this downloads those files, so it is slow.
  * id_changes_log.csv itself (the record of past changes).
  * The inside of other binary files (.acq .zip .avi .mkv .xlsx .odx .mat ...).
    They are renamed only; the script lists them so you know their contents
    still mention the old ID (e.g. the folder name inside <id>_frames.zip).

On --apply, every change is appended to id_changes_log.csv in SERVER_ROOT
(or the first searched folder if SERVER_ROOT isn't there).
The script stops before changing anything if files for the new ID already exist.
When one session's files were saved under two IDs (e.g. PsychoPy under the wrong ID,
BIOPAC under the right one), use --merge: files for the new ID may then exist, but it
still stops before changing anything if any single rename would overwrite a file.

    python fix_participant_id.py --old A5687 --new A6587 --merge            # preview
    python fix_participant_id.py --old A5687 --new A6587 --merge --apply
"""
import argparse
import csv
import datetime as dt
import pickletools
import os
import re
import sys
import tempfile

TEXT_EXT = {".csv", ".txt", ".log", ".json", ".tsv", ".md"}
# Pickle files (PsychoPy .psydat): the ID is swapped byte for byte. Only safe when the old
# and new IDs have the same length (pickle stores string lengths), and the file is checked
# to still be a valid pickle before it replaces the original.
PICKLE_EXT = {".psydat"}
SCAN_MAX_BYTES = 50 * 1024**2
SKIP_DIRS = {"raw_questionnaire", "clean_combined_data"}

# Text files that list participants without the ID in their name: always checked (by file
# name, case-insensitive, anywhere under the searched folders except SKIP_DIRS).
SUMMARY_FILES = [
    "participant_status.csv",                    # pilot/test/excluded list (3_Data)
    "followup_schedule.csv",                     # follow-up dates + emails (3_Data)
    "followup_email_log.csv", "followup_email_log_TEST.csv",
    "video_to_box_manifest.csv",                 # sizes of files uploaded to Box
    "Kubios_Samples.csv",                        # ECG / FaceReader / webcam Kubios windows
    "KubiosHRVresults*.csv",                     # Kubios batch summaries
    "all_participants_event_crosscheck.csv",     # video/001 step 3
    "ecg_video_offsets.csv",
]
# Must follow the rename: the interim report's private ID key
# (real ID -> P-code). Without this the participant would get a new P-code.
ALWAYS_FILES = [os.path.join("private", "interim_report_id_key.csv"),
                os.path.join("private", "combined_data_id_key.csv"),       # 08_combine_timeseries.R key
                os.path.join("clean_combined_data", "interim_report_private", "interim_report_id_key.csv")]  # old location
NEVER_EDIT = {"id_changes_log.csv"}

# ── Questionnaire (--questionnaire) - must match combine_qualtrics_exports.R ──
SURVEYS = ["Demographics", "Follow-up"]
ID_IMPORT_ID = "QID7_1"   # ImportId of the ID question (baseline survey)
ID_COL_NAMES = ["participant_id", "participant id", "participant", "pid", "participantid", "id"]
CORR_COLS = ["wrong_id", "correct_id", "ResponseId", "note"]


def id_pattern(pid):
    # whole ID only: not preceded by a letter/digit, not followed by a digit
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(pid) + r"(?![0-9])", re.IGNORECASE)


def make_replacer(new):
    def repl(m):
        s = m.group(0)
        if s.isupper():
            return new.upper()
        if s.islower():
            return new.lower()
        return new
    return repl


def load_config():
    """config.py from the repo root (searching upward from this script)."""
    import importlib.util
    folder = os.path.dirname(os.path.abspath(__file__))
    while not os.path.isfile(os.path.join(folder, "config.py")):
        parent = os.path.dirname(folder)
        if parent == folder:
            sys.exit("No config.py found above " + os.path.dirname(os.path.abspath(__file__)))
        folder = parent
    spec = importlib.util.spec_from_file_location("bs2_config", os.path.join(folder, "config.py"))
    cfg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cfg)
    return cfg


def default_roots():
    cfg = load_config()
    get = lambda *names: next((str(getattr(cfg, n)) for n in names if getattr(cfg, n, "")), "")
    roots = [get("SERVER_ROOT"),
             get("WEBCAM_PNG_EXTERNAL_DIR", "WEBCAM_DIR"),   # old name: WEBCAM_DIR
             get("VIDEO_EXTERNAL_DIR", "VIDEO_DIR")]         # old name: VIDEO_DIR
    return [r for r in roots if r], get("SERVER_ROOT")


def mentions(path, pat):
    try:
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
            return any(pat.search(line) for line in f)
    except OSError:
        return False


def is_summary_file(name):
    import fnmatch
    n = name.lower()
    return any(fnmatch.fnmatch(n, pat.lower()) for pat in SUMMARY_FILES)


def walk(roots):
    """Yield (dirpath, dirnames, filenames) bottom-up (contents before their folder), skipping SKIP_DIRS."""
    for root in roots:
        if not os.path.isdir(root):
            print(f"  (skipping, not found: {root})")
            continue
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            rel_parts = os.path.relpath(dirpath, root).split(os.sep)
            if any(p in SKIP_DIRS for p in rel_parts):
                continue
            yield dirpath, [d for d in dirnames if d not in SKIP_DIRS], filenames


def fix_contents(path, pat, repl, apply):
    """Replace the ID inside a text file. Returns the number of replacements."""
    n = 0
    tmp = None
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as src:
        if apply:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".idfix.tmp")
            dst = os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="")
        for line in src:
            new_line, k = pat.subn(repl, line)
            n += k
            if apply:
                dst.write(new_line)
        if apply:
            dst.close()
    if apply:
        if n > 0:
            os.replace(tmp, path)
        else:
            os.remove(tmp)
    return n


def pickle_ok(path):
    """True if the file parses as a pickle (opcodes only; no PsychoPy needed)."""
    try:
        with open(path, "rb") as f:
            for _ in pickletools.genops(f):
                pass
        return True
    except Exception:
        return False


def fix_pickle(path, old, new, apply):
    """Swap the ID inside a pickle (.psydat). Returns the number of replacements."""
    if len(old) != len(new):
        raise ValueError("old and new IDs differ in length; a pickle can't be edited byte for byte")
    pat = re.compile(rb"(?<![A-Za-z0-9])" + re.escape(old.encode()) + rb"(?![0-9])", re.IGNORECASE)

    def repl(m):
        s = m.group(0)
        return new.upper().encode() if s.isupper() else new.lower().encode() if s.islower() else new.encode()

    with open(path, "rb") as f:
        data = f.read()
    if not pickle_ok(path):
        raise ValueError("not a readable pickle; left unchanged")
    new_data, n = pat.subn(repl, data)
    if apply and n:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".idfix.tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(new_data)
        if not pickle_ok(tmp):
            os.remove(tmp)
            raise ValueError("edited copy failed the pickle check; original left unchanged")
        os.replace(tmp, path)
    return n


def questionnaire_dir():
    cfg = load_config()
    d = str(getattr(cfg, "RAW_QUESTIONNAIRE_DIR", "") or "")
    if not d and getattr(cfg, "SERVER_ROOT", ""):
        d = os.path.join(str(cfg.SERVER_ROOT), "raw_questionnaire")
    return d


def norm_id(x):
    """Same as norm() in combine_qualtrics_exports.R: trim, collapse spaces, upper case."""
    return re.sub(r"\s+", " ", (x or "").strip()).upper()


def read_csv_rows(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def find_id_col(h1, h3):
    """ID column as combine_qualtrics_exports.R finds it: ImportId QID7_1, else by name."""
    pos = [i for i, c in enumerate(h3) if f'"ImportId":"{ID_IMPORT_ID}"' in c]
    if len(pos) == 1:
        return pos[0]
    names = [c.strip().lower() for c in h1]
    for n in ID_COL_NAMES:
        if n in names:
            return names.index(n)
    return None


def read_corrections(path):
    """(header, rows as dicts, had_bom). Empty if the file doesn't exist."""
    if not os.path.isfile(path):
        return list(CORR_COLS), [], False
    with open(path, "rb") as f:
        had_bom = f.read(3) == b"\xef\xbb\xbf"
    rows = read_csv_rows(path)
    if not rows:
        return list(CORR_COLS), [], had_bom
    header = [h.strip() for h in rows[0]]
    recs = [dict(zip(header, r + [""] * (len(header) - len(r)))) for r in rows[1:] if any(c.strip() for c in r)]
    return header, recs, had_bom


def plan_questionnaire(qdir, old, new):
    """Work out the corrections needed so no questionnaire response ends up with the old ID.

    Returns a list of per-survey plans, each a dict with:
      survey, corr_file, header, rows, had_bom,
      add   : new correction rows (dicts),
      chain : [(row index, old correct_id)] existing rows whose correct_id becomes `new`,
      clash : ResponseIds that already have the new ID,
      issues: messages for things that can't be fixed automatically.
    """
    plans = []
    o, n_ = norm_id(old), norm_id(new)
    for survey in SURVEYS:
        p = {"survey": survey, "corr_file": os.path.join(qdir, f"{survey}_id_corrections.csv"),
             "add": [], "chain": [], "clash": [], "issues": []}
        pat = re.compile("^" + survey.replace("-", "[-_ ]?") + r"_\d{4}-\d{2}-\d{2}_\d+\.csv$", re.IGNORECASE)
        files = sorted(f for f in os.listdir(qdir) if pat.match(f)) if os.path.isdir(qdir) else []
        # Newest export last, so a ResponseId seen in several exports keeps the newest value (as in the R script)
        responses = {}   # ResponseId -> ID as exported
        for name in files:
            path = os.path.join(qdir, name)
            try:
                rows = read_csv_rows(path)
            except (OSError, csv.Error, UnicodeDecodeError) as e:
                p["issues"].append(f"could not read {name}: {e}")
                continue
            if len(rows) < 3:
                continue
            h1, h3 = rows[0], rows[2]
            col = find_id_col(h1, h3)
            if col is None:
                p["issues"].append(f"{name}: no participant ID column found")
                continue
            rid_col = h1.index("ResponseId") if "ResponseId" in h1 else None
            for k, r in enumerate(rows[3:]):
                raw = r[col].strip() if col < len(r) else ""
                rid = r[rid_col].strip() if rid_col is not None and rid_col < len(r) else ""
                if not rid:
                    if norm_id(raw) == o:
                        p["issues"].append(f"{name} row {k + 4}: response with {old} has no ResponseId - fix by hand")
                    continue
                responses[rid] = raw

        p["header"], p["rows"], p["had_bom"] = read_corrections(p["corr_file"])
        # Apply the existing corrections exactly as combine_qualtrics_exports.R does
        # (each row matched against the ID as exported; a later row overrides an earlier one).
        eff = dict(responses)
        applied_by = {}
        for i, row in enumerate(p["rows"]):
            wrong, right = norm_id(row.get("wrong_id", "")), norm_id(row.get("correct_id", ""))
            rid = (row.get("ResponseId") or "").strip()
            all_rows = rid.upper() == "ALL"
            if all_rows:
                rid = ""
            if not right or (not wrong and not rid):
                continue
            hits = [k for k, raw in responses.items() if (k == rid if rid else norm_id(raw) == wrong)]
            if not hits or (rid and wrong and any(norm_id(responses[k]) != wrong for k in hits)):
                continue
            if len(hits) > 1 and not rid and not all_rows:
                continue
            for k in hits:
                eff[k] = right
                applied_by[k] = i

        chained = set()
        for rid, val in eff.items():
            if norm_id(val) == n_:
                p["clash"].append(rid)
            elif norm_id(val) == o:
                i = applied_by.get(rid)
                if i is None:
                    p["add"].append({"wrong_id": responses[rid], "correct_id": new, "ResponseId": rid,
                                     "note": f"fix_participant_id.py {dt.date.today().isoformat()}"})
                elif i not in chained:
                    chained.add(i)
                    p["chain"].append((i, p["rows"][i].get("correct_id", "")))
        if not files:
            p["issues"].append(f"no automated {survey} exports found in {qdir}")
        plans.append(p)
    return plans


def write_corrections(p, new):
    """Write the planned changes to <Survey>_id_corrections.csv (temp file, then replace)."""
    header = list(p["header"]) + [c for c in CORR_COLS if c not in p["header"]]
    rows = [dict(r) for r in p["rows"]]
    for i, _ in p["chain"]:
        rows[i]["correct_id"] = new
        note = (rows[i].get("note") or "").strip()
        rows[i]["note"] = (note + "; " if note else "") + \
            f"correct_id changed by fix_participant_id.py {dt.date.today().isoformat()}"
    rows += p["add"]
    folder = os.path.dirname(p["corr_file"])
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".idfix.tmp")
    with os.fdopen(fd, "w", encoding="utf-8-sig" if p["had_bom"] else "utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r.get(h, "") for h in header])
    os.replace(tmp, p["corr_file"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old", required=True, help="wrong ID, e.g. S9689")
    ap.add_argument("--new", required=True, help="correct ID from Qualtrics, e.g. S9686")
    ap.add_argument("--apply", action="store_true", help="make the changes (default: preview only)")
    ap.add_argument("--roots", nargs="+", help="folders to search instead of the config.py defaults")
    ap.add_argument("--merge", action="store_true",
                    help="allow files for the new ID to exist already (one session split across two IDs); "
                         "still stops if any rename would overwrite a file")
    ap.add_argument("--scan-contents", action="store_true",
                    help="also fix the ID inside text files (and PsychoPy .psydat files) whose name does not contain it")
    ap.add_argument("--questionnaire", action="store_true",
                    help="also correct the Qualtrics data: add rows to raw_questionnaire/<Survey>_id_corrections.csv "
                         "for responses with the old ID (raw exports are not edited)")
    args = ap.parse_args()

    old, new = args.old.strip(), args.new.strip()
    if not re.fullmatch(r"[A-Za-z0-9]+", old) or not re.fullmatch(r"[A-Za-z0-9]+", new):
        sys.exit("IDs must be letters and digits only.")
    if old.lower() == new.lower():
        sys.exit("Old and new ID are the same.")

    roots, server_root = default_roots()
    if args.roots:
        roots = args.roots
    pat_old, pat_new = id_pattern(old), id_pattern(new)
    repl = make_replacer(new)
    mode = "APPLYING" if args.apply else "DRY RUN (nothing will change; add --apply)"
    print(f"{mode}: {old} -> {new}\nSearching:\n  " + "\n  ".join(roots))

    # ── Safety: stop if the new ID already has files ──
    clashes = []
    for dirpath, dirnames, filenames in walk(roots):
        clashes += [os.path.join(dirpath, n) for n in filenames + dirnames if pat_new.search(n)]
    if clashes and not args.merge:
        print(f"\nSTOPPED: files for {new} already exist, so renaming could mix two people's data:")
        for c in clashes:
            print("  " + c)
        print(f"\nIf these are the SAME session split across two IDs, run again with --merge.")
        sys.exit(1)
    if clashes:
        print(f"\n--merge: {len(clashes)} file(s)/folder(s) for {new} already exist and are kept as they are:")
        for c in clashes:
            print("  " + c)

    # Every rename is checked BEFORE anything changes: stop if any target already exists.
    targets = []
    for dirpath, dirnames, filenames in walk(roots):
        for name in filenames + dirnames:
            if pat_old.search(name) and not name.endswith(".idfix.tmp"):
                tgt = os.path.join(dirpath, pat_old.sub(repl, name))
                if os.path.exists(tgt):
                    targets.append((os.path.join(dirpath, name), tgt))
    if targets:
        print("\nSTOPPED before changing anything: these renames would overwrite an existing file/folder:")
        for a, b in targets:
            print(f"  {a}\n      -> {b}")
        print("Decide by hand which copy is right (and move the other out of the way), then run again.")
        sys.exit(1)

    # ── Questionnaire: read-only check now, so a clash stops before anything changes ──
    qdir = questionnaire_dir()
    qplans = []
    if os.path.isdir(qdir):
        try:
            qplans = plan_questionnaire(qdir, old, new)
        except OSError as e:
            print(f"\n  ! could not check the questionnaire data in {qdir}: {e}")
    elif args.questionnaire:
        sys.exit(f"--questionnaire: raw_questionnaire folder not found: {qdir}")
    if args.questionnaire:
        q_clash = [(p["survey"], r) for p in qplans for r in p["clash"] if p["add"] or p["chain"]]
        if q_clash and not args.merge:
            print(f"\nSTOPPED: the questionnaire already has response(s) under {new}, so correcting "
                  f"{old} would give {new} two responses:")
            for sv, r in q_clash:
                print(f"  {sv}: {r}")
            print("If they are the same person (e.g. submitted twice), run again with --merge, "
                  "then check which response the analysis should keep.")
            sys.exit(1)

    changes = []      # (action, old_path, new_path, detail)
    binary_renamed = []
    both_ids = []      # summary files that already mention the new ID: left for you to fix

    for dirpath, dirnames, filenames in walk(roots):
        for name in filenames:
            path = os.path.join(dirpath, name)
            if name.endswith(".idfix.tmp"):
                continue
            ext = os.path.splitext(name)[1].lower()
            name_hit = bool(pat_old.search(name))
            is_text = ext in TEXT_EXT and name.lower() not in NEVER_EDIT

            content_only = is_text and not name_hit and (
                is_summary_file(name) or (args.scan_contents and os.path.getsize(path) <= SCAN_MAX_BYTES))
            if content_only and mentions(path, pat_new) and mentions(path, pat_old):
                print(f"  ! {path} lists BOTH {old} and {new}: not edited (it would list them twice) - fix by hand")
                both_ids.append(path)
            elif is_text and (name_hit or content_only):
                try:
                    n = fix_contents(path, pat_old, repl, args.apply)
                except OSError as e:
                    print(f"  ! could not read {path}: {e}")
                    n = 0
                if n:
                    changes.append(("edit contents", path, path, f"{n} replacement(s)"))
                    print(f"  edit  {path}  ({n} replacement(s))")

            is_pickle = ext in PICKLE_EXT
            if is_pickle and (name_hit or args.scan_contents):
                try:
                    n = fix_pickle(path, old, new, args.apply)
                    if n:
                        changes.append(("edit contents", path, path, f"{n} replacement(s) (pickle)"))
                        print(f"  edit  {path}  ({n} replacement(s), pickle checked)")
                except (OSError, ValueError) as e:
                    print(f"  ! {path}: {e}")
                    is_pickle = False   # list it under "renamed only"

            if name_hit:
                new_path = os.path.join(dirpath, pat_old.sub(repl, name))
                if os.path.exists(new_path):
                    sys.exit(f"STOPPED: target already exists: {new_path}")
                print(f"  rename {path}\n      -> {os.path.basename(new_path)}")
                if args.apply:
                    os.rename(path, new_path)
                changes.append(("rename file", path, new_path, ""))
                if not is_text and not is_pickle:
                    binary_renamed.append(new_path)

        for name in dirnames:
            if pat_old.search(name):
                path = os.path.join(dirpath, name)
                new_path = os.path.join(dirpath, pat_old.sub(repl, name))
                if os.path.exists(new_path):
                    sys.exit(f"STOPPED: target already exists: {new_path}")
                print(f"  rename folder {path}\n      -> {os.path.basename(new_path)}")
                if args.apply:
                    os.rename(path, new_path)
                changes.append(("rename folder", path, new_path, ""))

    # Files inside SKIP_DIRS that must follow the rename (e.g. the interim report ID key)
    for root in roots:
        for rel in ALWAYS_FILES:
            path = os.path.join(root, rel)
            if os.path.isfile(path) and mentions(path, pat_new) and mentions(path, pat_old):
                print(f"  ! {path} lists BOTH {old} and {new}: not edited (it would list them twice) - fix by hand")
                both_ids.append(path)
            elif os.path.isfile(path):
                try:
                    n = fix_contents(path, pat_old, repl, args.apply)
                except OSError as e:
                    print(f"  ! could not read {path}: {e}")
                    n = 0
                if n:
                    changes.append(("edit contents", path, path, f"{n} replacement(s)"))
                    print(f"  edit  {path}  ({n} replacement(s))")

    # ── Questionnaire corrections ──
    q_todo = [p for p in qplans if p["add"] or p["chain"]]
    if args.questionnaire:
        print(f"\nQuestionnaire ({qdir}):")
        for p in qplans:
            for msg in p["issues"]:
                print(f"  ! {p['survey']}: {msg}")
            if not (p["add"] or p["chain"]):
                print(f"  {p['survey']}: no responses under {old} - nothing to correct")
                continue
            for r in p["add"]:
                print(f"  add row   {os.path.basename(p['corr_file'])}: "
                      f"{r['wrong_id']} -> {new}  ({r['ResponseId']})")
            for i, was in p["chain"]:
                row = p["rows"][i]
                print(f"  edit row  {os.path.basename(p['corr_file'])} line {i + 2}: correct_id {was} -> {new}  "
                      f"(wrong_id {row.get('wrong_id', '')}, {row.get('ResponseId', '') or 'no ResponseId'})")
            if p["clash"]:
                print(f"  --merge: {p['survey']} already has {new} on {', '.join(p['clash'])} (kept)")
            if args.apply:
                try:
                    write_corrections(p, new)
                except OSError as e:
                    print(f"  ! could not write {p['corr_file']} (open in Excel?): {e}")
                    continue
            for r in p["add"]:
                changes.append(("questionnaire correction", p["corr_file"], p["corr_file"],
                                f"{p['survey']} {r['ResponseId']}: added {r['wrong_id']} -> {new}"))
            for i, was in p["chain"]:
                changes.append(("questionnaire correction", p["corr_file"], p["corr_file"],
                                f"{p['survey']} line {i + 2}: correct_id {was} -> {new}"))
    elif q_todo:
        print(f"\nNOTE: the questionnaire also has responses under {old} (" +
              ", ".join(f"{p['survey']}: {len(p['add']) + len(p['chain'])}" for p in q_todo) +
              "). Qualtrics is left as it is; add --questionnaire to correct it too.")

    print(f"\n{len(changes)} change(s) {'made' if args.apply else 'would be made'}.")
    if both_ids:
        print(f"\nNOT EDITED - these list both IDs; decide by hand which rows are right:")
        for p_ in both_ids:
            print("  " + p_)
    if binary_renamed:
        print("\nRenamed only - their contents may still mention the old ID:")
        for p in binary_renamed:
            print("  " + p)
    if args.questionnaire and q_todo:
        print("\nFirst: run combine_qualtrics_exports.R to rebuild raw_questionnaire/combined with the corrections.")
    print("\nNext: re-knit 01_data_cleaning.Rmd and 04_questionnaire_analysis.Rmd, then re-run "
          "generate_qc_report.R (or run_interim_pipeline.R). Also rename the files on the lab PC / "
          "anywhere not searched here (--roots), and in Box over SFTP if they're not synced by Box Drive.")

    if args.apply and changes:
        # SERVER_ROOT if it exists, else the first searched folder that exists, else here
        log_dir = next((d for d in [server_root] + list(roots) if os.path.isdir(d)), os.getcwd())
        log_path = os.path.join(log_dir, "id_changes_log.csv")
        new_log = not os.path.exists(log_path)
        with open(log_path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_log:
                w.writerow(["timestamp", "old_id", "new_id", "action", "old_path", "new_path", "detail"])
            now = dt.datetime.now().isoformat(timespec="seconds")
            for a, op, np_, d in changes:
                w.writerow([now, old, new, a, op, np_, d])
        print(f"Logged to {log_path}")


if __name__ == "__main__":
    main()
