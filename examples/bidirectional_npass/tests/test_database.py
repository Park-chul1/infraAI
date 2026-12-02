import sqlite3
import unittest
import hashlib
import tempfile
from pathlib import Path
from demo import build_database
from database import insert
from inspect_sqlite import inspect


class SchemaTests(unittest.TestCase):
    def setUp(self): self.db=build_database()
    def tearDown(self): self.db.close()

    def test_integrity_and_foreign_keys(self):
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_raw_and_normalized_distances_both_retained(self):
        row=self.db.execute('SELECT o.raw_distance_text,n.x_m FROM observation o JOIN normalized_observation n USING(observation_id) WHERE o.observation_id=?',('R40',)).fetchone()
        self.assertEqual(row,('40.10',59.9))

    def test_duplicate_observation_same_distance_allowed(self):
        self.assertEqual(self.db.execute('SELECT count(*) FROM observation WHERE raw_distance_text=?',('60.00',)).fetchone()[0],2)

    def test_raw_observation_cannot_be_overwritten(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE observation SET raw_distance_text='999' WHERE observation_id='R40'")

    def test_transform_cannot_change_history(self):
        with self.assertRaises(sqlite3.IntegrityError): self.db.execute('UPDATE distance_transform SET scale=2')

    def test_original_media_and_decisions_cannot_be_deleted(self):
        for table in ('media','merge_decision','coordinate_frame'):
            with self.subTest(table=table), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(f'DELETE FROM {table}')

    def test_cross_run_photo_link_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'evidence',evidence_id='BAD',run_id='F',inspection_id='INS-SYN-001',
                   pipe_id='PIPE-SYN-001',photo_id='PHOTO-R40')

    def test_cross_run_observation_evidence_link_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'observation_evidence',observation_id='F60',evidence_id='EV-R40',
                   run_id='F',inspection_id='INS-SYN-001',pipe_id='PIPE-SYN-001')

    def test_cross_pipe_inspection_link_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'run',run_id='BAD',inspection_id='INS-SYN-001',pipe_id='OTHER',
                   direction_raw='R',direction='B_to_A',completion='unknown')

    def test_wrong_media_kind_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'evidence',evidence_id='BAD',run_id='F',inspection_id='INS-SYN-001',
                   pipe_id='PIPE-SYN-001',photo_id='VIDEO-F')

    def test_out_of_media_timestamp_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'evidence',evidence_id='BAD',run_id='F',inspection_id='INS-SYN-001',
                   pipe_id='PIPE-SYN-001',video_id='VIDEO-F',time_ms=300000)

    def test_database_pts_disagreement_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'evidence',evidence_id='BAD',run_id='F',inspection_id='INS-SYN-001',
                   pipe_id='PIPE-SYN-001',video_id='VIDEO-F',time_ms=1000,pts=10)

    def test_merge_requires_reviewer(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'merge_decision',decision_id='BAD',left_normalization_id='N-F60',
                   right_normalization_id='N-R40',inspection_id='INS-SYN-001',pipe_id='PIPE-SYN-001',
                   frame_id='FRAME-100-v1',decision='merge',algorithm_version='test',parameters_json='{}',
                   reason='x',created_at='2026-12-02')

    def test_same_timestamp_on_different_videos_allowed(self):
        self.assertEqual(self.db.execute('SELECT count(*) FROM evidence WHERE time_ms=40000').fetchone()[0],2)

    def test_two_run_evidence_survives_merge(self):
        count=self.db.execute("SELECT count(*) FROM observation_evidence WHERE observation_id IN ('F60','R40')").fetchone()[0]
        self.assertEqual(count,2)

    def test_merged_groups_preserve_four_observations(self):
        self.assertEqual(self.db.execute('SELECT count(*) FROM defect_group').fetchone()[0],3)
        self.assertEqual(self.db.execute('SELECT count(*) FROM defect_member').fetchone()[0],4)
        self.assertEqual(self.db.execute('SELECT count(*) FROM observation').fetchone()[0],5)

    def test_member_cannot_count_twice_in_same_merge_set(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'defect_member',group_id='SYN-G3',merge_set_id='MS-1',normalization_id='N-F20',
                   inspection_id='INS-SYN-001',pipe_id='PIPE-SYN-001',frame_id='FRAME-100-v1')

    def test_normalization_cannot_use_other_run_transform(self):
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db,'normalized_observation',normalization_id='BAD',observation_id='F60',transform_id='TR',
                   leg_id='LEG-F',run_id='F',inspection_id='INS-SYN-001',pipe_id='PIPE-SYN-001',frame_id='FRAME-100-v1',
                   x_m=60,error_bound_m=.1,code_mapping_version='test',status='valid',flags_json='[]')

    def test_structure_inspection_is_readonly_and_does_not_claim_npass(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'copy.db'
            destination=sqlite3.connect(path)
            self.db.backup(destination)
            destination.close()
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            result=inspect(path)
            self.assertEqual(before,hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertFalse(result['row_content_exported'])
            self.assertEqual(result['npass_compatibility'],'unverified')
            self.assertNotIn('raw_json',str(result.get('rows',{})))

    def test_non_sqlite_input_not_misclassified(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'pretend.db'
            path.write_bytes(b'not sqlite')
            with self.assertRaises(ValueError): inspect(path)


if __name__=='__main__': unittest.main()
