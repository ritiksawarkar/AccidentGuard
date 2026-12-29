-- AccidentGuard Ambulance Routing V4
-- Persistent route versions

CREATE TABLE ambulance_routes (
	id INTEGER NOT NULL AUTO_INCREMENT,
	dispatch_id INTEGER NOT NULL,
	leg VARCHAR(30) NOT NULL,
	version INTEGER NOT NULL,
	status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
	provider VARCHAR(30) NOT NULL DEFAULT 'ORS',
	profile VARCHAR(40) NOT NULL DEFAULT 'driving-car',
	origin_latitude FLOAT(53) NOT NULL,
	origin_longitude FLOAT(53) NOT NULL,
	destination_latitude FLOAT(53) NOT NULL,
	destination_longitude FLOAT(53) NOT NULL,
	distance_m FLOAT(53) NOT NULL,
	duration_seconds FLOAT(53) NOT NULL,
	geometry JSON NOT NULL,
	navigation_steps JSON,
	origin_gps_sequence VARCHAR(30),
	origin_tracking_session_id VARCHAR(36),
	reroute_reason VARCHAR(50) NOT NULL,
	previous_route_id INTEGER,
	created_at DATETIME NOT NULL,
	superseded_at DATETIME,
	expires_at DATETIME,
	provider_metadata JSON,
	error_message TEXT,
	PRIMARY KEY (id),
	CONSTRAINT uq_ambulance_route_version UNIQUE (dispatch_id, leg, version),
	FOREIGN KEY(dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT,
	FOREIGN KEY(previous_route_id) REFERENCES ambulance_routes (id) ON DELETE RESTRICT
);

CREATE INDEX ix_ambulance_route_created ON ambulance_routes (created_at);
CREATE INDEX ix_ambulance_route_current ON ambulance_routes (dispatch_id, leg, status, version);
CREATE INDEX ix_ambulance_route_expires ON ambulance_routes (expires_at);
