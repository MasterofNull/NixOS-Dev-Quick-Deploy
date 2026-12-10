#!/usr/bin/env bats

load test_helper

RUNNER="$PROJECT_ROOT/tests/run-unit-tests.sh"
LEGACY_WORKFLOW="$PROJECT_ROOT/.github/workflows/tests-legacy.yml"

legacy_unit_test_command() {
    awk '
        /      - name: Run unit tests/ { in_step = 1; next }
        in_step && /      - name:/ { exit }
        in_step && /^        run: / { sub(/^        run: /, ""); print; exit }
    ' "$LEGACY_WORKFLOW"
}

setup() {
    FIXTURE_REPO="$BATS_TEST_TMPDIR/repo"
    mkdir -p "$FIXTURE_REPO/tests/unit"
    cp "$RUNNER" "$FIXTURE_REPO/tests/run-unit-tests.sh"
    chmod +x "$FIXTURE_REPO/tests/run-unit-tests.sh"
    LEGACY_COMMAND="$(legacy_unit_test_command)"
}

run_legacy_unit_test_step() {
    run bash -c 'cd -- "$1" && "$2"' -- "$FIXTURE_REPO" "$LEGACY_COMMAND"
}

write_fixture_test() {
    local assertion="$1"

    printf '%s\n' \
        '#!/usr/bin/env bats' \
        'function fixture_result { # @test' \
        "  $assertion" \
        '}' > "$FIXTURE_REPO/tests/unit/fixture.bats"
}

@test "legacy Unit Tests job invokes the shared runner directly" {
    [ "$LEGACY_COMMAND" = "./tests/run-unit-tests.sh" ]
}

@test "legacy Unit Tests job step passes a passing suite" {
    write_fixture_test true

    run_legacy_unit_test_step

    [ "$status" -eq 0 ]
}

@test "legacy Unit Tests job step fails a failing suite" {
    write_fixture_test false

    run_legacy_unit_test_step

    [ "$status" -ne 0 ]
}

@test "legacy Unit Tests job step fails empty discovery" {
    run_legacy_unit_test_step

    [ "$status" -ne 0 ]
    [[ "$output" == *"No BATS unit tests found"* ]]
}

@test "legacy Unit Tests job step fails a suite with no test cases" {
    printf '%s\n' '#!/usr/bin/env bats' > "$FIXTURE_REPO/tests/unit/fixture.bats"

    run_legacy_unit_test_step

    [ "$status" -ne 0 ]
    [[ "$output" == *"No BATS test cases found"* ]]
}

@test "legacy Unit Tests summary does not claim success" {
    run sed -n '/      - name: Test Summary/,/^  [a-zA-Z-]*:/p' "$LEGACY_WORKFLOW"

    [ "$status" -eq 0 ]
    [[ "$output" == *'**Status:** ${{ job.status }}'* ]]
    [[ "$output" != *'Unit Test Results ✅'* ]]
}
