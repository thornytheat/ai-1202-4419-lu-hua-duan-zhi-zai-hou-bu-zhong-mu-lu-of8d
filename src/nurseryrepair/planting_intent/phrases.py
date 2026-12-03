from collections import defaultdict
from unicodedata import category

from .contracts import PlantingIntentLexeme, fold


def tokenize(text):
    from itertools import groupby

    letters = []
    start = 0
    output = []
    for right in range(1,len(text)+1):
        if right < len(text) and (category(text[right]).startswith('M') or text[right:right+1] == '\u200d'):
            continue
        letters.extend((start,right,char) for char in fold(text[start:right]))
        start = right
    for connected, stream in groupby(letters,key=lambda item: item[-1].isascii() and item[-1].isalnum()):
        segment = tuple(stream)
        if connected:
            output.append(PlantingIntentLexeme(''.join(item[-1] for item in segment),segment[0][0],segment[-1][1]))
        else:
            output.extend(PlantingIntentLexeme(ch,i,j) for i,j,ch in segment if ch.isalnum() or category(ch)[0]=='S')
    return tuple(output)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    indices = defaultdict(set)
    for offset, fragment in enumerate(tokens):
        indices[fragment.text].add(offset)
    results = defaultdict(list)
    for phrase in rules:
        words = token_values(phrase.source)
        if not words:
            continue
        seedling_candidates = set.intersection(*(set(i-offset for i in indices[word]) for offset,word in enumerate(words)))
        for left in sorted(seedling_candidates):
            end = left + len(words)
            if left and tokens[left-1].end > tokens[left].start:
                continue
            if end < len(tokens) and tokens[end-1].end > tokens[end].start:
                continue
            results[left].append((end,phrase))
    return results


def compile_rules(nursery_register_rows):
    active = {}
    for rule in nursery_register_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Maximize total priority over competing and overlapping phrase replacements."""
    seedling_hits = match_table(tokens, rules)
    best = [(0, 0, ()) for _ in range(len(tokens) + 1)]
    for cursor in range(len(tokens) - 1, -1, -1):
        alternatives = [best[cursor + 1]]
        for stop, rule in seedling_hits.get(cursor, ()):
            score, covered, remain = best[stop]
            location = (tokens[cursor].start, tokens[stop - 1].end, rule.target)
            alternatives.append((score + rule.priority + 1, covered + stop - cursor, (location,) + remain))
        best[cursor] = min(alternatives, key=lambda option: (-option[0], -option[1], option[2]))
    return best[0][2]
