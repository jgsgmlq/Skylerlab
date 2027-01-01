CREATE TABLE kb_cases (
	id VARCHAR(26) NOT NULL, 
	team VARCHAR(128) NOT NULL, 
	title VARCHAR(300) NOT NULL, 
	item_id VARCHAR(26), 
	published_at DATETIME, 
	focus VARCHAR(16) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	starred BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, reviewed_at DATETIME, review TEXT NOT NULL DEFAULT '', branch_id VARCHAR(26), doc_id VARCHAR(26), 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE
)
