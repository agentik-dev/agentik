"""Result records shared by single turns and fan-outs."""
from collections import namedtuple
from typing import NamedTuple, Optional


class ShardResult(NamedTuple):
    label: str
    type: str
    state: str
    cost_usd: Optional[float]
    estimated: bool
    result_path: Optional[str]
    reason: Optional[str]
    model: Optional[str]


# al25 R8: session_id and resumed belong only to a turn. The public result
# for a named provider instead carries that name and its total token counts.
TurnResult = namedtuple("TurnResult", ShardResult._fields + ("session_id", "resumed"),
                        defaults=(None, None))
ProviderResult = namedtuple("ProviderResult", ShardResult._fields + ("provider", "tokens"),
                            defaults=(None, None))


def with_provider(result, name: str, tokens: Optional[dict]) -> ProviderResult:
    fields = {key: getattr(result, key) for key in ShardResult._fields}
    return ProviderResult(**fields, provider=name, tokens=tokens)


class FanoutResult(NamedTuple):
    id: str
    rc: int
    spent_usd: Optional[float]
    budget_usd: Optional[float]
    shards: list
    write: Optional[list] = None
    overlap: Optional[dict] = None
    trial: Optional[dict] = None
