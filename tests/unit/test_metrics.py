from checks.experiment import percentiles, scores


def test_missing_source_and_ranking() -> None:
    precision, recall, rr, ndcg = scores(["b", "a"], ["a", "c"], 2)
    assert precision == recall == rr == 0.5
    assert 0.38 < ndcg < 0.39
    assert scores([], ["a"], 2) == [0, 0, 0, 0]
    assert percentiles(list(range(1, 21))) == [10.5, 19]
