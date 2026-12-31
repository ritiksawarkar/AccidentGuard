-- Apply only to an approved isolated database first. Additive; no existing rows changed.
CREATE TABLE IF NOT EXISTS call_history_reads (
    participant_id INT NOT NULL PRIMARY KEY,
    read_at DATETIME NOT NULL,
    CONSTRAINT fk_history_read_participant FOREIGN KEY (participant_id)
        REFERENCES call_participants(id) ON DELETE CASCADE
);
