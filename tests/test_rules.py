from datetime import UTC, datetime

import pytest

from app.classify.base import create_classifier
from app.classify.rules import ENGINE_VERSION, RulesClassifier, load_interests
from app.config import CONFIG_DIR, ConfigError, load_settings
from app.models import Item

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

INTERESTS = """\
scoring: {title_weight: 3, excerpt_weight: 1, source_hint: 1.0, relevance_scale: 6}
categories:
  game:
    engines: {weight: 2.5, terms: [Unity, Godot, game engine]}
    industry: {weight: 2.0, terms: [valuation, studio]}
  engineering:
    os: {weight: 1.5, terms: [Linux, kernel]}
    tools: {weight: 1.5, terms: [Go, Rust]}
  ai:
    general: {weight: 1.0, terms: [AI]}
exclude:
  crypto: {terms: [bitcoin, NFT]}
  markets: {unless_category: game, terms: [stock market, share price]}
"""

SOURCES = {"gamesite": "game", "techsite": "engineering", "aisite": "ai"}


@pytest.fixture
def rules(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(INTERESTS, encoding="utf-8")
    return RulesClassifier(load_interests(path), SOURCES)


def classify(rules, title, excerpt=None, source="techsite"):
    [result] = rules.classify([Item(1, source, "https://a.example/1", title, excerpt, NOW, NOW)])
    return result


def testTitleOutweighsExcerpt(rules):
    in_title = classify(rules, "Godot 4.5 released", source="aisite")
    in_excerpt = classify(rules, "Big release", "New Godot version", source="aisite")

    assert in_title.category == in_excerpt.category == "game"
    assert in_title.relevance > in_excerpt.relevance
    assert in_title.reasons[0] == "başlık: Godot (engines)"


@pytest.mark.parametrize("title", ["She said it was fine", "Fair weather", "Let's go home"])
def testShortTermsNeedExactWord(rules, title):
    result = classify(rules, title, source="gamesite")

    assert result.topics == ()


def testShortTermsAreCaseSensitive(rules):
    assert classify(rules, "New AI chip", source="gamesite").category == "ai"
    assert classify(rules, "Go 1.24 ships", source="gamesite").category == "engineering"


def testLongTermsIgnoreCaseAndPlural(rules):
    result = classify(rules, "Two new GAME ENGINES compared", source="techsite")

    assert result.category == "game"
    assert result.topics == ("engines",)


def testWordInsideWordDoesNotMatch(rules):
    assert classify(rules, "Rusty pipes", source="gamesite").topics == ()


def testSourceIsOnlyAHint(rules):
    assert classify(rules, "Linux kernel 7.5 lands", source="gamesite").category == "engineering"


def testSourceDecidesEqualScores(rules):
    as_tech = classify(rules, "Studio rewrites in Rust", "kernel", source="techsite")
    as_game = classify(rules, "Studio rewrites in Rust", "kernel", source="gamesite")

    assert (as_tech.category, as_game.category) == ("engineering", "game")
    assert "kaynak: techsite" in as_tech.reasons


def testUnmatchedItemGetsLowRelevance(rules):
    result = classify(rules, "Something unrelated", source="gamesite")

    assert result.category == "game"
    assert result.relevance == pytest.approx(1 / 7, abs=1e-4)


def testCryptoIsAlwaysDropped(rules):
    result = classify(rules, "Studio launches NFT collection", source="gamesite")

    assert result.category == "irrelevant"
    assert result.reasons == ("dışlandı (crypto): NFT",)


def testMarketNewsDroppedOutsideGames(rules):
    assert classify(rules, "Share price slides on Wall St", source="gamesite").category == "irrelevant"


def testGameCompanyFinanceIsKept(rules):
    result = classify(rules, "Studio share price jumps after valuation", source="techsite")

    assert result.category == "game"


def testRelevanceStaysWithinRange(rules):
    result = classify(rules, "Godot game engine studio valuation in Unity", "Godot", source="gamesite")

    assert 0.0 < result.relevance < 1.0


def testVersionFollowsInterestsFile(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(INTERESTS, encoding="utf-8")
    before = RulesClassifier(load_interests(path), SOURCES).version
    path.write_text(INTERESTS.replace("weight: 2.5", "weight: 3.0"), encoding="utf-8")
    after = RulesClassifier(load_interests(path), SOURCES).version

    assert before != after
    assert before.startswith(f"{ENGINE_VERSION}+")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("  ai:\n", "  sports:\n", "bilinmeyen alan"),
        ("weight: 2.5", "weight: -1", "pozitif"),
        ("terms: [AI]", "terms: []", "terms"),
        ("unless_category: game", "unless_category: chess", "unless_category"),
    ],
)
def testBrokenInterestsAreReported(tmp_path, old, new, message):
    path = tmp_path / "interests.yaml"
    path.write_text(INTERESTS.replace(old, new), encoding="utf-8")

    with pytest.raises(ConfigError, match=message):
        load_interests(path)


def testShippedInterestsLoadThroughFactory():
    classifier = create_classifier("rules", load_settings(CONFIG_DIR, include_local=False))

    assert classifier.name == "rules"
    assert {t.category for t in classifier.interests.topics} == {"game", "engineering", "ai"}


CONTEXT = """\
  film_tv:
    unless_topics: [game.engines, engineering]
    terms: [Blu-ray, Netflix]
"""


@pytest.fixture
def context_rules(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(INTERESTS.replace("exclude:\n", "exclude:\n" + CONTEXT), encoding="utf-8")
    return RulesClassifier(load_interests(path), SOURCES)


def testFilmNewsWithoutContextIsDropped(context_rules):
    result = classify(context_rules, "Studio drama lands on Blu-ray", source="gamesite")

    assert result.reasons == ("dışlandı (film_tv): Blu-ray",)


@pytest.mark.parametrize("title", ["Netflix ships a Godot game", "Netflix moves encoding to Linux"])
def testContextTopicKeepsFilmNews(context_rules, title):
    assert classify(context_rules, title, source="gamesite").category != "irrelevant"


def testUnknownContextTopicIsReported(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(INTERESTS.replace("exclude:\n", "exclude:\n" + CONTEXT.replace("game.engines", "game.movies")), encoding="utf-8")

    with pytest.raises(ConfigError, match="unless_topics"):
        load_interests(path)


TURKISH = """\
scoring: {title_weight: 3, excerpt_weight: 1, source_hint: 1.0, relevance_scale: 6}
categories:
  game:
    general: {weight: 0.5, terms: [oyun*]}
    industry: {weight: 2.0, terms: [yatırım*, stüdyo*]}
  engineering:
    hardware: {weight: 1.5, terms: [işlemci*, Intel]}
  ai:
    general: {weight: 1.0, terms: [yapay zeka*]}
"""


@pytest.fixture
def turkish(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(TURKISH, encoding="utf-8")
    return RulesClassifier(load_interests(path), SOURCES)


@pytest.mark.parametrize(
    ("title", "topics"),
    [("Yeni oyunları duyurdu", ("general",)), ("Stüdyonun yatırımı açıklandı", ("industry",))],
)
def testTurkishStemsMatchSuffixes(turkish, title, topics):
    assert classify(turkish, title, source="gamesite").topics == topics


def testTurkishCaseRulesApply(turkish):
    assert classify(turkish, "İŞLEMCİLERDE YENİ DÖNEM", source="gamesite").category == "engineering"
    assert classify(turkish, "Yapay Zekanın geleceği", source="gamesite").category == "ai"


def testTurkishStemNeedsWordStart(turkish):
    assert classify(turkish, "Koyun sürüsü", source="techsite").topics == ()


def testEnglishTermsKeepEnglishCase(turkish):
    assert classify(turkish, "INTEL earnings", source="gamesite").category == "engineering"


CONTEXTUAL = """\
scoring: {title_weight: 3, excerpt_weight: 1, source_hint: 1.0, relevance_scale: 6}
categories:
  game:
    industry: {weight: 2.0, needs_context: true, terms: [studio, yatırım*]}
    general: {weight: 0.5, terms: [game, oyun*]}
  engineering:
    hardware: {weight: 1.5, terms: [GPU]}
  ai:
    general: {weight: 1.0, terms: [AI]}
"""


@pytest.fixture
def contextual(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(CONTEXTUAL, encoding="utf-8")
    return RulesClassifier(load_interests(path), SOURCES)


def testBusinessTermAloneStaysWithSource(contextual):
    result = classify(contextual, "Şirket 1,2 milyar dolar yatırım aldı", source="aisite")

    assert result.category == "ai"
    assert result.topics == ()


def testBusinessTermCountsInGameSource(contextual):
    result = classify(contextual, "Studio announces layoffs", source="gamesite")

    assert result.topics == ("industry",)


def testGameContextUnlocksBusinessTerm(contextual):
    result = classify(contextual, "Oyun girişimi yatırım aldı", source="aisite")

    assert result.category == "game"
    assert set(result.topics) == {"industry", "general"}


def testNeedsContextMustBeBoolean(tmp_path):
    path = tmp_path / "interests.yaml"
    path.write_text(CONTEXTUAL.replace("needs_context: true", "needs_context: evet"), encoding="utf-8")

    with pytest.raises(ConfigError, match="needs_context"):
        load_interests(path)
