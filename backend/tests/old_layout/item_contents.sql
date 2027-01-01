CREATE TABLE item_contents (
	item_id VARCHAR(26) NOT NULL, 
	text TEXT NOT NULL, 
	char_count INTEGER NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	method VARCHAR(32) NOT NULL, 
	error TEXT NOT NULL, 
	fetched_at DATETIME NOT NULL, format VARCHAR(16) NOT NULL DEFAULT 'text', 
	PRIMARY KEY (item_id), 
	FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE
)
