-- AccidentGuard patient transfer schema.
-- DRAFT MIGRATION: do not apply to production yet.
-- Requires unified reservation checks before activation.

CREATE TABLE ambulance_patient_transfers (
    id INT NOT NULL AUTO_INCREMENT,
    original_dispatch_id INT NOT NULL,
    hospital_id INT NOT NULL,
    replacement_ambulance_id INT NOT NULL,
    replacement_driver_user_id INT NOT NULL,
    replacement_dispatch_id INT NULL,
    request_id VARCHAR(36) NOT NULL,
    status VARCHAR(40) NOT NULL DEFAULT 'ASSIGNED',
    revision INT NOT NULL DEFAULT 1,
    original_dispatch_revision INT NOT NULL,
    transfer_latitude DOUBLE NOT NULL,
    transfer_longitude DOUBLE NOT NULL,
    transfer_accuracy_m FLOAT NULL,
    transfer_location_at DATETIME NULL,
    location_source VARCHAR(40) NOT NULL,
    assigned_at DATETIME NOT NULL,
    accepted_at DATETIME NULL,
    departed_at DATETIME NULL,
    arrived_at DATETIME NULL,
    patient_received_at DATETIME NULL,
    confirmed_by_hospital_at DATETIME NULL,
    completed_at DATETIME NULL,
    cancelled_at DATETIME NULL,
    cancellation_reason VARCHAR(500) NULL,
    updated_at DATETIME NOT NULL,

    PRIMARY KEY (id),

    UNIQUE KEY uq_transfer_request (request_id),

    UNIQUE KEY uq_transfer_replacement_dispatch (
        replacement_dispatch_id
    ),

    UNIQUE KEY uq_transfer_identity (
        id,
        original_dispatch_id,
        replacement_ambulance_id,
        replacement_driver_user_id
    ),

    KEY ix_transfer_original (
        original_dispatch_id
    ),

    KEY ix_transfer_hospital_status (
        hospital_id,
        status
    ),

    CONSTRAINT fk_transfer_original_dispatch
        FOREIGN KEY (original_dispatch_id)
        REFERENCES ambulance_dispatches(id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_transfer_new_dispatch
        FOREIGN KEY (replacement_dispatch_id)
        REFERENCES ambulance_dispatches(id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_transfer_hospital
        FOREIGN KEY (hospital_id)
        REFERENCES hospitals(id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_transfer_driver
        FOREIGN KEY (replacement_driver_user_id)
        REFERENCES users(id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_transfer_ambulance_hospital
        FOREIGN KEY (
            replacement_ambulance_id,
            hospital_id
        )
        REFERENCES ambulances(id, hospital_id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_transfer_driver_membership
        FOREIGN KEY (
            hospital_id,
            replacement_driver_user_id
        )
        REFERENCES hospital_driver_memberships(
            hospital_id,
            user_id
        )
        ON DELETE RESTRICT

) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE TABLE ambulance_transfer_reservations (
    transfer_id INT NOT NULL,
    original_dispatch_id INT NOT NULL,
    ambulance_id INT NOT NULL,
    driver_user_id INT NOT NULL,
    reserved_at DATETIME NOT NULL,

    PRIMARY KEY (transfer_id),

    UNIQUE KEY uq_transfer_reservation_original (
        original_dispatch_id
    ),

    UNIQUE KEY uq_transfer_reservation_ambulance (
        ambulance_id
    ),

    UNIQUE KEY uq_transfer_reservation_driver (
        driver_user_id
    ),

    CONSTRAINT fk_transfer_reservation_identity
        FOREIGN KEY (
            transfer_id,
            original_dispatch_id,
            ambulance_id,
            driver_user_id
        )
        REFERENCES ambulance_patient_transfers (
            id,
            original_dispatch_id,
            replacement_ambulance_id,
            replacement_driver_user_id
        )
        ON DELETE RESTRICT

) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
