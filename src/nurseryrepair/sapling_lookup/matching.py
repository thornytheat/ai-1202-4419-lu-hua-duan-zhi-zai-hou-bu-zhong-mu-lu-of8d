from collections import Counter, defaultdict
from math import log1p

from ..planting_intent.contracts import fold
from ..planting_intent.service import token_values


def reversed_fields(seedling_entries):
    terms = defaultdict(dict)
    population = {}
    for item in seedling_entries:
        vector = Counter(token_values(item.planting_conditions))
        for label in (item.batch_label, item.batch_label, *item.species_terms):
            vector.update(token_values(label))
        population[item.nursery_lot] = sum(vector.values())
        for label, frequency in vector.items():
            terms[label][item.nursery_lot] = frequency
    return dict(terms), population


def lexical(postings, lengths, terms):
    from math import fsum, log, sqrt

    if not lengths:
        return {}
    signal = {term: 1 + log((1 + len(lengths))/(1 + len(hits))) for term, hits in postings.items()}
    norms = defaultdict(list)
    for term, documents in postings.items():
        for label, count in documents.items():
            norms[label].append(((1 + log(count)) * signal[term]) ** 2)
    weights = Counter(terms)
    wanted = {term: (1 + log(count)) * signal.get(term, 1 + log(1 + len(lengths)))
              for term, count in weights.items()}
    query_norm = sqrt(fsum(weight * weight for weight in wanted.values()))
    arrivals = defaultdict(list)
    for term, asked in sorted(wanted.items()):
        for identity, count in postings.get(term, {}).items():
            arrivals[identity].append((1 + log(count)) * signal[term] * asked)
    return {identity: fsum(seedling_entries)/(query_norm * sqrt(fsum(norms[identity]))) for identity, seedling_entries in arrivals.items()}


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(seedling_reference for word in term_set for seedling_reference in postings.get(word, {}))
    return {seedling_reference: hits[seedling_reference] / len(term_set) for seedling_reference in identifiers}


def fused(channels, tray_size_permitted, base, limit):
    from .contracts import valid_scores

    ranks = defaultdict(dict)
    for channel, season_current in channels.items():
        season_current = valid_scores(season_current, tray_size_permitted)
        nursery_register_previous = None
        rank = 0
        for place, (seedling_reference, available_stock_value) in enumerate(sorted(season_current.items(), key=lambda pair: (-pair[1], pair[0])), 1):
            if available_stock_value != nursery_register_previous:
                rank = place
                nursery_register_previous = available_stock_value
            if rank > limit:
                break
            ranks[seedling_reference][channel] = 1 / (base + rank)
    return ranks


def secondary(planting_request_terms, seedling_entries, cue):
    def chargrams(text):
        characters = ''.join(token_values(text))
        if len(characters) < 3:
            return {characters} if characters else set()
        return {characters[i:i+3] for i in range(len(characters)-2)}

    wanted = chargrams(planting_request_terms.text)
    if not wanted:
        return {}
    scores = {}
    for seedling in seedling_entries:
        options = [chargrams(title) for title in (seedling.batch_label, *seedling.species_terms)]
        similarity = max((2 * len(option & wanted) / (len(option) + len(wanted)) for option in options), default=0)
        if similarity >= 0.16:
            scores[seedling.nursery_lot] = similarity
    return scores

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(seedling_entries, edition_key):
    return reversed_fields(seedling_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(planting_request_terms, index, seedling_ranked, documents):
    desired = {seedling_candidate.nursery_lot for seedling_candidate in seedling_ranked}
    seeds = Counter()
    for batch in documents:
        if batch.nursery_lot in desired:
            seeds[batch.source] = max(seeds[batch.source],batch.available_plants)
    return {'largest_shipments':dict(sorted(seeds.items())), 'upper_bound_stock':seeds.total()}

def hit_spans(documents, seedling_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..planting_intent.service import tokenize

    by_ref = {nursery_register_edition.nursery_lot:nursery_register_edition for nursery_register_edition in documents}
    words = set(cue)
    grower_result = {}
    for hit in seedling_ranked:
        title = by_ref[hit.nursery_lot].batch_label
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            grower_result[hit.nursery_lot] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return grower_result
