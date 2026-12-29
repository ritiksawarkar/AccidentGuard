-- AccidentGuard Ambulance Management V1
-- Fleet and driver authorization foundation
-- Review and test before applying to live TiDB.

CREATE TABLE ambulances (
	id INTEGER NOT NULL AUTO_INCREMENT,
	hospital_id INTEGER NOT NULL,
	registration_number VARCHAR(50) NOT NULL,
	registration_key VARCHAR(50) NOT NULL,
	display_name VARCHAR(100),
	ambulance_type VARCHAR(30) NOT NULL,
	fleet_status VARCHAR(30) NOT NULL DEFAULT 'OPERATIONAL',
	is_active BOOL NOT NULL DEFAULT 1,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_ambulance_hospital UNIQUE (id, hospital_id),
	FOREIGN KEY(hospital_id) REFERENCES hospitals (id) ON DELETE RESTRICT,
	UNIQUE (registration_key)
);
CREATE INDEX ix_ambulances_hospital_id ON ambulances (hospital_id);

CREATE TABLE hospital_driver_memberships (
	id INTEGER NOT NULL AUTO_INCREMENT,
	hospital_id INTEGER NOT NULL,
	user_id INTEGER NOT NULL,
	status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
	duty_status VARCHAR(20) NOT NULL DEFAULT 'OFF_DUTY',
	accepted_at DATETIME,
	revoked_at DATETIME,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_hospital_driver UNIQUE (hospital_id, user_id),
	FOREIGN KEY(hospital_id) REFERENCES hospitals (id) ON DELETE RESTRICT,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT
);
CREATE INDEX ix_hospital_driver_memberships_user_id ON hospital_driver_memberships (user_id);

CREATE TABLE ambulance_driver_assignments (
	ambulance_id INTEGER NOT NULL,
	hospital_id INTEGER NOT NULL,
	driver_user_id INTEGER NOT NULL,
	assigned_at DATETIME NOT NULL,
	PRIMARY KEY (ambulance_id),
	CONSTRAINT fk_assignment_ambulance_hospital FOREIGN KEY(ambulance_id, hospital_id) REFERENCES ambulances (id, hospital_id) ON DELETE RESTRICT,
	CONSTRAINT fk_assignment_driver_membership FOREIGN KEY(hospital_id, driver_user_id) REFERENCES hospital_driver_memberships (hospital_id, user_id) ON DELETE RESTRICT,
	UNIQUE (driver_user_id)
);
CREATE INDEX ix_ambulance_driver_assignments_hospital_id ON ambulance_driver_assignments (hospital_id);

CREATE TABLE ambulance_driver_invitations (
	id INTEGER NOT NULL AUTO_INCREMENT,
	membership_id INTEGER NOT NULL,
	status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
	expires_at DATETIME NOT NULL,
	responded_at DATETIME,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(membership_id) REFERENCES hospital_driver_memberships (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ambulance_driver_invitations_membership_id ON ambulance_driver_invitations (membership_id);
CREATE INDEX ix_driver_invitation_status ON ambulance_driver_invitations (status, expires_at);
