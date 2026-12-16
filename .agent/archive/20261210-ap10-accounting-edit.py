base = ".agent/skills/skill-creator/scripts/"


def edit(path, pairs):
    s = open(base + path).read()
    for a, b in pairs:
        assert s.count(a) == 1, (path, a)
        s = s.replace(a, b)
    open(base + path, "w").write(s)


edit("run_eval.py", [
    ('''    out: list[dict] = []
    seen_ids: set[str] = set()''', '''    if not isinstance(eval_set, list) or not eval_set:
        raise ValueError("eval set is empty: nothing to score (an empty set must never read as all passed)")
    out: list[dict] = []
    seen_ids: set[str] = set()'''),
    ('''def run_eval(
    eval_set: list[dict],''', '''def positive_int(value) -> int:
    """argparse type: an integer >= 1."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {n}")
    return n


def run_eval(
    eval_set: list[dict],'''),
    ('''    """Run the full eval set and return results."""
    eval_set = normalize_eval_set(eval_set)
''', '''    """Run the full eval set and return results."""
    if not isinstance(runs_per_query, int) or isinstance(runs_per_query, bool) or runs_per_query < 1:
        raise ValueError(f"runs_per_query must be a positive integer, got {runs_per_query!r}")
    if not isinstance(num_workers, int) or isinstance(num_workers, bool) or num_workers < 1:
        raise ValueError(f"num_workers must be a positive integer, got {num_workers!r}")
    eval_set = normalize_eval_set(eval_set)
'''),
    ('''    passed = sum(1 for r in results if r["pass"])
    total = len(results)
''', '''    passed = sum(1 for r in results if r["pass"])
    # The denominator is the planned case count: an errored case is neither pass nor fail, but it
    # never shrinks the total (1 pass + 9 worker errors is 1/10, not 1/1).
    total = len(eval_set)
    failed = total - passed - len(incomplete)
'''),
    ('''            "failed": total - passed,
            "incomplete": len(incomplete),''', '''            "failed": failed,
            "incomplete": len(incomplete),'''),
    ('''    parser.add_argument("--num-workers", type=int, default=10,''', '''    parser.add_argument("--num-workers", type=positive_int, default=10,'''),
    ('''    parser.add_argument("--runs-per-query", type=int, default=3,''', '''    parser.add_argument("--runs-per-query", type=positive_int, default=3,'''),
    ('''        print(f"Results: {summary['passed']}/{summary['total']} passed", file=sys.stderr)''',
     '''        print(f"Results: {summary['passed']}/{summary['total']} passed, {summary['failed']} failed, "
              f"{summary['incomplete']} incomplete", file=sys.stderr)'''),
])

edit("run_loop.py", [
    ('''    parser.add_argument("--num-workers", type=int, default=10,''', '''    parser.add_argument("--num-workers", type=positive_int, default=10,'''),
    ('''    parser.add_argument("--runs-per-query", type=int, default=3,''', '''    parser.add_argument("--runs-per-query", type=positive_int, default=3,'''),
    ('''    parser.add_argument("--max-iterations", type=int, default=5,''', '''    parser.add_argument("--max-iterations", type=positive_int, default=5,'''),
    ('''    # Validate and assign stable case ids before splitting (results join by id, not query text).
    eval_set = normalize_eval_set(eval_set)
''', '''    if not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError(f"max_iterations must be a positive integer, got {max_iterations!r}")
    if not 0 <= holdout < 1:
        raise ValueError(f"holdout must be in [0, 1), got {holdout!r}")

    # Validate (an empty set is rejected) and assign stable case ids before splitting
    # (results join by id, not query text).
    eval_set = normalize_eval_set(eval_set)
'''),
    ('''    else:
        train_set = eval_set
        test_set = []
''', '''    else:
        train_set = eval_set
        test_set = []
    if not train_set:
        raise ValueError("empty training set: nothing to score")
'''),
])
print("ok")
