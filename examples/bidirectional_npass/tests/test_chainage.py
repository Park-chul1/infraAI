import unittest
from dataclasses import replace
from chainage import (Transform, Observation, Span, normalize, endpoint_scale,
                      coverage, compare, merge_approved, validate_media_locator)
from demo import transforms, observations


class DistanceTests(unittest.TestCase):
    def setUp(self):
        self.f,self.r=transforms()

    def test_forward_and_reverse_same_position(self):
        self.assertEqual(normalize('60.00',self.f).x_m,60)
        self.assertEqual(normalize('40.00',self.r).x_m,60)

    def test_reverse_negative_sign_profile(self):
        self.assertEqual(normalize('-40.00',replace(self.r,counter_sign=-1)).x_m,60)

    def test_negative_zero_preserves_direction_and_text(self):
        p=normalize('-0.00',replace(self.r,counter_sign=-1))
        self.assertEqual((p.raw_text,p.x_m),('-0.00',100))

    def test_counter_offset_and_unit(self):
        p=normalize('4100',replace(self.r,raw_zero='100',unit='cm'))
        self.assertEqual(p.x_m,60)

    def test_interior_reset_new_leg(self):
        p=normalize('5',replace(self.f,origin='interior',origin_offset_m=40))
        self.assertEqual(p.x_m,45)

    def test_unknown_reverse_length_blocks(self):
        p=normalize('5',replace(self.r,length_m=None,length_status='unknown'))
        self.assertIsNone(p.x_m)
        self.assertEqual(p.status,'blocked')

    def test_forward_without_length_is_provisional(self):
        p=normalize('5',replace(self.f,length_m=None,length_status='unknown'))
        self.assertEqual(p.x_m,5)
        self.assertEqual(p.status,'review')

    def test_unknown_anchor_is_not_trusted(self):
        self.assertEqual(normalize('5',replace(self.r,anchor_verified=False)).status,'review')

    def test_counter_reset_not_hidden_by_abs(self):
        p=normalize('2',replace(self.f,raw_zero='10'))
        self.assertIsNone(p.x_m)
        self.assertIn('counter_reset_or_wrong_sign',p.flags)

    def test_out_of_bounds_retained_not_clipped(self):
        p=normalize('101',replace(self.r,max_progress_m=None))
        self.assertEqual(p.x_m,-1)
        self.assertEqual(p.status,'review')

    def test_observation_beyond_partial_run(self):
        p=normalize('70',self.f)
        self.assertIn('past_recorded_extent',p.flags)

    def test_length_conflict_preserves_raw_and_blocks_validity(self):
        p=normalize('40',replace(self.r,length_status='conflict'))
        self.assertEqual(p.raw_text,'40')
        self.assertIn('length_conflict',p.flags)

    def test_new_length_revision_does_not_mutate_old(self):
        newer=replace(self.r,transform_id='TR2',frame_id='FRAME-102-v2',length_m=102)
        self.assertEqual(normalize('40',self.r).x_m,60)
        self.assertEqual(normalize('40',newer).x_m,62)

    def test_partial_run_never_stretched(self):
        self.assertEqual(normalize('55',self.r).x_m,45)
        with self.assertRaises(ValueError):
            endpoint_scale(length_m=100,raw_start='0',raw_end='55',completed=False,
                           endpoints_verified=True,approved=True)

    def test_reviewed_full_run_scale(self):
        k=endpoint_scale(length_m=100,raw_start='0',raw_end='102',completed=True,
                         endpoints_verified=True,approved=True)
        p=normalize('40.8',replace(self.r,scale=k))
        self.assertAlmostEqual(p.x_m,60)

    def test_large_scale_correction_rejected(self):
        with self.assertRaises(ValueError):
            endpoint_scale(length_m=100,raw_start='0',raw_end='120',completed=True,
                           endpoints_verified=True,approved=True)

    def test_full_run_calibration_requires_approval(self):
        with self.assertRaises(ValueError):
            endpoint_scale(length_m=100,raw_start='0',raw_end='102',completed=True,
                           endpoints_verified=True)

    def test_conservative_error_includes_reverse_length(self):
        p=normalize('40',replace(self.r,length_error_m=.2,origin_error_m=.1,
                                 scale_error=.001,raw_error=.1))
        self.assertAlmostEqual(p.error_bound_m,.4401)

    def test_nonfinite_and_missing_values_rejected(self):
        for raw in ('NaN','Infinity','-Infinity','','unknown','1e100'):
            with self.subTest(raw=raw), self.assertRaises(ValueError): normalize(raw,self.f)

    def test_invalid_transform_rejected(self):
        for changes in ({'scale':-1},{'scale':float('nan')},{'raw_error':-1},
                        {'unit':'ft'},{'travel_sign':True},{'length_status':'verified','length_m':None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): replace(self.f,**changes)


class CoverageTests(unittest.TestCase):
    def span(self,run,lo,hi,**kw):
        return Span(run,'P','I','V1',lo,hi,**kw)

    def calc(self,spans,**kw):
        return coverage(100,spans,pipe_id='P',inspection_id='I',frame_id='V1',**kw)

    def test_two_aborted_runs_cover_pipe(self):
        c=self.calc([self.span('F',0,65),self.span('R',45,100)])
        self.assertEqual((c['nominal_filmed_m'],c['nominal_overlap_m']),(100,20))
        self.assertTrue(c['readable_complete'])

    def test_unfilmed_gap(self):
        c=self.calc([self.span('F',0,40),self.span('R',55,100)])
        self.assertEqual(c['nominal_unfilmed_intervals'],[[40,55]])
        self.assertEqual(c['nominal_unfilmed_m'],15)
        self.assertFalse(c['readable_complete'])

    def test_unreadable_is_not_unfilmed(self):
        c=self.calc([self.span('F',0,50),self.span('F',50,55,readable=False),
                     self.span('F',55,65),self.span('R',45,50),
                     self.span('R',50,55,readable=False),self.span('R',55,100)])
        self.assertEqual((c['nominal_filmed_m'],c['nominal_readable_m']),(100,95))
        self.assertFalse(c['readable_complete'])

    def test_other_run_recovers_unreadable_section(self):
        c=self.calc([self.span('F',0,50),self.span('F',50,65,readable=False),self.span('R',45,100)])
        self.assertTrue(c['readable_complete'])

    def test_touching_uncertain_boundaries_do_not_prove_complete(self):
        c=self.calc([self.span('F',0,50,hi_error=.1),self.span('R',50,100,lo_error=.1)])
        self.assertTrue(c['filmed_nominal_complete'])
        self.assertFalse(c['readable_complete'])

    def test_unknown_run_keeps_global_completeness_unknown(self):
        c=self.calc([self.span('F',0,40)],unresolved_runs=['R'])
        self.assertIsNone(c['readable_complete'])
        self.assertTrue(c['filmed_and_readable_are_lower_bounds'])
        self.assertTrue(c['unfilmed_is_upper_bound'])

    def test_known_full_coverage_sufficient_despite_unknown_run(self):
        self.assertTrue(self.calc([self.span('F',0,100)],unresolved_runs=['R'])['readable_complete'])

    def test_cross_inspection_or_frame_rejected(self):
        for span in (Span('R','P','I2','V1',40,100),Span('R','P','I','V2',40,100)):
            with self.assertRaises(ValueError): self.calc([span])

    def test_invalid_coverage_rejected(self):
        for span in (self.span('F',0,101),self.span('F',30,20),self.span('F',0,float('nan'))):
            with self.assertRaises(ValueError): self.calc([span])


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.rows=observations()
        self.a,self.b=self.rows[1:3]

    def test_near_positions_form_candidate_only(self):
        pair=compare(self.a,self.b)
        self.assertEqual(pair.outcome,'strong_candidate')
        self.assertAlmostEqual(pair.separation_m,.1)

    def test_same_distance_different_type_is_distinct(self):
        self.assertEqual(compare(self.a,replace(self.b,code='SYN_CRACK')).outcome,'distinct')

    def test_state_event_excluded(self):
        self.assertEqual(compare(self.a,self.rows[4]).outcome,'distinct')

    def test_different_inspection_not_merged(self):
        self.assertEqual(compare(self.a,replace(self.b,inspection_id='other')).outcome,'distinct')

    def test_mixed_coordinate_versions_review(self):
        b=replace(self.b,position=replace(self.b.position,frame_id='other'))
        self.assertEqual(compare(self.a,b).reason,'coordinate_revision_mismatch')

    def test_mixed_code_versions_review(self):
        self.assertEqual(compare(self.a,replace(self.b,code_version='other')).reason,'code_mapping_required')

    def test_circumference_and_joint_conflicts(self):
        self.assertEqual(compare(self.a,replace(self.b,canonical_clock=3)).outcome,'distinct')
        self.assertEqual(compare(self.a,replace(self.b,joint_id='other')).outcome,'distinct')

    def test_clock_wraparound(self):
        self.assertEqual(compare(replace(self.a,canonical_clock=12),replace(self.b,canonical_clock=1)).outcome,'strong_candidate')

    def test_missing_visual_evidence_needs_review(self):
        self.assertEqual(compare(self.a,replace(self.b,joint_id=None)).outcome,'review')

    def test_large_uncertainty_and_invalid_transform_block_merge(self):
        for p in (replace(self.b.position,error_bound_m=2),replace(self.b.position,status='review')):
            with self.subTest(p=p), self.assertRaises(ValueError):
                merge_approved([self.a,replace(self.b,position=p)],[('F60','R40')],reviewer='r',reason='x')

    def test_far_apart_same_code_distinct(self):
        b=replace(self.b,position=replace(self.b.position,x_m=55))
        self.assertEqual(compare(self.a,b).outcome,'distinct')

    def test_interval_defects_not_point_merged(self):
        self.assertEqual(compare(self.a,replace(self.b,shape='interval')).reason,'interval_defect_requires_extent_review')

    def test_human_merge_preserves_both_originals(self):
        before=list(self.rows)
        groups=merge_approved([self.a,self.b],[('F60','R40')],reviewer='reviewer',reason='visual match')
        self.assertEqual(groups[0]['members'],['F60','R40'])
        self.assertEqual(self.rows,before)

    def test_no_approval_no_merge(self):
        self.assertEqual(len(merge_approved([self.a,self.b],[],reviewer='r',reason='review')),2)

    def test_transitive_chain_not_automatically_merged(self):
        c=replace(self.b,observation_id='C',run_id='C',position=replace(self.b.position,x_m=59.8))
        with self.assertRaisesRegex(ValueError,'non-clique'):
            merge_approved([self.a,self.b,c],[('F60','R40'),('R40','C')],reviewer='r',reason='x')

    def test_full_clique_is_deterministic(self):
        c=replace(self.b,observation_id='C',run_id='C',position=replace(self.b.position,x_m=59.8))
        edges=[('F60','R40'),('R40','C'),('F60','C')]
        x=merge_approved([self.a,self.b,c],edges,reviewer='r',reason='x')
        self.assertEqual(x,merge_approved([c,self.b,self.a],list(reversed(edges)),reviewer='r',reason='x'))

    def test_same_run_repeated_defects_require_tracking(self):
        b=replace(self.b,run_id='F')
        self.assertEqual(compare(self.a,b).reason,'same_run_temporal_tracking_required')


class MediaTests(unittest.TestCase):
    def test_pts_preserves_variable_frame_rate(self):
        validate_media_locator(time_ms=1234,duration_ms=2000,pts=111060,time_base_num=1,time_base_den=90000)

    def test_nonzero_pts_origin(self):
        validate_media_locator(time_ms=1000,duration_ms=2000,pts=180000,pts_origin=90000,time_base_num=1,time_base_den=90000)

    def test_timestamp_and_pts_disagreement(self):
        with self.assertRaises(ValueError):
            validate_media_locator(time_ms=1000,duration_ms=2000,pts=100,time_base_num=1,time_base_den=90000)

    def test_file_end_is_not_a_frame(self):
        with self.assertRaises(ValueError): validate_media_locator(time_ms=2000,duration_ms=2000)

    def test_partial_pts_locator_rejected(self):
        with self.assertRaises(ValueError): validate_media_locator(time_ms=0,duration_ms=2000,time_base_num=1)


if __name__=='__main__': unittest.main()
