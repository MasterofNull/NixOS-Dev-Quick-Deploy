#!/usr/bin/env python3
"""Generate an HTML report from run_loop.py output.

Takes the JSON output from run_loop.py and generates a visual HTML report
showing each description attempt with check/x for each test case.
Distinguishes between train and test queries.
"""

import argparse
import html
import json
import sys
from pathlib import Path


def esc(value: object) -> str:
    """Escape any value for HTML text or a double-quoted attribute."""
    return html.escape(str(value), quote=True)


def _nonneg_int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{where}: expected a non-negative integer, got {value!r}")
    return value


def _opt_int(value: object, where: str) -> int | None:
    return None if value is None else _nonneg_int(value, where)


def _validate_results(results: object, where: str) -> list[dict]:
    if not isinstance(results, list):
        raise ValueError(f"{where}: expected a list")
    for i, r in enumerate(results):
        at = f"{where}[{i}]"
        if not isinstance(r, dict) or not isinstance(r.get("query"), str):
            raise ValueError(f"{at}: expected an object with a string 'query'")
        if not isinstance(r.get("should_trigger", True), bool):
            raise ValueError(f"{at}.should_trigger: expected a boolean")
        if not isinstance(r.get("pass", False), bool):
            raise ValueError(f"{at}.pass: expected a boolean")
        _nonneg_int(r.get("triggers", 0), f"{at}.triggers")
        _nonneg_int(r.get("runs", 0), f"{at}.runs")
    return results


def case_key(r: dict) -> str:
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


def validate_report_data(data: object) -> dict:
    """Schema-check run_loop output before rendering; raises ValueError on any violation."""
    if not isinstance(data, dict):
        raise ValueError("report data must be a JSON object")
    history = data.get("history", [])
    if not isinstance(history, list):
        raise ValueError("history: expected a list")
    for i, h in enumerate(history):
        at = f"history[{i}]"
        if not isinstance(h, dict):
            raise ValueError(f"{at}: expected an object")
        _validate_results(h.get("train_results", h.get("results", [])), f"{at}.train_results")
        if h.get("test_results") is not None:
            _validate_results(h["test_results"], f"{at}.test_results")
        for inc_key in ("train_incomplete_cases", "test_incomplete_cases"):
            if h.get(inc_key) is not None:
                _validate_results(h[inc_key], f"{at}.{inc_key}")
        for key in ("train_passed", "test_passed", "passed", "train_incomplete", "test_incomplete"):
            _opt_int(h.get(key), f"{at}.{key}")
    for key in ("iterations_run", "train_size", "test_size"):
        _opt_int(data.get(key), key)
    for key in ("original_description", "best_description", "best_score", "best_test_score",
                "best_validation_score", "best_train_score", "selection_basis"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise ValueError(f"{key}: expected a string")
    return data


def generate_html(data: dict, auto_refresh: bool = False, skill_name: str = "") -> str:
    """Generate HTML report from loop output data. If auto_refresh is True, adds a meta refresh tag."""
    data = validate_report_data(data)
    history = data.get("history", [])
    title_prefix = esc(str(skill_name) + " \u2014 ") if skill_name else ""

    # Get all unique queries from train and test sets, with should_trigger info
    # Columns are the union over all iterations (a case incomplete in iteration 1 must not vanish).
    train_queries = _union_cases([{**h, "train_results": h.get("train_results", h.get("results", []))}
                                  for h in history], ("train_results",), "train_incomplete_cases")
    test_queries = _union_cases(history, ("test_results",), "test_incomplete_cases")

    refresh_tag = '    <meta http-equiv="refresh" content="5">\n' if auto_refresh else ""

    html_parts = ["""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
""" + refresh_tag + """    <title>""" + title_prefix + """Skill Description Optimization</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Poppins:wght@500;600&family=Lora:wght@400;500&display=swap" rel="stylesheet">
    <style>
        body {
            font-family: 'Lora', Georgia, serif;
            max-width: 100%;
            margin: 0 auto;
            padding: 20px;
            background: #faf9f5;
            color: #141413;
        }
        h1 { font-family: 'Poppins', sans-serif; color: #141413; }
        .explainer {
            background: white;
            padding: 15px;
            border-radius: 6px;
            margin-bottom: 20px;
            border: 1px solid #e8e6dc;
            color: #b0aea5;
            font-size: 0.875rem;
            line-height: 1.6;
        }
        .summary {
            background: white;
            padding: 15px;
            border-radius: 6px;
            margin-bottom: 20px;
            border: 1px solid #e8e6dc;
        }
        .summary p { margin: 5px 0; }
        .best { color: #788c5d; font-weight: bold; }
        .table-container {
            overflow-x: auto;
            width: 100%;
        }
        table {
            border-collapse: collapse;
            background: white;
            border: 1px solid #e8e6dc;
            border-radius: 6px;
            font-size: 12px;
            min-width: 100%;
        }
        th, td {
            padding: 8px;
            text-align: left;
            border: 1px solid #e8e6dc;
            white-space: normal;
            word-wrap: break-word;
        }
        th {
            font-family: 'Poppins', sans-serif;
            background: #141413;
            color: #faf9f5;
            font-weight: 500;
        }
        th.test-col {
            background: #6a9bcc;
        }
        th.query-col { min-width: 200px; }
        td.description {
            font-family: monospace;
            font-size: 11px;
            word-wrap: break-word;
            max-width: 400px;
        }
        td.result {
            text-align: center;
            font-size: 16px;
            min-width: 40px;
        }
        td.test-result {
            background: #f0f6fc;
        }
        .pass { color: #788c5d; }
        .fail { color: #c44; }
        .rate {
            font-size: 9px;
            color: #b0aea5;
            display: block;
        }
        tr:hover { background: #faf9f5; }
        .score {
            display: inline-block;
            padding: 2px 6px;
            border-radius: 4px;
            font-weight: bold;
            font-size: 11px;
        }
        .score-good { background: #eef2e8; color: #788c5d; }
        .score-ok { background: #fef3c7; color: #d97706; }
        .score-bad { background: #fceaea; color: #c44; }
        .train-label { color: #b0aea5; font-size: 10px; }
        .test-label { color: #6a9bcc; font-size: 10px; font-weight: bold; }
        .best-row { background: #f5f8f2; }
        th.positive-col { border-bottom: 3px solid #788c5d; }
        th.negative-col { border-bottom: 3px solid #c44; }
        th.test-col.positive-col { border-bottom: 3px solid #788c5d; }
        th.test-col.negative-col { border-bottom: 3px solid #c44; }
        .legend { font-family: 'Poppins', sans-serif; display: flex; gap: 20px; margin-bottom: 10px; font-size: 13px; align-items: center; }
        .legend-item { display: flex; align-items: center; gap: 6px; }
        .legend-swatch { width: 16px; height: 16px; border-radius: 3px; display: inline-block; }
        .swatch-positive { background: #141413; border-bottom: 3px solid #788c5d; }
        .swatch-negative { background: #141413; border-bottom: 3px solid #c44; }
        .swatch-test { background: #6a9bcc; }
        .swatch-train { background: #141413; }
    </style>
</head>
<body>
    <h1>""" + title_prefix + """Skill Description Optimization</h1>
    <div class="explainer">
        <strong>Optimizing your skill's description.</strong> This page updates automatically as Claude tests different versions of your skill's description. Each row is an iteration — a new description attempt. The columns show test queries: green checkmarks mean the skill triggered correctly (or correctly didn't trigger), red crosses mean it got it wrong. The "Train" score shows performance on queries used to improve the description; the "Test" score shows performance on held-out queries the optimizer hasn't seen. When it's done, Claude will apply the best-performing description to your skill.
    </div>
"""]

    # Summary section
    # The holdout picked the winner, so its score is a validation score, not an untouched test score.
    basis = data.get("selection_basis")
    if basis is None:
        basis = "validation" if data.get("best_test_score") else "train"
    basis_label = "validation (selected on this set; optimistic)" if basis == "validation" else str(basis)
    best_score = data.get("best_validation_score") or data.get("best_score") or "n/a"
    html_parts.append(f"""
    <div class="summary">
        <p><strong>Original:</strong> {esc(data.get('original_description', 'N/A'))}</p>
        <p class="best"><strong>Best:</strong> {esc(data.get('best_description', 'N/A'))}</p>
        <p><strong>Best Score:</strong> {esc(best_score)} ({esc(basis_label)})</p>
        <p><strong>Iterations:</strong> {esc(data.get('iterations_run', 0))} | <strong>Train:</strong> {esc(data.get('train_size', '?'))} | <strong>Test:</strong> {esc(data.get('test_size', '?'))}</p>
    </div>
""")

    # Legend
    html_parts.append("""
    <div class="legend">
        <span style="font-weight:600">Query columns:</span>
        <span class="legend-item"><span class="legend-swatch swatch-positive"></span> Should trigger</span>
        <span class="legend-item"><span class="legend-swatch swatch-negative"></span> Should NOT trigger</span>
        <span class="legend-item"><span class="legend-swatch swatch-train"></span> Train</span>
        <span class="legend-item"><span class="legend-swatch swatch-test"></span> Test</span>
    </div>
""")

    # Table header
    html_parts.append("""
    <div class="table-container">
    <table>
        <thead>
            <tr>
                <th>Iter</th>
                <th>Train</th>
                <th>Test</th>
                <th class="query-col">Description</th>
""")

    # Add column headers for train queries
    for qinfo in train_queries:
        polarity = "positive-col" if qinfo["should_trigger"] else "negative-col"
        html_parts.append(f'                <th class="{polarity}">{esc(qinfo["query"])}</th>\n')

    # Add column headers for test queries (different color)
    for qinfo in test_queries:
        polarity = "positive-col" if qinfo["should_trigger"] else "negative-col"
        html_parts.append(f'                <th class="test-col {polarity}">{esc(qinfo["query"])}</th>\n')

    html_parts.append("""            </tr>
        </thead>
        <tbody>
""")

    # Find best iteration for highlighting; an iteration with incomplete cases is only eligible
    # when every iteration is incomplete (same rule as run_loop).
    if test_queries:
        score_key, inc_key = "test_passed", "test_incomplete"
    else:
        score_key, inc_key = "train_passed", "train_incomplete"
    complete = [h for h in history if not h.get(inc_key)]
    pool = complete or history
    best_iter = max(pool, key=lambda h: h.get(score_key, h.get("passed", 0)) or 0).get("iteration") if pool else None

    # Add rows for each iteration
    for h in history:
        iteration = h.get("iteration", "?")
        description = h.get("description", "")
        train_results = h.get("train_results") or h.get("results") or []
        test_results = h.get("test_results") or []

        # Lookups by case identity (never by query text: duplicate texts must not overwrite each other)
        train_by_query = {case_key(r): r for r in train_results}
        test_by_query = {case_key(r): r for r in test_results} if test_results else {}
        train_incomplete_keys = {case_key(r) for r in (h.get("train_incomplete_cases") or [])}
        test_incomplete_keys = {case_key(r) for r in (h.get("test_incomplete_cases") or [])}

        # Compute aggregate correct/total runs across all retries
        def aggregate_runs(results: list[dict]) -> tuple[int, int]:
            correct = 0
            total = 0
            for r in results:
                runs = r.get("runs", 0)
                triggers = r.get("triggers", 0)
                total += runs
                if r.get("should_trigger", True):
                    correct += triggers
                else:
                    correct += runs - triggers
            return correct, total

        train_correct, train_runs = aggregate_runs(train_results)
        test_correct, test_runs = aggregate_runs(test_results)

        # Determine score classes
        def score_class(correct: int, total: int) -> str:
            if total > 0:
                ratio = correct / total
                if ratio >= 0.8:
                    return "score-good"
                elif ratio >= 0.5:
                    return "score-ok"
            return "score-bad"

        train_class = score_class(train_correct, train_runs)
        test_class = score_class(test_correct, test_runs)

        row_class = "best-row" if iteration == best_iter else ""
        train_inc = h.get("train_incomplete") or 0
        test_inc = h.get("test_incomplete") or 0
        train_note = f" ({train_inc} incomplete)" if train_inc else ""
        test_note = f" ({test_inc} incomplete)" if test_inc else ""
        test_cell = f"{test_correct}/{test_runs}{test_note}" if test_results or test_inc else "n/a"

        html_parts.append(f"""            <tr class="{row_class}">
                <td>{esc(iteration)}</td>
                <td><span class="score {train_class}">{train_correct}/{train_runs}{train_note}</span></td>
                <td><span class="score {test_class if test_results else 'score-ok'}">{esc(test_cell)}</span></td>
                <td class="description">{esc(description)}</td>
""")

        # Add result for each train query
        for qinfo in train_queries:
            r = train_by_query.get(qinfo["key"])
            if r is None:
                # Errored case: neither pass nor fail. Not scheduled this iteration: n/a.
                label = "incomplete" if qinfo["key"] in train_incomplete_keys else "not run"
                html_parts.append(f'                <td class="result">n/a<span class="rate">{label}</span></td>\n')
                continue
            did_pass = r.get("pass", False)
            triggers = r.get("triggers", 0)
            runs = r.get("runs", 0)

            icon = "✓" if did_pass else "✗"
            css_class = "pass" if did_pass else "fail"

            html_parts.append(f'                <td class="result {css_class}">{icon}<span class="rate">{esc(triggers)}/{esc(runs)}</span></td>\n')

        # Add result for each test query (with different background)
        for qinfo in test_queries:
            r = test_by_query.get(qinfo["key"])
            if r is None:
                label = "incomplete" if qinfo["key"] in test_incomplete_keys else "not run"
                html_parts.append(f'                <td class="result test-result">n/a<span class="rate">{label}</span></td>\n')
                continue
            did_pass = r.get("pass", False)
            triggers = r.get("triggers", 0)
            runs = r.get("runs", 0)

            icon = "✓" if did_pass else "✗"
            css_class = "pass" if did_pass else "fail"

            html_parts.append(f'                <td class="result test-result {css_class}">{icon}<span class="rate">{esc(triggers)}/{esc(runs)}</span></td>\n')

        html_parts.append("            </tr>\n")

    html_parts.append("""        </tbody>
    </table>
    </div>
""")

    html_parts.append("""
</body>
</html>
""")

    return "".join(html_parts)


def main():
    parser = argparse.ArgumentParser(description="Generate HTML report from run_loop output")
    parser.add_argument("input", help="Path to JSON output from run_loop.py (or - for stdin)")
    parser.add_argument("-o", "--output", default=None, help="Output HTML file (default: stdout)")
    parser.add_argument("--skill-name", default="", help="Skill name to include in the report title")
    args = parser.parse_args()

    if args.input == "-":
        data = json.load(sys.stdin)
    else:
        data = json.loads(Path(args.input).read_text())

    try:
        html_output = generate_html(data, skill_name=args.skill_name)
    except ValueError as e:
        print(f"Error: invalid report data: {e}", file=sys.stderr)
        sys.exit(1)

    if args.output:
        Path(args.output).write_text(html_output)
        print(f"Report written to {args.output}", file=sys.stderr)
    else:
        print(html_output)


if __name__ == "__main__":
    main()
