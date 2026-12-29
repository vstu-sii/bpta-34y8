-- Existing reviews retain the outcome recorded under the old rules.
ALTER TABLE review DROP CONSTRAINT review_result_check,
    DROP CONSTRAINT review_assessed_by_check,
    ADD CHECK (result IN ('correct','partially_correct','incorrect','skipped','disputed')),
    ADD CHECK (assessed_by IN ('model','student','system')),
    ADD CHECK ((result='disputed') = (assessed_by='system')),
    ADD CHECK (result <> 'disputed' OR (disputed AND rating IS NOT NULL AND rating=1)),
    ADD dispute_feedback text CHECK (dispute_feedback IN ('knew','unknown')),
    ADD CHECK (dispute_feedback IS NULL OR result='disputed');
