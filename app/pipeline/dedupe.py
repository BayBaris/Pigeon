"""Farklı kaynaklarda aynı olayı anlatan haberleri başlıklarındaki nadir kelimelerden kümeler."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import combinations

from app.models import Item

STEM_LENGTH = 6
MIN_OVERLAP = 0.38
MIN_SHARED_RARE_WORDS = 3.0
MAX_GAP = timedelta(hours=48)

STOPWORDS = frozenset(
    """a an the of to for in on at by with and or is are as its it's after from this that new now
    be has have was were will can how why what your you i my our we he she they his her their
    about into over up out more most just than ve ile bir bu da de için ortaya çıktı oldu geldi
    sundu kullanıma yeni ilk hakkında ayrıntılar açıkladı açıklandı duyurdu belli işte nasıl""".split()
)

_WORD = re.compile(r"\w+")


def title_tokens(title: str) -> frozenset[str]:
    """Durak kelimeleri atılmış, ilk STEM_LENGTH harfine kısaltılmış küçük harfli kelimeler."""
    # str.lower() İ'yi noktalı iki karaktere çevirir (i + U+0307); "İptal" ile "iptal" ayrı kelime olmasın.
    words = _WORD.findall(title.replace("İ", "i").lower())
    return frozenset(w[:STEM_LENGTH] for w in words if len(w) > 1 and w not in STOPWORDS)


def find_clusters(items: Sequence[Item]) -> dict[int, int]:
    """Birden fazla haber içeren kümelerdeki her haberi kümenin en küçük kimliğine eşler.

    Kelime ağırlığı bu haber kümesindeki IDF'tir: günün çok geçen kelimeleri ("GTA 6",
    "Black Friday") az, tek olaya özgü kelimeler ("Next Fest", "Valve") çok sayılır. İki haber
    ortak kelimelerinin ağırlığı hem kısa başlığın MIN_OVERLAP oranını hem de en nadir
    kelimenin MIN_SHARED_RARE_WORDS katını geçerse aynı olaydır.
    """
    tokens = {item.id: title_tokens(item.title) for item in items}
    document_frequency = Counter(token for words in tokens.values() for token in words)
    count = len(items)
    idf = {t: math.log((count + 1) / (df + 1)) + 1 for t, df in document_frequency.items()}
    rarest = math.log((count + 1) / 2) + 1

    parent = {item.id: item.id for item in items}

    def root(item_id: int) -> int:
        while parent[item_id] != item_id:
            parent[item_id] = parent[parent[item_id]]
            item_id = parent[item_id]
        return item_id

    for a, b in combinations(items, 2):
        if a.source_id == b.source_id or abs(_moment(a) - _moment(b)) > MAX_GAP:
            continue
        words_a, words_b = tokens[a.id], tokens[b.id]
        if not words_a or not words_b:
            continue
        shared = sum(idf[t] for t in words_a & words_b)
        shorter = min(sum(idf[t] for t in words_a), sum(idf[t] for t in words_b))
        if shared / shorter >= MIN_OVERLAP and shared >= MIN_SHARED_RARE_WORDS * rarest:
            low, high = sorted((root(a.id), root(b.id)))
            parent[high] = low

    groups = Counter(root(item.id) for item in items)
    return {item.id: root(item.id) for item in items if groups[root(item.id)] > 1}


def _moment(item: Item) -> datetime:
    return item.published_at or item.fetched_at
