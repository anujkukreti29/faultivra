from dataclasses import dataclass, asdict
import math
WEIGHTS={'functionality':.40,'integrity':.25,'regression':.20,'durability':.10,'efficiency':.05}
@dataclass(frozen=True)
class Check:
    name: str
    dimension: str
    passed: bool
    critical: bool = False
    detail: str = ''

def validate_weights(weights):
    if set(weights)!=set(WEIGHTS) or any(not isinstance(v,(float,int)) or not math.isfinite(v) or v<0 for v in weights.values()) or not math.isclose(sum(weights.values()),1):
        raise ValueError('invalid reward weights')

def evaluate(checks: list[Check], efficiency: float=1., weights=None) -> dict:
    weights=WEIGHTS if weights is None else weights
    validate_weights(weights)
    if not 0<=efficiency<=1 or not checks or any(c.dimension not in set(WEIGHTS)-{'efficiency'} for c in checks):
        raise ValueError('invalid evaluation')
    groups={k:[c.passed for c in checks if c.dimension==k] for k in WEIGHTS if k!='efficiency'}
    if any(not values for values in groups.values()):
        raise ValueError('missing evaluation dimension')
    scores={k:sum(v)/len(v) for k,v in groups.items()}
    strict=all(c.passed for c in checks)
    gate=all(c.passed for c in checks if c.critical)
    scores['efficiency']=efficiency if strict else 0.
    return {'strict_success':strict,'reward':round(sum(weights[k]*scores[k] for k in weights),8) if gate else 0.,'components':scores,'checks':[asdict(c) for c in checks]}
