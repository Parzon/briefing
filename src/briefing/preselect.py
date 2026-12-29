"""Which entries is the model asked about, when there are more than it can judge before breakfast?

Wide sources bring hundreds of entries a day, and each costs a question. Those with an answer already cost nothing. Of
the others, the plain keywords decide which are the most promising.
"""

from collections.abc import Callable, Sequence

from briefing import interests
from briefing.models import Item


def worth_asking(
    items: Sequence[Item], questions: int, is_answered: Callable[[Item], bool], profile: interests.Profile
) -> list[Item]:
    """The answered items and the best `questions` of the others, in the order of `items`.

    Best is: more keyword points, then more votes, then newer. With a profile without topics only the last two count.
    """
    waiting = [item for item in items if not is_answered(item)]
    waiting.sort(key=lambda item: item.published.timestamp() if item.published else 0.0, reverse=True)
    waiting.sort(key=lambda item: (interests.score(item, profile).total, item.points), reverse=True)
    left_out = {id(item) for item in waiting[questions:]}
    return [item for item in items if id(item) not in left_out]
