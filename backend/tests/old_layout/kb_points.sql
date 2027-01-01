CREATE TABLE kb_points (
	id VARCHAR(26) NOT NULL, 
	node_id VARCHAR(26), 
	case_id VARCHAR(26), 
	facet VARCHAR(24) NOT NULL, 
	text TEXT NOT NULL, 
	item_id VARCHAR(26), 
	quote TEXT NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	starred BOOLEAN NOT NULL, 
	sort_order INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, stale_by VARCHAR(26), stale_quote TEXT NOT NULL DEFAULT '', stale_why TEXT NOT NULL DEFAULT '', stale_at DATETIME, stale_kept BOOLEAN NOT NULL DEFAULT False, origin VARCHAR(16) NOT NULL DEFAULT '', 
	PRIMARY KEY (id), 
	FOREIGN KEY(node_id) REFERENCES kb_nodes (id) ON DELETE CASCADE, 
	FOREIGN KEY(case_id) REFERENCES kb_cases (id) ON DELETE CASCADE, 
	FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE
)
