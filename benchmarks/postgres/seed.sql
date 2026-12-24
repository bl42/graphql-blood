\set ON_ERROR_STOP on
CREATE EXTENSION pg_stat_statements;
CREATE ROLE reader LOGIN;
\getenv secret BENCH_SECRET
ALTER ROLE reader PASSWORD :'secret';
ALTER ROLE reader SET default_transaction_read_only = on;
CREATE TABLE authors (id text PRIMARY KEY, name text NOT NULL);
CREATE TABLE posts (
    cohort text NOT NULL,
    position integer NOT NULL,
    title text NOT NULL,
    author_id text NOT NULL REFERENCES authors(id),
    PRIMARY KEY (cohort, position)
);
INSERT INTO authors SELECT 'user-' || i, 'Name user-' || i FROM generate_series(0,9999) i;
INSERT INTO posts
SELECT n::text, i, 'Post ' || i, 'user-' || ((i / 100 * n + i % n) % 10000)
FROM generate_series(0,49999) i CROSS JOIN (VALUES (10),(100)) AS cohorts(n);
GRANT SELECT ON authors, posts TO reader;
VACUUM ANALYZE posts;
VACUUM ANALYZE authors;
CHECKPOINT;
