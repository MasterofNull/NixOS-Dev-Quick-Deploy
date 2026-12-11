base = ".agent/skills/skill-creator/scripts/"


def edit(path, pairs):
    s = open(base + path).read()
    for a, b in pairs:
        assert s.count(a) == 1, (path, a[:60])
        s = s.replace(a, b)
    open(base + path, "w").write(s)


edit("run_loop.py", [
    ('''            test_results = None
            test_summary = None
''', '''            test_results = None
            test_summary = None
            test_incomplete = []
'''),
    ('''            "train_incomplete": train_summary["incomplete"],
''', '''            "train_incomplete": train_summary["incomplete"],
            "train_incomplete_cases": train_incomplete,
            "test_incomplete_cases": test_incomplete if test_set else None,
'''),
])

edit("generate_report.py", [
    ('''def validate_report_data(data: object) -> dict:''', '''def case_key(r: dict) -> str:
    """Stable identity of an eval case: the evaluator's case id, else (legacy data) the query text."""
    return str(r.get("id") or r["query"])


def _union_cases(history: list[dict], results_keys: tuple[str, ...], incomplete_key: str) -> list[dict]:
    """Columns: every case seen in any iteration (scored or incomplete), in first-seen order, by case id."""
    seen: dict[str, dict] = {}
    for h in history:
        rows: list[dict] = []
        for key in results_keys:
            rows.extend(h.get(key) or [])
        rows.extend(h.get(incomplete_key) or [])
        for r in rows:
            seen.setdefault(case_key(r), {"query": r["query"], "should_trigger": r.get("should_trigger", True)})
    return [{"key": k, **v} for k, v in seen.items()]


def validate_report_data(data: object) -> dict:'''),
    ('''        if h.get("test_results") is not None:
            _validate_results(h["test_results"], f"{at}.test_results")
''', '''        if h.get("test_results") is not None:
            _validate_results(h["test_results"], f"{at}.test_results")
        for inc_key in ("train_incomplete_cases", "test_incomplete_cases"):
            if h.get(inc_key) is not None:
                _validate_results(h[inc_key], f"{at}.{inc_key}")
'''),
    ('''    train_queries: list[dict] = []
    test_queries: list[dict] = []
    if history:
        for r in history[0].get("train_results", history[0].get("results", [])):
            train_queries.append({"query": r["query"], "should_trigger": r.get("should_trigger", True)})
        if history[0].get("test_results"):
            for r in history[0].get("test_results", []):
                test_queries.append({"query": r["query"], "should_trigger": r.get("should_trigger", True)})
''', '''    # Columns are the union over all iterations (a case incomplete in iteration 1 must not vanish).
    train_queries = _union_cases([{**h, "train_results": h.get("train_results", h.get("results", []))}
                                  for h in history], ("train_results",), "train_incomplete_cases")
    test_queries = _union_cases(history, ("test_results",), "test_incomplete_cases")
'''),
    ('''        # Create lookups for results by query
        train_by_query = {r["query"]: r for r in train_results}
        test_by_query = {r["query"]: r for r in test_results} if test_results else {}
''', '''        # Lookups by case identity (never by query text: duplicate texts must not overwrite each other)
        train_by_query = {case_key(r): r for r in train_results}
        test_by_query = {case_key(r): r for r in test_results} if test_results else {}
        train_incomplete_keys = {case_key(r) for r in (h.get("train_incomplete_cases") or [])}
        test_incomplete_keys = {case_key(r) for r in (h.get("test_incomplete_cases") or [])}
'''),
    ('''            r = train_by_query.get(qinfo["query"])
            if r is None:
                # Errored/incomplete query: neither pass nor fail.
                html_parts.append('                <td class="result">n/a<span class="rate">incomplete</span></td>\\n')
                continue''', '''            r = train_by_query.get(qinfo["key"])
            if r is None:
                # Errored case: neither pass nor fail. Not scheduled this iteration: n/a.
                label = "incomplete" if qinfo["key"] in train_incomplete_keys else "not run"
                html_parts.append(f'                <td class="result">n/a<span class="rate">{label}</span></td>\\n')
                continue'''),
    ('''            r = test_by_query.get(qinfo["query"])
            if r is None:
                # Errored/incomplete query: neither pass nor fail.
                html_parts.append('                <td class="result test-result">n/a<span class="rate">incomplete</span></td>\\n')
                continue''', '''            r = test_by_query.get(qinfo["key"])
            if r is None:
                label = "incomplete" if qinfo["key"] in test_incomplete_keys else "not run"
                html_parts.append(f'                <td class="result test-result">n/a<span class="rate">{label}</span></td>\\n')
                continue'''),
])
print("ok")
