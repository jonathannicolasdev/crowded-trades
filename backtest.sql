-- Stage 5: what was known on one day, and nothing later. Used by backtest.py for each ranking day.
-- "past" is a list of splits with the number of new shares for each old one.

-- The 20 trading days before the ranking, in the shape the stage 2 ranking expects.
-- Filings count shares as of the quarter end, so volume is put in shares of that day too.
CREATE OR REPLACE TEMP MACRO volume_before(q, ranked_on) AS TABLE
WITH days AS (SELECT DISTINCT day FROM p.prices WHERE day <= ranked_on ORDER BY day DESC LIMIT 20),
factor AS (
    SELECT v.key, v.day,
        coalesce(product(s.new / s.old) FILTER (s.day > q AND s.day <= v.day), 1)
        / coalesce(product(s.new / s.old) FILTER (s.day <= q AND s.day > v.day), 1) AS f
    FROM (SELECT key, day FROM p.prices WHERE day IN (FROM days)) v
    JOIN (SELECT DISTINCT * FROM p.splits WHERE day <= ranked_on) s USING (key) GROUP BY ALL
)
SELECT q AS quarter, v.day, v.key, v.key AS ticker, v.shares / coalesce(f.f, 1) AS shares, v.close * coalesce(f.f, 1) AS close
FROM p.prices v LEFT JOIN factor f USING (key, day) WHERE v.day IN (FROM days);

-- How each stock behaved in the (up to) 60 trading days before the ranking.
CREATE OR REPLACE TEMP MACRO behaviour(ranked_on) AS TABLE
WITH days AS (SELECT DISTINCT day FROM p.changes WHERE day <= ranked_on ORDER BY day DESC LIMIT 60),
c AS (SELECT key, day, least(change, 1) AS change FROM p.changes WHERE day IN (FROM days)),
market AS (SELECT day, change FROM c WHERE key = 'SPY'),
basics AS (
    SELECT c.key, count(*) AS days, regr_slope(c.change, m.change) AS beta, stddev(c.change) AS wobble, product(1 + c.change) - 1 AS run
    FROM c JOIN market m USING (day) GROUP BY c.key
),
-- No free source lists industries as they were. So we ask which industry fund a stock moved with most.
industry AS (
    SELECT c.key, arg_max(e.key, corr_) AS industry FROM (
        SELECT c.key, e.key AS e_key, corr(c.change, e.change) AS corr_ FROM c
        JOIN c e ON e.day = c.day AND e.key IN ('XLB','XLC','XLE','XLF','XLI','XLK','XLP','XLRE','XLU','XLV','XLY')
        GROUP BY ALL) c, LATERAL (SELECT c.e_key AS key) e
    WHERE isfinite(corr_) GROUP BY c.key
),
size AS (
    SELECT key, avg(close * shares) AS traded, arg_max(close, day) AS price, max(day) AS last_day FROM p.prices
    WHERE day IN (SELECT day FROM days ORDER BY day DESC LIMIT 20) GROUP BY key
)
SELECT b.*, i.industry, s.traded, s.price FROM basics b JOIN industry i USING (key) JOIN size s USING (key)
WHERE s.last_day = (SELECT max(day) FROM days) AND s.price >= 5 AND s.traded >= 1e6 AND b.wobble > 0
  AND b.days >= least(40, (SELECT count(*) FROM days) * 0.9);
