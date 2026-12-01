# config_template.R
# =================
# Copy this file to config.R at the repo root and fill in the paths.
# config.R is gitignored: never commit it.
# Same variables as config_template.py (plus a few R-only ones at the end).

SERVER_ROOT <- ""  # e.g. "C:/Users/you/Box/Project_Biosignals_study_2/3_Data"

# ── Physiology ────────────────────────────────────────────────────────────────
# The BIOPAC recordings live in three stages. Analyses run on the TRIMMED
# recordings (cut to the experimental protocol), because event onsets are
# measured from the start of the file and must match the data being analysed.
PHYSIOLOGY_ROOT        <- file.path(SERVER_ROOT, "raw_physiology")
PHYSIOLOGY_SESSION_DIR <- file.path(PHYSIOLOGY_ROOT, "entire_session_duration")         # as recorded
PHYSIOLOGY_TRIMMED_DIR <- file.path(PHYSIOLOGY_ROOT, "experimental_protocol_duration")  # cut to protocol
PHYSIOLOGY_EXPORTS_DIR <- file.path(PHYSIOLOGY_ROOT, "exports")                         # .mat for Ledalab

# What analyses should use.
RAW_PHYSIOLOGY_DIR        <- PHYSIOLOGY_TRIMMED_DIR
PSYCHOPY_DATA_DIR         <- file.path(SERVER_ROOT, "raw_psychopy")
LOAD_WEBCAM_ONLINE        <- FALSE  # 01_data_cleaning: also load + label the raw _biometrics.csv files (slow; only pilots get labelled at present)
RAW_QUESTIONNAIRE_DIR     <- file.path(SERVER_ROOT, "raw_questionnaire")
PARTICIPANT_STATUS_PATH   <- file.path(SERVER_ROOT, "participant_status.csv")  # pilot/test/excluded list (Box, not git)
COMBINED_DATA_DIR         <- file.path(SERVER_ROOT, "clean_combined_data")
COMBINED_PSYCHO_DIR       <- file.path(COMBINED_DATA_DIR, "temp")  # non-shareable intermediate files (01, 04 write; 02, 07, 08, QC read)
SHAREABLE_DATA_DIR        <- file.path(COMBINED_DATA_DIR, "shareable")  # files to share (08_combine_timeseries.R)
COMBINED_QUEST_DIR        <- file.path(COMBINED_DATA_DIR, "questionnaires")
COMBINED_PSYCHO_QUEST_DIR <- file.path(COMBINED_DATA_DIR, "psychopy_questionnaire")
PROCESSED_PHYSIO_DIR      <- file.path(SERVER_ROOT, "pspm", "preprocessed")
BLOCK_ONSETS_DIR          <- file.path(SERVER_ROOT, "event_onsets", "blocks")
VIDEO_ONSETS_DIR          <- file.path(SERVER_ROOT, "event_onsets", "stimulus_videos")
FACEREADER_ONSETS_DIR     <- file.path(SERVER_ROOT, "event_onsets", "facereader_video")  # events in FaceReader AVI time
FACEREADER_RESULTS_DIR    <- file.path(SERVER_ROOT, "facereader")  # FaceReader exports

# Webcam (<id>_frames/, <id>_frame_timestamps.csv, <id>_facereader.avi)
WEBCAM_PNG_EXTERNAL_DIR   <- ""  # e.g. "D:/Biosignals2_png_data"; external hard drive: <id>_frames/ + <id>_frame_timestamps.csv
# Where the video analyses SAVE and READ the video files (1to1 .mkv, realtime / 1to1-facereader AVIs,
# plus a copy of each <id>_frame_timestamps.csv): the external hard drive. The PNG originals are
# archived on Box; these videos are working copies that can be rebuilt from them.
VIDEO_EXTERNAL_DIR        <- ""  # e.g. "D:/Biosignals2_video"; external hard drive (not Box)
# WebcamBiometrics code (used by 002_run_webcam_biometrics.py)
WEBCAM_BIOMETRICS_REPO    <- ""  # e.g. "C:/Users/you/Documents/WebcamBiometrics"
# Webcam, older sessions recorded straight to AVI (<id>_frame_timestamps.csv, <id>_recording.avi)
VIDEO_BOX_DIR             <- file.path(SERVER_ROOT, "video")   # Box
# Where <id>_frame_timestamps.csv is looked for, in this order (first match wins;
# the copies are identical). Box first, so the external drive isn't needed.
FRAME_TIMESTAMP_DIRS      <- c(VIDEO_BOX_DIR, VIDEO_EXTERNAL_DIR, WEBCAM_PNG_EXTERNAL_DIR)
LEDALAB_RESULTS_DIR       <- file.path(SERVER_ROOT, "ledalab", "cda")   # CDA results (run_ledalab_batch_cda.m)
LEDALAB_DDA_DIR           <- file.path(SERVER_ROOT, "ledalab", "dda")   # DDA results (run_ledalab_batch_dda.m)
# Ledalab input: EDA-only .mat files prepared for Ledalab
LEDALAB_INPUT_DIR         <- file.path(SERVER_ROOT, "ledalab", "input")

# ── R only ────────────────────────────────────────────────────────────────────
# The automated Qualtrics exports only hold NEW responses, so everything reads the stacked copies
# made by combine_qualtrics_exports.R (run_combine_questionnaires.bat, weekdays 07:00):
# combined/Demographics_combined.csv and combined/Follow-up_combined.csv.
QUESTIONNAIRE_DIR         <- file.path(RAW_QUESTIONNAIRE_DIR, "combined")   # used by 04, the QC report and the follow-up emails
# Qualtrics exports in QUESTIONNAIRE_DIR. Baseline = file names matching this pattern, without
# "follow-up" in the name (e.g. Demographics_2026-10-27_060245006.csv; older Biosignals2*.csv too).
# Follow-up exports: any .csv with "follow-up" in the name (e.g. Follow-up_2026-10-27_060212951.csv).
# (In combined/ there is one file per survey, so "newest export" just picks that file.)
QUESTIONNAIRE_BASELINE_PATTERN <- "^(Demographics|Biosignals2).*\\.csv$"
KUBIOS_RESULTS_DIR        <- file.path(SERVER_ROOT, "kubios")      # Kubios HRV reports (QC report, 003_compare_hrv.R)
KUBIOS_DIR                <- KUBIOS_RESULTS_DIR                    # old name, pilot HR-comparison Rmds
FACEREADER_DIR            <- file.path(SERVER_ROOT, "video")       # pilot HR-comparison Rmds
SF_STATS_DIR              <- file.path(SERVER_ROOT, "pspm", "outputs")

# SONA credit email (admin/send_credit_email.R): who grants the credits. Not in git.
CREDIT_RECIPIENT <- ""   # e.g. "someone@sussex.ac.uk"
