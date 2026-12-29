-- AccidentGuard Ambulance Route Coordination V5

CREATE TABLE ambulance_route_states (
	dispatch_id INTEGER NOT NULL,
	leg VARCHAR(30) NOT NULL,
	route_id INTEGER,
	tracking_session_id VARCHAR(36),
	last_sequence BIGINT NOT NULL DEFAULT '0',
	last_captured_at DATETIME,
	consecutive_deviations INTEGER NOT NULL DEFAULT '0',
	previous_travelled_m FLOAT(53),
	last_attempt_at DATETIME,
	lease_token VARCHAR(36),
	lease_expires_at DATETIME,
	last_result VARCHAR(80),
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (dispatch_id, leg),
	FOREIGN KEY(dispatch_id) REFERENCES ambulance_dispatches (id) ON DELETE RESTRICT,
	FOREIGN KEY(route_id) REFERENCES ambulance_routes (id) ON DELETE RESTRICT
);
CREATE INDEX ix_route_state_lease_expiry ON ambulance_route_states (lease_expires_at);
CREATE INDEX ix_route_state_updated ON ambulance_route_states (updated_at);
