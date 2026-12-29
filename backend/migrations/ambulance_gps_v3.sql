-- AccidentGuard Ambulance GPS V3
-- Latest authenticated location and GPS history

CREATE TABLE ambulance_latest_locations (
	ambulance_id INTEGER NOT NULL,
	driver_user_id INTEGER NOT NULL,
	dispatch_id INTEGER,
	tracking_session_id VARCHAR(36) NOT NULL,
	sequence_number BIGINT NOT NULL,
	latitude FLOAT(53) NOT NULL,
	longitude FLOAT(53) NOT NULL,
	accuracy_m FLOAT NOT NULL,
	speed_mps FLOAT,
	bearing_deg FLOAT,
	altitude_m FLOAT,
	is_mock BOOL NOT NULL DEFAULT '0',
	captured_at DATETIME NOT NULL,
	received_at DATETIME NOT NULL,
	assignment_started_at DATETIME NOT NULL,
	PRIMARY KEY (ambulance_id),
	FOREIGN KEY(ambulance_id) REFERENCES ambulances (id) ON DELETE RESTRICT,
	FOREIGN KEY(driver_user_id) REFERENCES users (id) ON DELETE RESTRICT,
	FOREIGN KEY(dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ambulance_latest_locations_dispatch_id ON ambulance_latest_locations (dispatch_id);
CREATE INDEX ix_ambulance_latest_received ON ambulance_latest_locations (received_at);

CREATE TABLE ambulance_locations (
	id BIGINT NOT NULL AUTO_INCREMENT,
	ambulance_id INTEGER NOT NULL,
	driver_user_id INTEGER NOT NULL,
	dispatch_id INTEGER,
	tracking_session_id VARCHAR(36) NOT NULL,
	sequence_number BIGINT NOT NULL,
	latitude FLOAT(53) NOT NULL,
	longitude FLOAT(53) NOT NULL,
	accuracy_m FLOAT NOT NULL,
	speed_mps FLOAT,
	bearing_deg FLOAT,
	altitude_m FLOAT,
	captured_at DATETIME NOT NULL,
	received_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_ambulance_location_sample UNIQUE (ambulance_id, tracking_session_id, sequence_number),
	FOREIGN KEY(ambulance_id) REFERENCES ambulances (id) ON DELETE RESTRICT,
	FOREIGN KEY(driver_user_id) REFERENCES users (id) ON DELETE RESTRICT,
	FOREIGN KEY(dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ambulance_location_time ON ambulance_locations (ambulance_id, captured_at);
CREATE INDEX ix_dispatch_location_time ON ambulance_locations (dispatch_id, captured_at);
CREATE INDEX ix_location_received_at ON ambulance_locations (received_at);
