from dataclasses import replace
from time import time

from .storage import NurseryLedger, Problem, as_object, fingerprint, key, number, whole
from .planting_intent.service import PlantingIntentRewriter
from .nursery_inbound.service import NurseryInboundCatalog
from .site_suitability.contracts import SiteSuitabilityDemand
from .site_suitability.service import SiteSuitabilityRestrictions
from .sapling_lookup.service import SaplingLookupFinder
from .stock_maturities.service import StockMaturitiesObservations, freshness, selection_counts
from .coverage_planning.service import CoveragePlanningDeskDecision
from .sourcing_list.contracts import SourcingListBinding
from .sourcing_list.service import SourcingListReceipts
from .batch_registry import BatchRegistry



class NurseryDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = NurseryLedger(path)
        self.rewrite = PlantingIntentRewriter()
        self.catalog = NurseryInboundCatalog()
        self.policies = SiteSuitabilityRestrictions(settings)
        self.finder = SaplingLookupFinder(settings)
        self.features = StockMaturitiesObservations(settings)
        self.decider = CoveragePlanningDeskDecision(settings)
        self.receipts = SourcingListReceipts(settings)
        self.batch_registry = BatchRegistry(settings)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append,
                         'batch-registrations': self.batch_registry.register,
                         'batch-mappings': self.batch_registry.apply_mappings,
                         'batch_registrations': self.batch_registry.register,
                         'batch_mappings': self.batch_registry.apply_mappings}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, supply_sheet_form):
        replanting_endpoint = self.commands.get(action)
        if replanting_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as nursery_register_transaction:
            return replanting_endpoint(nursery_register_transaction, as_object(supply_sheet_form, 'administrative document'))

    def editions(self):
        with self.ledger.transaction() as nursery_register_transaction:
            now = self.clock()
            return {seedling_name: {'active': nursery_register_transaction.edition(seedling_name, at=now).marker, 'head': nursery_register_transaction.edition(seedling_name).marker}
                    for seedling_name in self.streams}

    def _live(self, nursery_register_transaction, now):
        live = {seedling_name: nursery_register_transaction.edition(seedling_name, at=now).marker for seedling_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, supply_sheet_form, now):
        nursery_register_data = as_object(supply_sheet_form, 'query')
        tray_size_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'units', 'from_request', 'experiment'}
        unknown = sorted(nursery_register_data.keys() - tray_size_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        grower_result = {seedling_name: key(nursery_register_data[seedling_name], seedling_name) for seedling_name in ('scope', 'district', 'category', 'from_request', 'experiment') if seedling_name in nursery_register_data}
        grower_result['request_id'] = key(nursery_register_data.get('request_id'), 'request_id')
        grower_result['subject'] = key(nursery_register_data.get('subject', grower_result['request_id']), 'subject')
        grower_result['text'] = key(nursery_register_data.get('text'), 'text', 420)
        grower_result['limit'] = whole(nursery_register_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        grower_result['amount'] = whole(nursery_register_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'units' in nursery_register_data:
            grower_result['units'] = number(nursery_register_data['units'], 'units')
        if 'at' in nursery_register_data:
            grower_result['at'] = whole(nursery_register_data['at'], 'at', high=now)
        return grower_result

    def search(self, supply_sheet_form, allocator):
        allocator = key(allocator, 'actor')
        with self.ledger.transaction(writing=True) as nursery_register_transaction:
            now = self.clock()
            planting_request = self._request(supply_sheet_form, now)
            digest = self.receipts.request_key(planting_request)
            planting_request.setdefault('at', now)
            live = self._live(nursery_register_transaction, now)
            existing = self.receipts.cached(nursery_register_transaction, allocator, planting_request['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(nursery_register_transaction, existing, allocator, now, self.catalog, self.policies)
            return self.execute(nursery_register_transaction, allocator, planting_request, now, live, digest)

    def candidates_at(self, nursery_register_transaction, planting_request_demand, as_of, now):
        nursery_register_version, seedling_entries = self.catalog.at(nursery_register_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(nursery_register_transaction, planting_request_demand.actor, seedling_entries, now)
            seedling_entries = tuple(item for item in seedling_entries if item.nursery_lot in permitted)
            if self.settings['citations']:
                season_current = {item.nursery_lot: item for item in self.catalog.at(nursery_register_transaction, now)[1]}
                seedling_entries = tuple(item for item in seedling_entries if season_current.get(item.nursery_lot) == item)
        return nursery_register_version, seedling_entries

    def execute(self, nursery_register_transaction, allocator, planting_request, now, live, digest):
        requested_at = planting_request['at']
        planting_request_demand = SiteSuitabilityDemand.read(planting_request, allocator)
        memory = []
        if planting_request.get('from_request'):
            nursery_register_previous = self.receipts.retrieve(nursery_register_transaction, allocator, planting_request['from_request'], live)
            self.receipts.recheck(nursery_register_transaction, nursery_register_previous, allocator, now, self.catalog, self.policies)
            if (nursery_register_previous['subject'], nursery_register_previous['as_of'] <= requested_at) != (planting_request['subject'], True):
                raise Problem('invalid_conversation','turn cannot reference an unrelated request',409)
            memory.extend(nursery_register_previous['context_terms'])
        rewritten = self.rewrite.prepare(nursery_register_transaction, planting_request, requested_at, memory)
        head, published = self.candidates_at(nursery_register_transaction,planting_request_demand,requested_at,now)
        gates = self.policies.apply(nursery_register_transaction,published,rewritten,planting_request_demand,requested_at)
        revisions = dict(lexicon=rewritten.edition,restrictions=gates.edition,catalog=head)
        recall = self.finder.search(rewritten,gates.accepted,revisions)
        recalled = {hit.nursery_lot for hit in recall.matches}
        usable = [supply_sheet_form for supply_sheet_form in gates.accepted if supply_sheet_form.nursery_lot in recalled]
        available_stock_observed, values = self.features.at(nursery_register_transaction,usable,requested_at)
        revisions['observations'] = available_stock_observed
        supply_sheet_selection = self.decide_live(nursery_register_transaction, planting_request_demand, planting_request, live, revisions, now, rewritten, recall, usable, values)
        revisions_used = SourcingListBinding(revisions,live,recall.context_key)
        return self.receipts.write(nursery_register_transaction,allocator,planting_request,digest,rewritten,recall,gates,supply_sheet_selection,revisions_used)

    def decide_live(self, nursery_register_transaction, planting_request_demand, planting_request, live, revisions, now, words, recall, seedling_entries, values):
        when = planting_request['at']
        coverage_events = self.receipts.history(nursery_register_transaction, planting_request_demand.actor, planting_request['subject'], when)
        trial = self.experiments
        control = trial.assignment(nursery_register_transaction, planting_request, planting_request_demand, when, now) if trial else None
        picked = self.decider.choose(seedling_entries,recall.matches,values,words,planting_request_demand,planting_request,when,coverage_events,control)
        if trial and picked.lines:
            revisions['experiments'] = live['experiments']
            trial.log_display(nursery_register_transaction,control,picked.details['routing'],now)
        picked.details['signal_summary'] = selection_counts(values)
        picked.details['signal_freshness'] = freshness(values,self.settings['feature_ttl'])
        return picked

    def receipt(self, allocator, request_id):
        with self.ledger.transaction() as nursery_register_transaction:
            now = self.clock()
            grower_result = self.receipts.retrieve(nursery_register_transaction, allocator, key(request_id, 'request_id'), self._live(nursery_register_transaction, now))
            return self.receipts.recheck(nursery_register_transaction, grower_result, allocator, now, self.catalog, self.policies)

    def feedback(self, allocator, supply_sheet_form):
        with self.ledger.transaction(writing=True) as nursery_register_transaction:
            now = self.clock()
            return self.receipts.feedback(nursery_register_transaction, allocator, supply_sheet_form, now, self._live(nursery_register_transaction, now),
                                          lambda grower_result: self.receipts.recheck(nursery_register_transaction, grower_result, allocator, now, self.catalog, self.policies))

    def batch_quote(self, supply_sheet_form, allocator):
        """按苗圃实物批次签发补苗报价；批次依据在签发时快照冻结。"""
        return self.batch_registry.quote(self.ledger, supply_sheet_form, allocator, self.clock)

    def batch_receipt(self, allocator, request_id):
        """回读批次报价：始终返回签发时的批次依据，不随后续补正/撤回改写。"""
        return self.batch_registry.read_receipt(self.ledger, allocator, request_id)

    def batch_overview(self, at=None):
        return self.batch_registry.overview(self.ledger, at)

    def register_batch_documents(self, supply_sheet_form):
        return self.manage('batch-registrations', supply_sheet_form)

    def apply_batch_mapping(self, supply_sheet_form):
        return self.manage('batch-mappings', supply_sheet_form)

    # 命名别名：批次报价即“按实物批次的配苗检索”。
    batch_lookup_quote = batch_quote
    batch_source_quote = batch_quote
