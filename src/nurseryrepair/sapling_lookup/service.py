from ..storage import fingerprint
from .contracts import SaplingLookupMatch, SaplingLookupRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class SaplingLookupFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, planting_request_terms, seedling_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*planting_request_terms.terms, *planting_request_terms.context_terms)))
        support = [seedling.nursery_lot for seedling in seedling_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not seedling_entries:
            return SaplingLookupRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(seedling_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(planting_request_terms, seedling_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'title_neighborhood': extra}
        if planting_request_terms.context_terms and not set(planting_request_terms.context_terms) <= set(planting_request_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, planting_request_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, planting_request_terms, seedling_entries)

    def combine(self, channels, tray_size_permitted, index, cue, context, head, planting_request_terms, seedling_entries):
        nursery_register_rows = fused(channels, tray_size_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, nursery_register_rows)
        picks = []
        for seedling_reference, values in nursery_register_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(SaplingLookupMatch(seedling_reference, tuple(sorted(values.items())), relevance, portion.get(seedling_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.nursery_lot))
        supply_sheet_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(nursery_register_rows, channels)
        return SaplingLookupRetrieval(supply_sheet_issued, context, counts, None if supply_sheet_issued else 'no_relevant_terms',
                         inspect(planting_request_terms,index,supply_sheet_issued,seedling_entries) | {'title_matches':hit_spans(seedling_entries,supply_sheet_issued,cue)})
