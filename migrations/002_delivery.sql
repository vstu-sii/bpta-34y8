ALTER TABLE student ADD mode text NOT NULL DEFAULT 'local';
ALTER TABLE document ADD question_file text, ADD frozen_size integer, ADD north_star integer;
ALTER TABLE exam_question ADD ordinal integer;
ALTER TABLE generation_job ADD remote_id uuid, ADD target uuid, ADD mode text,
 ADD details jsonb DEFAULT '{}', ADD failures integer DEFAULT 0;
ALTER TABLE card ADD normalized text;
CREATE UNIQUE INDEX unique_question ON card(document_id,normalized) WHERE status <> 'deleted';
ALTER TABLE review_schedule ADD state jsonb;
ALTER TABLE review ADD rating integer, ADD cycle integer;
CREATE TABLE study_session (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), document_id uuid REFERENCES document ON DELETE CASCADE,
 cycle integer NOT NULL, queue uuid[] NOT NULL, pos integer DEFAULT 0,
 started timestamptz DEFAULT now(), resumed timestamptz DEFAULT now(), seconds float DEFAULT 0,
 finished timestamptz, UNIQUE(document_id,cycle)
);
CREATE TABLE attempt (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_id uuid REFERENCES study_session ON DELETE CASCADE,
 card_id uuid REFERENCES card ON DELETE CASCADE, answer text NOT NULL,
 evaluation jsonb, disputed boolean DEFAULT false, UNIQUE(session_id,card_id)
);
CREATE TABLE receipt (
 owner uuid REFERENCES student ON DELETE CASCADE, key uuid, digest text NOT NULL,
 response jsonb NOT NULL, PRIMARY KEY(owner,key)
);
CREATE TABLE experiment (
 owner uuid REFERENCES student ON DELETE CASCADE, summary jsonb, ended timestamptz DEFAULT now()
);
CREATE TABLE traffic (subject text, ip text, job boolean, stamp timestamptz DEFAULT now());
CREATE INDEX traffic_time ON traffic(stamp);
