-- Internal reference schema v1. This is NOT the proprietary nPASS .db schema.
-- One project per database. Enable foreign_keys on EVERY connection.
PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;

CREATE TABLE project (
 singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
 project_id TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL,
 schema_version TEXT NOT NULL DEFAULT 'infraai-chainage-v1'
);
CREATE TABLE source_record (
 source_id TEXT PRIMARY KEY NOT NULL,
 format_profile TEXT NOT NULL, -- product + build + manual version, never extension alone
 source_digest TEXT,
 source_locator TEXT NOT NULL, -- controlled object reference, not a public signed URL
 table_name_raw TEXT,
 row_key_raw TEXT,
 raw_json TEXT NOT NULL CHECK(json_valid(raw_json)),
 rights TEXT NOT NULL DEFAULT 'internal_only'
   CHECK(rights IN ('synthetic','internal_only','export_allowed')),
 parent_source_id TEXT REFERENCES source_record(source_id),
 converter_version TEXT
);
CREATE TABLE pipe (
 pipe_id TEXT PRIMARY KEY NOT NULL,
 external_namespace TEXT NOT NULL,
 pipe_number_raw TEXT NOT NULL, -- retain leading zeros; not the primary key
 upstream_node_raw TEXT,
 downstream_node_raw TEXT,
 source_id TEXT REFERENCES source_record(source_id)
);
CREATE INDEX pipe_lookup ON pipe(external_namespace, pipe_number_raw);
-- Duplicate source numbers can exist and must become identity-resolution tasks.
CREATE TABLE coordinate_frame (
 frame_id TEXT PRIMARY KEY NOT NULL,
 pipe_id TEXT NOT NULL REFERENCES pipe(pipe_id),
 a_node TEXT NOT NULL,
 b_node TEXT NOT NULL,
 a_anchor_definition TEXT NOT NULL, -- pipe mouth / manhole centre etc.
 b_anchor_definition TEXT NOT NULL,
 length_m REAL CHECK(length_m > 0 AND length_m < 1e7),
 length_error_m REAL NOT NULL CHECK(length_error_m >= 0 AND length_error_m < 1e7),
 status TEXT NOT NULL CHECK(status IN ('verified','provisional','conflict','unknown')),
 source_id TEXT REFERENCES source_record(source_id),
 supersedes_frame_id TEXT REFERENCES coordinate_frame(frame_id),
 created_at TEXT NOT NULL,
 CHECK(a_node <> b_node),
 CHECK(status = 'unknown' OR length_m IS NOT NULL),
 UNIQUE(frame_id, pipe_id)
);
CREATE TABLE inspection (
 inspection_id TEXT PRIMARY KEY NOT NULL,
 pipe_id TEXT NOT NULL REFERENCES pipe(pipe_id),
 inspected_at_raw TEXT,
 timestamp_precision TEXT NOT NULL DEFAULT 'unknown',
 report_number_raw TEXT,
 manual_version TEXT NOT NULL,
 source_id TEXT REFERENCES source_record(source_id),
 UNIQUE(inspection_id, pipe_id)
);
CREATE TABLE run (
 run_id TEXT PRIMARY KEY NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 direction_raw TEXT NOT NULL,
 direction TEXT NOT NULL CHECK(direction IN ('A_to_B','B_to_A','unknown')),
 start_node_raw TEXT,
 end_node_raw TEXT,
 completion TEXT NOT NULL CHECK(completion IN ('complete','aborted','in_progress','unknown')),
 stop_reason_raw TEXT,
 source_id TEXT REFERENCES source_record(source_id),
 FOREIGN KEY(inspection_id,pipe_id) REFERENCES inspection(inspection_id,pipe_id),
 UNIQUE(run_id,inspection_id,pipe_id)
);
-- One run may contain counter resets or direction reversals: each leg is monotonic.
CREATE TABLE run_leg (
 leg_id TEXT PRIMARY KEY NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 sequence_no INTEGER NOT NULL CHECK(sequence_no >= 0),
 raw_start_text TEXT NOT NULL,
 raw_end_text TEXT,
 raw_unit TEXT NOT NULL,
 source_id TEXT REFERENCES source_record(source_id),
 FOREIGN KEY(run_id,inspection_id,pipe_id) REFERENCES run(run_id,inspection_id,pipe_id),
 UNIQUE(run_id,sequence_no),
 UNIQUE(leg_id,run_id,inspection_id,pipe_id)
);
CREATE TABLE distance_transform (
 transform_id TEXT PRIMARY KEY NOT NULL,
 leg_id TEXT NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 origin TEXT NOT NULL CHECK(origin IN ('A','B','interior','unknown')),
 origin_offset_m REAL NOT NULL CHECK(abs(origin_offset_m) < 1e7),
 raw_zero_text TEXT NOT NULL,
 raw_unit TEXT NOT NULL CHECK(raw_unit IN ('m','cm','mm')),
 counter_sign INTEGER NOT NULL CHECK(counter_sign IN (-1,1)),
 travel_sign INTEGER NOT NULL CHECK(travel_sign IN (-1,1)),
 scale REAL NOT NULL CHECK(scale > 0 AND scale < 1e6),
 raw_error REAL NOT NULL CHECK(raw_error >= 0 AND raw_error < 1e7),
 origin_error_m REAL NOT NULL CHECK(origin_error_m >= 0 AND origin_error_m < 1e7),
 scale_error REAL NOT NULL CHECK(scale_error >= 0 AND scale_error < 1e6),
 max_progress_m REAL CHECK(max_progress_m >= 0 AND max_progress_m < 1e7),
 anchor_verified INTEGER NOT NULL CHECK(anchor_verified IN (0,1)),
 calibration_verified INTEGER NOT NULL CHECK(calibration_verified IN (0,1)),
 method TEXT NOT NULL,
 algorithm_version TEXT NOT NULL,
 reviewer TEXT,
 reason TEXT NOT NULL,
 supersedes_transform_id TEXT REFERENCES distance_transform(transform_id),
 created_at TEXT NOT NULL,
 FOREIGN KEY(leg_id,run_id,inspection_id,pipe_id) REFERENCES run_leg(leg_id,run_id,inspection_id,pipe_id),
 FOREIGN KEY(frame_id,pipe_id) REFERENCES coordinate_frame(frame_id,pipe_id),
 UNIQUE(transform_id,leg_id,run_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE observation (
 observation_id TEXT PRIMARY KEY NOT NULL,
 leg_id TEXT NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 raw_distance_text TEXT, -- '-0.00' survives numeric parsing
 raw_unit TEXT,
 raw_code TEXT NOT NULL,
 raw_grade TEXT,
 raw_clock TEXT,
 event_kind TEXT NOT NULL CHECK(event_kind IN ('defect','state','context')),
 source_id TEXT REFERENCES source_record(source_id),
 supersedes_observation_id TEXT REFERENCES observation(observation_id),
 created_at TEXT NOT NULL,
 FOREIGN KEY(leg_id,run_id,inspection_id,pipe_id) REFERENCES run_leg(leg_id,run_id,inspection_id,pipe_id),
 UNIQUE(observation_id,leg_id,run_id,inspection_id,pipe_id),
 UNIQUE(observation_id,run_id,inspection_id,pipe_id)
);
CREATE TABLE normalized_observation (
 normalization_id TEXT PRIMARY KEY NOT NULL,
 observation_id TEXT NOT NULL,
 transform_id TEXT NOT NULL,
 leg_id TEXT NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 x_m REAL CHECK(abs(x_m) < 1e7), -- out-of-range provisional values retained with status
 error_bound_m REAL CHECK(error_bound_m >= 0 AND error_bound_m < 1e7),
 normalized_code TEXT,
 code_mapping_version TEXT NOT NULL,
 canonical_clock INTEGER CHECK(canonical_clock BETWEEN 1 AND 12),
 joint_reference TEXT,
 status TEXT NOT NULL CHECK(status IN ('valid','review','blocked')),
 flags_json TEXT NOT NULL CHECK(json_valid(flags_json)),
 FOREIGN KEY(observation_id,leg_id,run_id,inspection_id,pipe_id)
   REFERENCES observation(observation_id,leg_id,run_id,inspection_id,pipe_id),
 FOREIGN KEY(transform_id,leg_id,run_id,inspection_id,pipe_id,frame_id)
   REFERENCES distance_transform(transform_id,leg_id,run_id,inspection_id,pipe_id,frame_id),
 CHECK(status <> 'valid' OR (x_m IS NOT NULL AND error_bound_m IS NOT NULL)),
 UNIQUE(observation_id,transform_id,code_mapping_version),
 UNIQUE(normalization_id,inspection_id,pipe_id,frame_id)
);
CREATE INDEX position_lookup ON normalized_observation(inspection_id,pipe_id,frame_id,x_m);
CREATE TABLE coverage_span (
 span_id TEXT PRIMARY KEY NOT NULL,
 transform_id TEXT NOT NULL REFERENCES distance_transform(transform_id),
 raw_start_text TEXT NOT NULL,
 raw_end_text TEXT NOT NULL,
 view_status TEXT NOT NULL CHECK(view_status IN ('readable','unreadable','unknown')),
 reason_raw TEXT,
 evidence_note TEXT NOT NULL
);
CREATE TABLE media (
 media_id TEXT PRIMARY KEY NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 object_ref TEXT NOT NULL,
 sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
 file_name_raw TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('video','photo')),
 duration_ms INTEGER CHECK(duration_ms > 0),
 segment_offset_ms INTEGER CHECK(segment_offset_ms >= 0), -- NULL if run clock alignment unknown
 pts_origin INTEGER,
 time_base_num INTEGER CHECK(time_base_num > 0),
 time_base_den INTEGER CHECK(time_base_den > 0),
 export_allowed INTEGER NOT NULL DEFAULT 0 CHECK(export_allowed IN (0,1)),
 FOREIGN KEY(run_id,inspection_id,pipe_id) REFERENCES run(run_id,inspection_id,pipe_id),
 CHECK(kind <> 'video' OR duration_ms IS NOT NULL),
 CHECK((time_base_num IS NULL AND time_base_den IS NULL AND pts_origin IS NULL)
    OR (time_base_num IS NOT NULL AND time_base_den IS NOT NULL AND pts_origin IS NOT NULL)),
 UNIQUE(media_id,run_id,inspection_id,pipe_id)
);
CREATE TABLE evidence (
 evidence_id TEXT PRIMARY KEY NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 video_id TEXT,
 photo_id TEXT,
 time_ms INTEGER CHECK(time_ms >= 0),
 pts INTEGER,
 frame_index INTEGER CHECK(frame_index >= 0), -- auxiliary; no VFR time reconstruction
 photo_role TEXT CHECK(photo_role IN ('front','pan_tilt','other')),
 derivation_json TEXT CHECK(derivation_json IS NULL OR json_valid(derivation_json)),
 FOREIGN KEY(run_id,inspection_id,pipe_id) REFERENCES run(run_id,inspection_id,pipe_id),
 FOREIGN KEY(video_id,run_id,inspection_id,pipe_id) REFERENCES media(media_id,run_id,inspection_id,pipe_id),
 FOREIGN KEY(photo_id,run_id,inspection_id,pipe_id) REFERENCES media(media_id,run_id,inspection_id,pipe_id),
 CHECK(video_id IS NOT NULL OR photo_id IS NOT NULL),
 CHECK((video_id IS NULL AND time_ms IS NULL AND pts IS NULL AND frame_index IS NULL)
    OR (video_id IS NOT NULL AND time_ms IS NOT NULL)),
 UNIQUE(evidence_id,run_id,inspection_id,pipe_id)
);
CREATE TRIGGER check_evidence BEFORE INSERT ON evidence BEGIN
 SELECT CASE WHEN NEW.video_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM media WHERE media_id=NEW.video_id AND kind='video'
   AND NEW.time_ms < duration_ms AND (NEW.pts IS NULL OR
    (time_base_num IS NOT NULL AND abs((NEW.pts-pts_origin)*1.0*time_base_num*1000/time_base_den-NEW.time_ms)<=1)))
 THEN RAISE(ABORT,'invalid video timestamp/PTS') END;
 SELECT CASE WHEN NEW.photo_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM media WHERE media_id=NEW.photo_id AND kind='photo')
 THEN RAISE(ABORT,'photo_id must reference a photo') END;
END;
CREATE TABLE observation_evidence (
 observation_id TEXT NOT NULL,
 evidence_id TEXT NOT NULL,
 run_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 PRIMARY KEY(observation_id,evidence_id),
 FOREIGN KEY(observation_id,run_id,inspection_id,pipe_id) REFERENCES observation(observation_id,run_id,inspection_id,pipe_id),
 FOREIGN KEY(evidence_id,run_id,inspection_id,pipe_id) REFERENCES evidence(evidence_id,run_id,inspection_id,pipe_id)
);
CREATE TABLE merge_decision (
 decision_id TEXT PRIMARY KEY NOT NULL,
 left_normalization_id TEXT NOT NULL,
 right_normalization_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 decision TEXT NOT NULL CHECK(decision IN ('candidate','merge','distinct','hold','revoke')),
 algorithm_version TEXT NOT NULL,
 parameters_json TEXT NOT NULL CHECK(json_valid(parameters_json)),
 reviewer TEXT,
 reason TEXT NOT NULL,
 supersedes_decision_id TEXT REFERENCES merge_decision(decision_id),
 created_at TEXT NOT NULL,
 CHECK(left_normalization_id < right_normalization_id),
 CHECK(decision NOT IN ('merge','distinct','revoke') OR length(trim(reviewer)) > 0 AND reviewer IS NOT NULL),
 FOREIGN KEY(left_normalization_id,inspection_id,pipe_id,frame_id) REFERENCES normalized_observation(normalization_id,inspection_id,pipe_id,frame_id),
 FOREIGN KEY(right_normalization_id,inspection_id,pipe_id,frame_id) REFERENCES normalized_observation(normalization_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE merge_set (
 merge_set_id TEXT PRIMARY KEY NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 algorithm_version TEXT NOT NULL,
 parameters_json TEXT NOT NULL CHECK(json_valid(parameters_json)),
 reviewer TEXT NOT NULL CHECK(length(trim(reviewer)) > 0),
 created_at TEXT NOT NULL,
 FOREIGN KEY(inspection_id,pipe_id) REFERENCES inspection(inspection_id,pipe_id),
 FOREIGN KEY(frame_id,pipe_id) REFERENCES coordinate_frame(frame_id,pipe_id),
 UNIQUE(merge_set_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE defect_group (
 group_id TEXT PRIMARY KEY NOT NULL,
 merge_set_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 representative_normalization_id TEXT NOT NULL,
 FOREIGN KEY(merge_set_id,inspection_id,pipe_id,frame_id) REFERENCES merge_set(merge_set_id,inspection_id,pipe_id,frame_id),
 FOREIGN KEY(representative_normalization_id,inspection_id,pipe_id,frame_id) REFERENCES normalized_observation(normalization_id,inspection_id,pipe_id,frame_id),
 UNIQUE(group_id,merge_set_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE defect_member (
 group_id TEXT NOT NULL,
 merge_set_id TEXT NOT NULL,
 normalization_id TEXT NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 PRIMARY KEY(group_id,normalization_id),
 UNIQUE(merge_set_id,normalization_id),
 FOREIGN KEY(group_id,merge_set_id,inspection_id,pipe_id,frame_id) REFERENCES defect_group(group_id,merge_set_id,inspection_id,pipe_id,frame_id),
 FOREIGN KEY(normalization_id,inspection_id,pipe_id,frame_id) REFERENCES normalized_observation(normalization_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE report_snapshot (
 snapshot_id TEXT PRIMARY KEY NOT NULL,
 inspection_id TEXT NOT NULL,
 pipe_id TEXT NOT NULL,
 frame_id TEXT NOT NULL,
 merge_set_id TEXT NOT NULL,
 profile_id TEXT NOT NULL,
 manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)), -- pinned normalization/decision/member IDs
 compatibility TEXT NOT NULL CHECK(compatibility IN ('internal_only','hypothesis','verified_build')),
 approved_by TEXT NOT NULL,
 created_at TEXT NOT NULL,
 FOREIGN KEY(inspection_id,pipe_id) REFERENCES inspection(inspection_id,pipe_id),
 FOREIGN KEY(frame_id,pipe_id) REFERENCES coordinate_frame(frame_id,pipe_id),
 FOREIGN KEY(merge_set_id,inspection_id,pipe_id,frame_id) REFERENCES merge_set(merge_set_id,inspection_id,pipe_id,frame_id)
);
CREATE TABLE field_mapping (
 mapping_id TEXT PRIMARY KEY NOT NULL,
 profile_id TEXT NOT NULL,
 source_field TEXT NOT NULL,
 target_path TEXT NOT NULL,
 transform_rule TEXT NOT NULL,
 evidence_level TEXT NOT NULL CHECK(evidence_level IN ('observed_ui','official_manual','repository_transcription','hypothesis','verified_db')),
 source_reference TEXT NOT NULL,
 compatibility TEXT NOT NULL CHECK(compatibility IN ('unverified','verified_build')),
 version TEXT NOT NULL,
 UNIQUE(profile_id,source_field,version)
);

-- Raw and derived revisions are append-only; database.py is not required for these guards.
CREATE TRIGGER immutable_source_record_update BEFORE UPDATE ON source_record BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_source_record_delete BEFORE DELETE ON source_record BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_coordinate_frame_update BEFORE UPDATE ON coordinate_frame BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_coordinate_frame_delete BEFORE DELETE ON coordinate_frame BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_inspection_update BEFORE UPDATE ON inspection BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_inspection_delete BEFORE DELETE ON inspection BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_run_update BEFORE UPDATE ON run BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_run_delete BEFORE DELETE ON run BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_run_leg_update BEFORE UPDATE ON run_leg BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_run_leg_delete BEFORE DELETE ON run_leg BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_distance_transform_update BEFORE UPDATE ON distance_transform BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_distance_transform_delete BEFORE DELETE ON distance_transform BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_observation_update BEFORE UPDATE ON observation BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_observation_delete BEFORE DELETE ON observation BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_normalized_observation_update BEFORE UPDATE ON normalized_observation BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_normalized_observation_delete BEFORE DELETE ON normalized_observation BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_coverage_span_update BEFORE UPDATE ON coverage_span BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_coverage_span_delete BEFORE DELETE ON coverage_span BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_media_update BEFORE UPDATE ON media BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_media_delete BEFORE DELETE ON media BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_evidence_update BEFORE UPDATE ON evidence BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_evidence_delete BEFORE DELETE ON evidence BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_observation_evidence_update BEFORE UPDATE ON observation_evidence BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_observation_evidence_delete BEFORE DELETE ON observation_evidence BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_merge_decision_update BEFORE UPDATE ON merge_decision BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_merge_decision_delete BEFORE DELETE ON merge_decision BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_report_snapshot_update BEFORE UPDATE ON report_snapshot BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_report_snapshot_delete BEFORE DELETE ON report_snapshot BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_field_mapping_update BEFORE UPDATE ON field_mapping BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_field_mapping_delete BEFORE DELETE ON field_mapping BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_merge_set_update BEFORE UPDATE ON merge_set BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_merge_set_delete BEFORE DELETE ON merge_set BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_defect_group_update BEFORE UPDATE ON defect_group BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_defect_group_delete BEFORE DELETE ON defect_group BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_defect_member_update BEFORE UPDATE ON defect_member BEGIN SELECT RAISE(ABORT,'append-only record'); END;
CREATE TRIGGER immutable_defect_member_delete BEFORE DELETE ON defect_member BEGIN SELECT RAISE(ABORT,'append-only record'); END;
