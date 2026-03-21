"""
Migration script to add document_requests and document_uploads tables
Run this script to update existing databases with the new tables.
"""
import sqlite3
import config

def migrate():
    """Add document_requests and document_uploads tables if they don't exist"""
    try:
        conn = sqlite3.connect(config.DATABASE_PATH)
        cursor = conn.cursor()
        
        # Check if document_requests table exists
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='document_requests'"
        )
        if not cursor.fetchone():
            # Create document_requests table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS document_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id INTEGER NOT NULL,
                    requested_documents TEXT NOT NULL,
                    requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT DEFAULT 'PENDING',
                    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                )
            """)
            print("[OK] Created document_requests table")
        else:
            print("[INFO] document_requests table already exists")
        
        # Check if document_uploads table exists
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='document_uploads'"
        )
        if not cursor.fetchone():
            # Create document_uploads table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS document_uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id INTEGER NOT NULL,
                    document_name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    file_size INTEGER,
                    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                )
            """)
            print("[OK] Created document_uploads table")
        else:
            print("[INFO] document_uploads table already exists")
        
        conn.commit()
        conn.close()
        print("[OK] Migration completed successfully!")
        
    except Exception as e:
        print(f"[ERROR] Error during migration: {e}")

if __name__ == "__main__":
    migrate()

