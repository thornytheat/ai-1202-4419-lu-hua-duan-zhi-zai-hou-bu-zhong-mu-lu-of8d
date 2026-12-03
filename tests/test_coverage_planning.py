from dataclasses import replace
import unittest

from nurseryrepair.fixtures import load_scenario, load_settings
from nurseryrepair.nursery_inbound.contracts import NurseryInboundEntry
from nurseryrepair.site_suitability.contracts import SiteSuitabilityDemand
from nurseryrepair.planting_intent.contracts import PlantingIntentInquiry
from nurseryrepair.planting_intent.service import token_values
from nurseryrepair.stock_maturities.contracts import StockMaturitiesFeature
from nurseryrepair.sapling_lookup.contracts import SaplingLookupMatch
from nurseryrepair.coverage_planning.contracts import CoveragePlanningCandidate, CoveragePlanningDecisionInput
from nurseryrepair.coverage_planning.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(CoveragePlanningCandidate(NurseryInboundEntry.read(row), SaplingLookupMatch(row['identifier'],(),0.17,0.85),
                                          StockMaturitiesFeature(value,'live',0,None))
                                for row, value in zip(rows, (5, 8, 4)))
        first = scenario['query']
        terms = token_values('绿化补种')
        self.view = CoveragePlanningDecisionInput(PlantingIntentInquiry('绿化补种', terms, (), (), (), (), {}), SiteSuitabilityDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'planting_covered')
        self.assertTrue(result.lines)
        supplied = {item.nursery_lot:item.entry.available_plants for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.nursery_lot] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        shared = tuple(replace(item,entry=replace(item.entry,source='唯一苗圃')) for item in self.candidates)
        limited = self.decide(shared)
        self.assertEqual(limited.status,'partial_nursery_supply')
        self.assertEqual(limited.details['source_count'],1)

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.nursery_lot:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
