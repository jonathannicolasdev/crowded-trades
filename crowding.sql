-- Stage 2: how crowded is each stock? Every number in the ranking is worked out here.

-- 13F files call almost everything "shares". This sorts out what each security really is,
-- from the class and name the fund typed in.
CREATE OR REPLACE TEMP MACRO type_from_text(title, issuer) AS CASE
    WHEN regexp_matches(upper(title), '\bW(ARRANTS?|TS?|S)?\b.*EXP|\bWARRANTS?\b|\bWTS?\b|^\*?W\b|\bRIGHTS?\b|\bUNIT\s+99') THEN 'WARRANT'
    WHEN regexp_matches(upper(title), '\bAD[RS]S?\b') THEN 'STOCK'
    WHEN regexp_matches(upper(title), '\b(PFD|PREF|PREFERRED)\b') THEN 'PREFERRED'
    WHEN regexp_matches(upper(title) || ' ' || upper(issuer), '\b(ETF|ETN|ISHARES|SPDR|PROSHARES|EXCHANGE.TRADED)\b') THEN 'ETF'
    ELSE 'STOCK' END;

-- Massive's own type codes, in our words. Units are left to the filing's text, because the code
-- covers both partnerships and packages of shares and warrants.
CREATE OR REPLACE TEMP MACRO type_from_code(code) AS CASE
    WHEN code IN ('CS', 'ADRC', 'ADRP', 'NYRS', 'GDR', 'OS') THEN 'STOCK'
    WHEN code IN ('ETF', 'ETN', 'ETV', 'ETS', 'FUND', 'BASKET') THEN 'ETF'
    WHEN code IN ('WARRANT', 'RIGHT', 'ADRW', 'ADRR') THEN 'WARRANT'
    WHEN code IN ('PFD', 'SP', 'BOND') THEN 'PREFERRED' END;

-- One line per CUSIP: its ticker, type and average daily volume.
CREATE OR REPLACE TEMP MACRO securities(q, as_of) AS TABLE
WITH votes AS (
    SELECT cusip, type_from_text(title, issuer) AS type, count(*) AS n, max(issuer) AS issuer
    FROM holdings_as_of(as_of) WHERE kind = 'SHARES' AND period = q GROUP BY ALL
),
winner AS (
    SELECT cusip, arg_max(type, n + CASE WHEN type = 'STOCK' THEN 0 ELSE 0.5 END) AS type, arg_max(issuer, n) AS issuer
    FROM votes GROUP BY cusip
),
calendar AS (SELECT DISTINCT day FROM market.daily_volume WHERE quarter = q),
-- How much the price moves on a normal day. The middle value is used, so one day of big news doesn't decide it.
-- (1.4826 turns the middle move into what statistics calls a standard deviation.)
moves AS (
    SELECT key, CASE WHEN count(*) >= 10 THEN nullif(1.4826 * median(abs(change)), 0) END AS daily_move
    FROM (SELECT key, ln(close / lag(close) OVER (PARTITION BY key ORDER BY day)) AS change
          FROM market.daily_volume WHERE quarter = q AND close > 0)
    WHERE change IS NOT NULL GROUP BY key
),
-- A day without any trades counts as zero, unless the stock wasn't listed yet.
daily AS (
    SELECT key, sum(shares) AS total, (SELECT count(*) FROM calendar WHERE day >= min(v.day)) AS days,
           arg_max(close, day) AS close, max(day) AS close_day
    FROM market.daily_volume v WHERE quarter = q GROUP BY key
)
SELECT w.cusip, w.issuer, t.ticker, d.close AS price, d.close_day AS price_day, d.days,
       CASE WHEN d.days >= 10 THEN nullif(d.total / d.days, 0) END AS adv, m.daily_move,
       coalesce(type_from_code(k.type), w.type) AS type
FROM winner w
LEFT JOIN market.tickers t ON t.cusip = w.cusip AND t.quarter = q
LEFT JOIN daily d ON d.key = t.key
LEFT JOIN moves m ON m.key = t.key
LEFT JOIN market.types k ON k.key = t.key AND k.quarter = q;

-- Each fund's position in each stock, now and one quarter earlier.
--   weight = the position as a share of everything the fund reported as shares
CREATE OR REPLACE TEMP MACRO positions_in(q, previous, as_of, focused) AS TABLE
WITH h AS (
    SELECT *, value_usd / sum(value_usd) OVER (PARTITION BY cik, period) AS weight
    FROM holdings_as_of(as_of)
    WHERE kind = 'SHARES' AND period IN (q, previous)
      AND NOT (focused AND style IN ('multi-manager', 'quant'))
),
-- A fund with only one of the two reports can't tell us what changed.
both_reports AS (SELECT cik FROM h GROUP BY cik HAVING count(DISTINCT period) = 2),
now AS (SELECT * FROM h WHERE period = q AND amount > 0),
before AS (SELECT * FROM h WHERE period = previous AND amount > 0)
SELECT coalesce(n.cusip, b.cusip) AS cusip, coalesce(n.fund, b.fund) AS fund, coalesce(n.style, b.style) AS style,
       n.amount AS shares, n.value_usd, n.weight, n.last_filed,
       b.amount AS shares_before, b.value_usd AS value_before, b.last_filed AS before_filed,
       coalesce(n.cik, b.cik) IN (SELECT cik FROM both_reports) AS comparable
FROM now n FULL JOIN before b ON n.cik = b.cik AND n.cusip = b.cusip;

-- The ranking. "pace" is the share of a day's trading the funds can be without moving the price much.
CREATE OR REPLACE TEMP MACRO crowding(q, previous, as_of, focused, pace, min_funds) AS TABLE
WITH stocks AS (
    SELECT cusip,
        count(shares)                                       AS funds,
        CASE WHEN bool_or(comparable) THEN
            count(shares) FILTER (comparable) - count(shares_before) FILTER (comparable) END AS funds_change,
        avg(weight)                                         AS avg_weight,
        sum(value_usd)::BIGINT                              AS value_usd,
        sum(shares)::BIGINT                                 AS shares,
        sum(shares) FILTER (comparable) / nullif(sum(shares_before) FILTER (comparable), 0) - 1 AS shares_change,
        -- For funds holding in both quarters: did shares jump while the value barely moved? Then it was a split.
        median(shares / shares_before)                      AS typical_growth,
        median((value_usd / shares) / nullif(value_before / shares_before, 0)) AS price_growth,
        max(last_filed)                                     AS last_filed
    FROM positions_in(q, previous, as_of, focused) GROUP BY cusip
),
measured AS (
    SELECT s.* EXCLUDE (typical_growth, price_growth), x.issuer, x.ticker, x.type, x.adv, x.daily_move,
        s.shares / (x.adv * pace) AS days_to_sell,
        coalesce((typical_growth >= 1.45 OR typical_growth <= 0.7)
                 AND typical_growth * price_growth BETWEEN 0.7 AND 1.4, false) AS maybe_split
    FROM stocks s JOIN securities(q, as_of) x USING (cusip)
    WHERE x.type = 'STOCK' AND s.funds >= min_funds
),
-- Each measure becomes a score from 0 (least crowded) to 1 (most). The four count equally.
scored AS (
    SELECT cusip, (percent_rank() OVER (ORDER BY funds) + percent_rank() OVER (ORDER BY avg_weight)
         + percent_rank() OVER (ORDER BY days_to_sell) + percent_rank() OVER (ORDER BY coalesce(funds_change, 0))) / 4 AS score
    FROM measured WHERE days_to_sell IS NOT NULL
)
SELECT m.*, s.score,
       CASE WHEN s.score IS NOT NULL THEN rank() OVER (ORDER BY s.score DESC NULLS LAST) END AS place
FROM measured m LEFT JOIN scored s USING (cusip);
