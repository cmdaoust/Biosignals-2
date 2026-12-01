# config_template_hpc.R
# =====================
# HPC (CISC2 cluster) version of config.R.
# Copy this file to config.R on the HPC and verify paths as needed.
# config.R is gitignored: never commit it.
# Same variables as config_template.py (plus a few R-only ones at the end).

# The GitHub repo is cloned directly into Biosignals2/; data lives in
# Biosignals2/data/ with the same subfolder structure as the Box 3_Data folder
# (raw_physiology/, pspm/, event_onsets/, etc.).
SERVER_ROOT <- "/mnt/research/cisc2/projects/sdl_emotioncontrol/Biosignals2/data"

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
WEBCAM_PNG_EXTERNAL_DIR   <- ""  # not on the HPC; fill in if copied there; external hard drive: <id>_frames/ + <id>_frame_timestamps.csv
# Where the video analyses SAVE and READ the video files (1to1 .mkv, realtime / 1to1-facereader AVIs,
# plus a copy of each <id>_frame_timestamps.csv): the external hard drive. The PNG originals are
# archived on Box; these videos are working copies that can be rebuilt from them.
VIDEO_EXTERNAL_DIR        <- ""  # not on the HPC; fill in if copied there; external hard drive (not Box)
# WebcamBiometrics code (used by 002_run_webcam_biometrics.py)
WEBCAM_BIOMETRICS_REPO    <- ""  # not on the HPC; fill in if cloned there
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
QUESTIONNAIRE_DIR         <- RAW_QUESTIONNAIRE_DIR   # used by 04 and the QC report
# Qualtrics exports in QUESTIONNAIRE_DIR. Baseline = file names matching this pattern, without
# "follow-up" in the name (e.g. Demographics_2026-10-27_060245006.csv; older Biosignals2*.csv too).
# Follow-up exports: any .csv with "follow-up" in the name (e.g. Follow-up_2026-10-27_060212951.csv).
# The newest baseline export is used: by the date-time in the file name, else the file's modified date.
QUESTIONNAIRE_BASELINE_PATTERN <- "^(Demographics|Biosignals2).*\\.csv$"
KUBIOS_RESULTS_DIR        <- file.path(SERVER_ROOT, "kubios")      # Kubios HRV reports (QC report, 003_compare_hrv.R)
KUBIOS_DIR                <- KUBIOS_RESULTS_DIR                    # old name, pilot HR-comparison Rmds
FACEREADER_DIR            <- file.path(SERVER_ROOT, "video")       # pilot HR-comparison Rmds
SF_STATS_DIR              <- file.path(SERVER_ROOT, "pspm", "outputs")
