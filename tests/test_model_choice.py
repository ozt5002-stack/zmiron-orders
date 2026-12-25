from app.config import Settings
from evals.compare import MODELS, compare


def test_the_model_in_use_is_the_cheapest_that_meets_every_target():
    """D-04. If a new run changes the answer, the decision has to be made again."""
    assert next(m for m in MODELS if all(good for _, good in compare(m).values())) == Settings.llm_model
