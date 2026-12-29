CREATE TABLE daily_ai (
    owner uuid NOT NULL,
    day date NOT NULL,
    requests integer NOT NULL DEFAULT 0,
    tokens bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (owner, day)
);
