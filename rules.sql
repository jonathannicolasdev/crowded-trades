-- The two rules that matter in stage 1: amendments, and options kept apart from shares.
-- Everything takes an "as_of" date, so stage 5 can ask "what was public on that day?"

-- Which filings count, for each fund and quarter.
--   1. Start from the newest FULL report: the original, or a restatement that replaces it.
--   2. Add every "new holdings" amendment filed after it. Those list only the extra positions.
CREATE OR REPLACE MACRO filings_as_of(as_of) AS TABLE
WITH ordered AS (
    SELECT *, row_number() OVER (
        PARTITION BY cik, period
        ORDER BY filing_date, is_amendment, amendment_no NULLS FIRST, accession
    ) AS n
    FROM filings
    WHERE has_holdings AND filing_date <= as_of
),
base AS (
    SELECT cik, period, max(n) AS base_n FROM ordered WHERE role IN ('original', 'restatement') GROUP BY ALL
)
SELECT o.* EXCLUDE (n),
    CASE
        WHEN b.base_n IS NULL       THEN 'ignored: original not loaded'
        WHEN o.role = 'unknown'     THEN 'ignored: amendment type missing'
        WHEN o.n < b.base_n         THEN 'replaced'
        ELSE 'used'
    END AS status
FROM ordered o LEFT JOIN base b USING (cik, period);

-- One line per fund, quarter, security and kind. Kinds are never mixed:
--   SHARES, CALL, PUT, or DEBT (convertible bonds, counted in dollars and not in shares).
CREATE OR REPLACE MACRO holdings_as_of(as_of) AS TABLE
SELECT f.cik, fu.fund, fu.style, f.period, r.cusip, r.kind,
    arg_max(r.issuer, r.value_usd) AS issuer,
    arg_max(r.title, r.value_usd)  AS title,
    sum(r.amount)::BIGINT          AS amount,
    sum(r.value_usd)::BIGINT       AS value_usd,
    min(f.filing_date)             AS first_filed,
    max(f.filing_date)             AS last_filed,
    string_agg(DISTINCT f.accession, ', ' ORDER BY f.accession) AS accessions
FROM filings_as_of(as_of) f
JOIN positions r USING (accession)
JOIN funds fu ON fu.cik = f.cik
WHERE f.status = 'used'
GROUP BY f.cik, fu.fund, fu.style, f.period, r.cusip, r.kind;

-- Everything known today. Later stages read these.
CREATE OR REPLACE VIEW filing_status AS SELECT * FROM filings_as_of(DATE '9999-12-31');
CREATE OR REPLACE VIEW holdings AS SELECT * FROM holdings_as_of(DATE '9999-12-31');
CREATE OR REPLACE VIEW share_holdings AS SELECT * FROM holdings WHERE kind = 'SHARES';
CREATE OR REPLACE VIEW option_holdings AS SELECT * FROM holdings WHERE kind IN ('PUT', 'CALL');
