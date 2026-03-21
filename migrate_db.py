"""Migration script to add missing columns to interviews table"""
import sqlite3
import config

def migrate():
    """Add expiry_hours and expiry_at columns to interviews table if they don't exist"""
    try:
        conn = sqlite3.connect(config.DATABASE_PATH)
        cur = conn.cursor()
        
        # Check if expiry_hours column exists in interviews table
        cur.execute("PRAGMA table_info(interviews)")
        columns = [row[1] for row in cur.fetchall()]
        
        if 'expiry_hours' not in columns:
            cur.execute("ALTER TABLE interviews ADD COLUMN expiry_hours INTEGER DEFAULT 24")
            conn.commit()
            print("[OK] Added expiry_hours column to interviews table.")
        else:
            print("[OK] expiry_hours column already exists.")
        
        if 'expiry_at' not in columns:
            cur.execute("ALTER TABLE interviews ADD COLUMN expiry_at DATETIME")
            conn.commit()
            print("[OK] Added expiry_at column to interviews table.")
        else:
            print("[OK] expiry_at column already exists.")
        
        conn.close()
        print("Migration completed successfully!")
        
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            print("Interviews table doesn't exist yet. It will be created on next init-db.")
        else:
            print(f"Error: {e}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    migrate()

