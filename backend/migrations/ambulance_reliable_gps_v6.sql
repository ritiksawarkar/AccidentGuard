-- Apply only after backup and schema verification. Additive migration.
CREATE TABLE IF NOT EXISTS ambulance_reliable_locations (
    ambulance_id INT NOT NULL PRIMARY KEY,
    driver_user_id INT NOT NULL,
    dispatch_id INT NULL,
    tracking_session_id VARCHAR(36) NOT NULL,
    sequence_number BIGINT NOT NULL,
    assignment_started_at DATETIME NOT NULL,
    latitude DOUBLE NOT NULL,
    longitude DOUBLE NOT NULL,
    accuracy_m DOUBLE NOT NULL,
    captured_at DATETIME NOT NULL,
    received_at DATETIME NOT NULL,
    CONSTRAINT fk_reliable_ambulance FOREIGN KEY (ambulance_id)
        REFERENCES ambulances(id) ON DELETE CASCADE
) ENGINE=InnoDB;
