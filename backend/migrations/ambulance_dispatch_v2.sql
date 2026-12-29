-- AccidentGuard Ambulance Dispatch V2
-- Atomic reservation and rescue history

CREATE TABLE ambulance_dispatches (
	id INTEGER NOT NULL AUTO_INCREMENT,
	accident_id INTEGER NOT NULL,
	alert_id INTEGER NOT NULL,
	hospital_id INTEGER NOT NULL,
	receiving_hospital_id INTEGER NOT NULL,
	ambulance_id INTEGER NOT NULL,
	driver_user_id INTEGER NOT NULL,
	request_id VARCHAR(36) NOT NULL,
	status VARCHAR(40) NOT NULL DEFAULT 'ASSIGNED',
	revision INTEGER NOT NULL DEFAULT '1',
	victim_latitude FLOAT,
	victim_longitude FLOAT,
	victim_location_at DATETIME,
	victim_accuracy_m FLOAT,
	assigned_at DATETIME NOT NULL,
	accepted_at DATETIME,
	victim_arrived_at DATETIME,
	picked_up_at DATETIME,
	hospital_arrived_at DATETIME,
	handover_at DATETIME,
	completed_at DATETIME,
	cancelled_at DATETIME,
	replaced_dispatch_id INTEGER,
	notes TEXT,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_dispatch_ambulance_hospital FOREIGN KEY(ambulance_id, hospital_id) REFERENCES ambulances (id, hospital_id) ON DELETE RESTRICT,
	CONSTRAINT uq_dispatch_identity UNIQUE (id, accident_id, ambulance_id, driver_user_id),
	FOREIGN KEY(accident_id) REFERENCES accidents (id) ON DELETE RESTRICT,
	FOREIGN KEY(alert_id) REFERENCES hospital_emergency_alerts (id) ON DELETE RESTRICT,
	FOREIGN KEY(hospital_id) REFERENCES hospitals (id) ON DELETE RESTRICT,
	FOREIGN KEY(receiving_hospital_id) REFERENCES hospitals (id) ON DELETE RESTRICT,
	FOREIGN KEY(driver_user_id) REFERENCES users (id) ON DELETE RESTRICT,
	UNIQUE (request_id),
	FOREIGN KEY(replaced_dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ambulance_dispatches_accident_id ON ambulance_dispatches (accident_id);
CREATE INDEX ix_ambulance_dispatches_alert_id ON ambulance_dispatches (alert_id);
CREATE INDEX ix_ambulance_dispatches_driver_user_id ON ambulance_dispatches (driver_user_id);
CREATE INDEX ix_ambulance_dispatches_hospital_id ON ambulance_dispatches (hospital_id);
CREATE INDEX ix_ambulance_dispatches_receiving_hospital_id ON ambulance_dispatches (receiving_hospital_id);
CREATE INDEX ix_dispatch_ambulance_status ON ambulance_dispatches (ambulance_id, status);
CREATE INDEX ix_dispatch_hospital_status ON ambulance_dispatches (hospital_id, status);

CREATE TABLE ambulance_active_reservations (
	dispatch_id INTEGER NOT NULL,
	accident_id INTEGER NOT NULL,
	ambulance_id INTEGER NOT NULL,
	driver_user_id INTEGER NOT NULL,
	reserved_at DATETIME NOT NULL,
	PRIMARY KEY (dispatch_id),
	CONSTRAINT fk_reservation_dispatch_identity FOREIGN KEY(dispatch_id, accident_id, ambulance_id, driver_user_id) REFERENCES ambulance_dispatches (id, accident_id, ambulance_id, driver_user_id) ON DELETE RESTRICT,
	UNIQUE (accident_id),
	UNIQUE (ambulance_id),
	UNIQUE (driver_user_id)
);

CREATE TABLE ambulance_status_history (
	id INTEGER NOT NULL AUTO_INCREMENT,
	dispatch_id INTEGER NOT NULL,
	previous_status VARCHAR(40),
	new_status VARCHAR(40) NOT NULL,
	actor_type VARCHAR(20) NOT NULL,
	actor_user_id INTEGER,
	actor_hospital_id INTEGER,
	reason TEXT,
	revision INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_dispatch_history_revision UNIQUE (dispatch_id, revision),
	FOREIGN KEY(dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT,
	FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE RESTRICT,
	FOREIGN KEY(actor_hospital_id) REFERENCES hospitals (id) ON DELETE RESTRICT
);
CREATE INDEX ix_dispatch_history_created ON ambulance_status_history (dispatch_id, created_at);
