"""Store security advisory records and their evidence in AIDB."""

from collections.abc import Callable

from alembic import op

revision = "20261209_01"
down_revision = "20261010_01"
branch_labels = None
depends_on = None

UPGRADE_SQL = (
    """
    CREATE TABLE advisory_year_counters (
        year INTEGER PRIMARY KEY CHECK (year BETWEEN 1 AND 9999),
        last_number BIGINT NOT NULL CHECK (last_number > 0)
    )
    """,
    """
    CREATE TABLE advisory_records (
        aq_id TEXT PRIMARY KEY CHECK (aq_id ~ '^AQ-[0-9]{4}-[0-9]{4,}$'),
        redirect_to TEXT REFERENCES advisory_records (aq_id),
        CHECK (redirect_to IS DISTINCT FROM aq_id)
    )
    """,
    """
    CREATE TABLE advisory_acceptance_keys (
        source TEXT NOT NULL CHECK (source <> ''),
        native_id TEXT NOT NULL CHECK (native_id <> ''),
        aq_id TEXT NOT NULL REFERENCES advisory_records (aq_id),
        PRIMARY KEY (source, native_id)
    )
    """,
    """
    CREATE TABLE advisory_assertions (
        aq_id TEXT NOT NULL REFERENCES advisory_records (aq_id),
        ordinal BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        fingerprint TEXT NOT NULL,
        origin JSONB NOT NULL CHECK (
            jsonb_typeof(origin) = 'object'
            AND COALESCE(jsonb_typeof(origin->'source') = 'string' AND btrim(origin->>'source') <> '', false)
            AND COALESCE(jsonb_typeof(origin->'native_id') = 'string' AND btrim(origin->>'native_id') <> '', false)
            AND COALESCE(jsonb_typeof(origin->'locator') = 'string' AND btrim(origin->>'locator') <> '', false)
            AND COALESCE(jsonb_typeof(origin->'retrieved_at') = 'string' AND btrim(origin->>'retrieved_at') <> '', false)
            AND COALESCE(origin->>'kind' IN ('upstream-fact', 'local-observation', 'agent-hypothesis'), false)
            AND COALESCE(jsonb_typeof(origin->'digest') = 'string' AND origin->>'digest' ~ '^[0-9a-f]{64}$', false)
        ),
        statement JSONB NOT NULL CHECK (jsonb_typeof(statement) = 'object'),
        UNIQUE (aq_id, fingerprint),
        UNIQUE (aq_id, ordinal)
    )
    """,
    """
    CREATE TABLE advisory_aliases (
        aq_id TEXT NOT NULL,
        assertion BIGINT NOT NULL,
        alias TEXT NOT NULL CHECK (alias <> ''),
        outcome TEXT NOT NULL CHECK (outcome IN ('linked', 'confirmed', 'quarantined', 'merged')),
        event TEXT NOT NULL DEFAULT 'alias' CHECK (event IN ('alias', 'merge')),
        CHECK (event = 'alias' OR outcome IN ('quarantined', 'merged')),
        PRIMARY KEY (aq_id, assertion),
        FOREIGN KEY (aq_id, assertion) REFERENCES advisory_assertions (aq_id, ordinal)
    )
    """,
    """
    CREATE UNIQUE INDEX advisory_linked_alias ON advisory_aliases (alias)
    WHERE outcome = 'linked'
    """,
    """
    CREATE TABLE advisory_exposures (
        aq_id TEXT NOT NULL,
        assertion BIGINT NOT NULL,
        subject JSONB NOT NULL CHECK (
            jsonb_typeof(subject) = 'object'
            AND COALESCE(jsonb_typeof(subject->'ecosystem') = 'string' AND btrim(subject->>'ecosystem') <> '', false)
            AND COALESCE(jsonb_typeof(subject->'package') = 'string' AND btrim(subject->>'package') <> '', false)
        ),
        affected TEXT NOT NULL CHECK (affected IN ('affected', 'unaffected', 'unknown')),
        state TEXT NOT NULL CHECK (
            state IN ('reported', 'unresolved', 'disputed', 'mitigated', 'false-positive', 'fixed')
        ),
        author TEXT NOT NULL CHECK (author <> ''),
        evidence JSONB NOT NULL CHECK (jsonb_typeof(evidence) = 'object' AND evidence <> '{}'::jsonb),
        expires_at TIMESTAMPTZ,
        decided_at TIMESTAMPTZ NOT NULL DEFAULT statement_timestamp(),
        PRIMARY KEY (aq_id, assertion),
        FOREIGN KEY (aq_id, assertion) REFERENCES advisory_assertions (aq_id, ordinal)
    )
    """,
)


def create_schema(execute: Callable[[str], object]) -> None:
    for statement in UPGRADE_SQL:
        execute(statement)


def upgrade() -> None:
    create_schema(op.execute)


def downgrade() -> None:
    op.drop_table("advisory_exposures")
    op.drop_table("advisory_aliases")
    op.drop_table("advisory_assertions")
    op.drop_table("advisory_acceptance_keys")
    op.drop_table("advisory_records")
    op.drop_table("advisory_year_counters")
