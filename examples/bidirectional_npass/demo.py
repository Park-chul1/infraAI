"""Entirely invented fixture. No customer media or report values are included."""
from dataclasses import asdict
import argparse
import json
from pathlib import Path
from chainage import Transform, Observation, Span, normalize, compare, coverage, merge_approved
from database import connect, initialize, insert

NOW = '2026-12-02T00:00:00+09:00'


def transforms():
    common = dict(frame_id='FRAME-100-v1', length_m=100., length_status='verified',
                  anchor_verified=True, calibration_verified=True, raw_error=.10)
    return (Transform('TF', 'F', origin='A', travel_sign=1, max_progress_m=65., **common),
            Transform('TR', 'R', origin='B', travel_sign=-1, max_progress_m=55., **common))


def observations():
    f, r = transforms()
    common = dict(pipe_id='PIPE-SYN-001', inspection_id='INS-SYN-001')
    return [
        Observation('F20', run_id='F', position=normalize('20.00', f), code='SYN_CRACK', **common),
        Observation('F60', run_id='F', position=normalize('60.00', f), code='SYN_JOINT',
                    canonical_clock=9, joint_id='LANDMARK-12', **common),
        Observation('R40', run_id='R', position=normalize('40.10', r), code='SYN_JOINT',
                    canonical_clock=9, joint_id='LANDMARK-12', **common),
        Observation('R15', run_id='R', position=normalize('15.00', r), code='SYN_LEAK', **common),
        Observation('F_STATE', run_id='F', position=normalize('60.00', f), code='SYN_JOINT_PRESENT',
                    kind='state', **common),
    ]


def build_database(path=':memory:'):
    db = connect(path)
    initialize(db)
    insert(db, 'project', singleton=1, project_id='PROJECT-SYN', name='Synthetic only')
    insert(db, 'source_record', source_id='SRC-SYN', format_profile='synthetic-v1',
           source_locator='synthetic:fixture', raw_json='{}', rights='synthetic')
    insert(db, 'pipe', pipe_id='PIPE-SYN-001', external_namespace='SYN', pipe_number_raw='0001',
           upstream_node_raw='A-SYN', downstream_node_raw='B-SYN', source_id='SRC-SYN')
    insert(db, 'coordinate_frame', frame_id='FRAME-100-v1', pipe_id='PIPE-SYN-001',
           a_node='A-SYN', b_node='B-SYN', a_anchor_definition='pipe mouth', b_anchor_definition='pipe mouth',
           length_m=100, length_error_m=0, status='verified', source_id='SRC-SYN', created_at=NOW)
    insert(db, 'inspection', inspection_id='INS-SYN-001', pipe_id='PIPE-SYN-001',
           inspected_at_raw='2026-12-02', timestamp_precision='date', report_number_raw='R-SYN-01',
           manual_version='synthetic-not-official')
    for t in transforms():
        scope = dict(run_id=t.run_id, inspection_id='INS-SYN-001', pipe_id='PIPE-SYN-001')
        insert(db, 'run', **scope, direction_raw='정주행' if t.run_id == 'F' else '역주행',
               direction='A_to_B' if t.run_id == 'F' else 'B_to_A', completion='aborted',
               stop_reason_raw='synthetic obstacle')
        insert(db, 'run_leg', leg_id='LEG-'+t.run_id, **scope, sequence_no=0,
               raw_start_text='0.00', raw_end_text=str(t.max_progress_m), raw_unit='m')
        insert(db, 'distance_transform', transform_id=t.transform_id, leg_id='LEG-'+t.run_id,
               **scope, frame_id=t.frame_id, origin=t.origin, origin_offset_m=0,
               raw_zero_text=t.raw_zero, raw_unit=t.unit, counter_sign=t.counter_sign,
               travel_sign=t.travel_sign, scale=t.scale, raw_error=t.raw_error,
               origin_error_m=t.origin_error_m, scale_error=t.scale_error,
               max_progress_m=t.max_progress_m, anchor_verified=1, calibration_verified=1,
               method='synthetic explicit endpoints', algorithm_version='affine-v1',
               reviewer='synthetic-reviewer', reason='fixture', created_at=NOW)
        insert(db, 'coverage_span', span_id='SPAN-'+t.run_id, transform_id=t.transform_id,
               raw_start_text='0', raw_end_text=str(t.max_progress_m), view_status='readable',
               evidence_note='Synthetic continuous leg assumption')
        insert(db, 'media', media_id='VIDEO-'+t.run_id, **scope, object_ref='synthetic:video-'+t.run_id,
               sha256=('a' if t.run_id=='F' else 'b')*64, file_name_raw=t.run_id+'.mp4',
               kind='video', duration_ms=300000, segment_offset_ms=0,
               pts_origin=0, time_base_num=1, time_base_den=90000)
    for index, o in enumerate(observations()):
        scope = dict(run_id=o.run_id, inspection_id=o.inspection_id, pipe_id=o.pipe_id)
        insert(db, 'observation', observation_id=o.observation_id, leg_id='LEG-'+o.run_id,
               **scope, raw_distance_text=o.position.raw_text, raw_unit='m', raw_code=o.code,
               event_kind=o.kind, source_id='SRC-SYN', created_at=NOW)
        insert(db, 'normalized_observation', normalization_id='N-'+o.observation_id,
               observation_id=o.observation_id, transform_id=o.position.transform_id,
               leg_id='LEG-'+o.run_id, **scope, frame_id=o.position.frame_id,
               x_m=o.position.x_m, error_bound_m=o.position.error_bound_m,
               normalized_code=o.code, code_mapping_version=o.code_version,
               canonical_clock=o.canonical_clock, joint_reference=o.joint_id,
               status=o.position.status, flags_json=json.dumps(o.position.flags))
        photo_id, evidence_id = 'PHOTO-'+o.observation_id, 'EV-'+o.observation_id
        insert(db, 'media', media_id=photo_id, **scope, object_ref='synthetic:'+photo_id,
               sha256=f'{index+1:064x}', file_name_raw=photo_id+'.png', kind='photo', export_allowed=0)
        ms = {'F20':40000, 'F60':120000, 'R40':40000, 'R15':15000, 'F_STATE':120000}[o.observation_id]
        insert(db, 'evidence', evidence_id=evidence_id, **scope,
               video_id='VIDEO-'+o.run_id, photo_id=photo_id, time_ms=ms, pts=ms*90,
               photo_role='front', derivation_json='{"synthetic_placeholder":true}')
        insert(db, 'observation_evidence', observation_id=o.observation_id, evidence_id=evidence_id, **scope)
    insert(db, 'merge_decision', decision_id='MD-1', left_normalization_id='N-F60',
           right_normalization_id='N-R40', inspection_id='INS-SYN-001', pipe_id='PIPE-SYN-001',
           frame_id='FRAME-100-v1', decision='merge', algorithm_version='pair-review-v1',
           parameters_json='{"tolerance_m":0.3,"max_error_m":0.5}',
           reviewer='synthetic-reviewer', reason='Synthetic landmark and visual agreement', created_at=NOW)
    group_scope=dict(merge_set_id='MS-1',inspection_id='INS-SYN-001',pipe_id='PIPE-SYN-001',frame_id='FRAME-100-v1')
    insert(db,'merge_set',**group_scope,algorithm_version='pair-review-v1',parameters_json='{}',
           reviewer='synthetic-reviewer',created_at=NOW)
    groups=merge_approved([o for o in observations() if o.kind=='defect'],[('F60','R40')],
                          reviewer='synthetic-reviewer',reason='Synthetic visual match')
    for index, group in enumerate(groups):
        group_id=f'SYN-G{index+1}'
        insert(db,'defect_group',group_id=group_id,**group_scope,
               representative_normalization_id='N-'+group['representative'])
        for member in group['members']:
            insert(db,'defect_member',group_id=group_id,normalization_id='N-'+member,**group_scope)
    insert(db,'report_snapshot',snapshot_id='REPORT-SYN-1',**group_scope,profile_id='internal-synthetic-v1',
           manifest_json=json.dumps({'groups':groups,'decision_ids':['MD-1'],'synthetic_only':True}),
           compatibility='internal_only',approved_by='synthetic-reviewer',created_at=NOW)
    db.commit()
    return db


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='generated',help='New output directory; existing DB is never overwritten')
    args=parser.parse_args()
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=True)
    obs = observations()
    spans = [Span('F','PIPE-SYN-001','INS-SYN-001','FRAME-100-v1',0,65,0,.1),
             Span('R','PIPE-SYN-001','INS-SYN-001','FRAME-100-v1',45,100,.1,0)]
    result = {
        'synthetic_only': True,
        'observations': [asdict(o) for o in obs],
        'candidate': asdict(compare(obs[1],obs[2])),
        'defect_groups': merge_approved([o for o in obs if o.kind=='defect'], [('F60','R40')],
                                        reviewer='synthetic-reviewer', reason='synthetic visual match'),
        'coverage': coverage(100,spans,pipe_id='PIPE-SYN-001',inspection_id='INS-SYN-001',frame_id='FRAME-100-v1'),
    }
    destination=output/'synthetic_demo.db'
    if destination.exists():
        raise SystemExit('synthetic_demo.db already exists; use a fresh output directory')
    db=build_database(destination)
    result['sqlite_integrity_check']=db.execute('PRAGMA integrity_check').fetchone()[0]
    result['sqlite_foreign_key_errors']=db.execute('PRAGMA foreign_key_check').fetchall()
    db.close()
    (output/'demo_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
